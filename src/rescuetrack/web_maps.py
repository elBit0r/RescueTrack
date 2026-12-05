"""Browse and download maps through the shared RescueTrack tile cache."""
from dataclasses import asdict, replace
from math import isfinite
import re
from threading import Event, Lock, Thread
from zlib import crc32

from .maps import DEFAULT_CACHE_MB, DEFAULT_MAPS, MAX_CACHE_MB, MapSource
from .tiles import MAX_TILE_BYTES, MIN_OFFLINE_ZOOM, TileCache, download_tiles, tile_path, view_tiles
from .version import __version__
from .web_preferences import read_preferences, save_preferences


def valid_png(data):
    offset = 8
    has_image_data = False
    while offset + 12 <= len(data):
        size = int.from_bytes(data[offset:offset + 4], "big")
        kind = data[offset + 4:offset + 8]
        end = offset + 8 + size
        if end + 4 > len(data):
            return False
        if crc32(data[offset + 4:end]) != int.from_bytes(data[end:end + 4], "big"):
            return False
        if offset == 8:
            if kind != b"IHDR" or size != 13 or not all((
                int.from_bytes(data[offset + 8:offset + 12], "big"),
                int.from_bytes(data[offset + 12:offset + 16], "big"),
            )):
                return False
        if kind == b"IDAT" and size:
            has_image_data = True
        if kind == b"IEND":
            return size == 0 and has_image_data and end + 4 == len(data)
        offset = end + 4
    return False


def image_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n") and valid_png(data):
        return "image/png"
    if len(data) >= 20 and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return "image/jpeg"
    if len(data) >= 26 and data.startswith((b"GIF87a", b"GIF89a")) and data.endswith(b";"):
        return "image/gif"
    if (len(data) >= 25 and data.startswith(b"RIFF") and data[8:16] in
            (b"WEBPVP8 ", b"WEBPVP8L", b"WEBPVP8X")
            and int.from_bytes(data[4:8], "little") + 8 == len(data)):
        return "image/webp"
    return None


class WebMaps:
    def __init__(self, directory, config):
        self.directory = directory
        self.preferences = directory.parent / "providers.json"
        defaults = []
        for source in DEFAULT_MAPS:
            offline = config.offline_tile_urls.get(source.name, "")
            defaults.append(replace(source, offline_url=offline, authorized=bool(offline)))
        self.defaults = defaults
        records = read_preferences(self.preferences, None)
        self.sources = ({source.key: source for source in defaults} if records is None
                        else self.validate_sources(records))
        for source in self.sources.values():
            TileCache(self.directory, source).make_room()
        self.lock = Lock()
        self.thread = None
        self.cancelled = Event()
        self.closing = False
        self.timing = {}
        self.job = {"running": False, "done": 0, "total": 0, "message": "", "revision": 0}

    def providers(self):
        with self.lock:
            return [
                {"key": source.key, "name": source.name, "online": source.online_url,
                 "maxZoom": source.max_zoom, "attribution": source.attribution,
                 "attributionUrl": source.attribution_url, "download": source.authorized,
                 "cacheKey": source.cache_key, "cacheMb": source.cache_mb,
                 "isDefault": source.is_default}
                for source in self.sources.values()
            ]

    def settings(self):
        with self.lock:
            return {"records": [asdict(source) for source in self.sources.values()],
                    "defaults": [asdict(source) for source in self.defaults]}

    @staticmethod
    def validate_sources(records):
        if not isinstance(records, list) or not 1 <= len(records) <= 16:
            raise ValueError("Inserisci da 1 a 16 provider.")
        sources = {}
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("Provider non valido.")
            key = record.get("key")
            if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9-]{1,48}", key) or key in sources:
                raise ValueError("Identificativo del provider non valido o duplicato.")
            text = {}
            for field in ("name", "online_url", "attribution", "attribution_url", "offline_url"):
                value = record.get(field, "")
                if not isinstance(value, str) or len(value) > 2048:
                    raise ValueError("Testo o URL del provider non valido.")
                text[field] = value.strip()
            zoom, authorized = record.get("max_zoom"), record.get("authorized")
            if type(zoom) is not int or not 1 <= zoom <= 22 or type(authorized) is not bool:
                raise ValueError("Zoom massimo o autorizzazione offline non validi.")
            cache_mb = record.get("cache_mb", DEFAULT_CACHE_MB)
            is_default = record.get("is_default", False)
            if type(cache_mb) is not int or not 0 <= cache_mb <= MAX_CACHE_MB:
                raise ValueError(f"Imposta una cache da 0 a {MAX_CACHE_MB} MB.")
            if type(is_default) is not bool:
                raise ValueError("Mappa predefinita non valida.")
            source = MapSource(key=key, max_zoom=zoom, authorized=authorized,
                               cache_mb=cache_mb, is_default=is_default, **text)
            source.validate()
            sources[key] = source
        defaults = [source for source in sources.values() if source.is_default]
        if len(defaults) > 1:
            raise ValueError("Scegli una sola mappa predefinita.")
        if not defaults:
            key = "freemap" if "freemap" in sources else next(iter(sources))
            sources[key] = replace(sources[key], is_default=True)
        return sources

    def store(self, records, previous):
        sources = self.validate_sources(records)
        with self.lock:
            if self.closing or self.thread is not None:
                raise ValueError("Attendi la fine del download prima di modificare i provider.")
            if previous != [asdict(source) for source in self.sources.values()]:
                raise ValueError("I provider sono cambiati. Riapri la finestra per aggiornarli.")
            for source in sources.values():
                if self.sources.get(source.key) is None or self.sources[source.key].cache_mb != source.cache_mb:
                    TileCache(self.directory, source).make_room()
            save_preferences(self.preferences, [asdict(source) for source in sources.values()])
            self.sources = sources
            self.job.update(message="", revision=self.job["revision"] + 1)

    def status(self):
        with self.lock:
            return dict(self.job)

    def tile(self, key, z, x, y):
        source = self.sources.get(key)
        if source is None or not source.cache_mb or any(
                                 not part.isascii() or not part.isdecimal() or len(part) > 10
                                 for part in (z, x, y)):
            raise FileNotFoundError
        z, x, y = map(int, (z, x, y))
        if z > source.max_zoom or not (x < 2**z and y < 2**z):
            raise FileNotFoundError
        path = tile_path(self.directory, source.cache_key, (z, x, y))
        with path.open("rb") as stream:
            data = stream.read(MAX_TILE_BYTES + 1)
        mime = image_type(data) if len(data) <= MAX_TILE_BYTES else None
        if mime is None:
            raise FileNotFoundError
        return data, mime

    def start(self, payload):
        key, zoom, pixels = (payload.get(name) for name in ("provider", "zoom", "pixels"))
        if (type(zoom) is not int or not MIN_OFFLINE_ZOOM <= zoom <= 22
                or not isinstance(pixels, list) or len(pixels) != 4
                or any(type(value) not in (int, float) or not -2**31 <= value <= 2**31
                       or not isfinite(value) for value in pixels)
                or pixels[0] >= pixels[2] or pixels[1] >= pixels[3]):
            raise ValueError("Inquadra un’area valida con zoom almeno 12.")
        tiles = view_tiles(pixels, zoom)
        if not tiles:
            raise ValueError("La vista non contiene tasselli.")
        with self.lock:
            source = self.sources.get(key) if isinstance(key, str) else None
            if source is None or not source.authorized:
                raise ValueError("Configura una fonte autorizzata in Gestione provider.")
            if not source.cache_mb:
                raise ValueError("Imposta una cache maggiore di 0 MB in Gestione provider.")
            if zoom > source.max_zoom:
                raise ValueError("Lo zoom supera il dettaglio disponibile per il provider.")
            if self.closing or self.thread is not None:
                raise ValueError("Download già in corso o console in chiusura.")
            self.cancelled.clear()
            self.job.update(running=True, done=0, total=len(tiles), message="")
            self.thread = Thread(target=self.download, args=(source, tiles))
            self.thread.start()

    def download(self, source, tiles):
        error = "Download cartografia non completato."
        try:
            error = download_tiles(self.directory, source, tiles, f"RescueTrack/{__version__}",
                                   self.timing, self.cancelled, self.progress, image_type)
        finally:
            with self.lock:
                message = error or ("Download annullato" if self.cancelled.is_set() else "Mappa pronta offline")
                self.job.update(running=False, message=message, revision=self.job["revision"] + 1)
                self.thread = None

    def progress(self, count):
        with self.lock:
            self.job["done"] = count

    def cancel(self, *, closing=False):
        with self.lock:
            if closing:
                self.closing = True
            self.cancelled.set()
            return self.thread
