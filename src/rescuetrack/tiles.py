"""Tile cache and offline map downloads."""
from collections import OrderedDict
from http.client import HTTPException
import logging
import math
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, time
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .maps import public_osm


MIN_OFFLINE_ZOOM = 12
TILE_MAX_AGE_DAYS = 30
MAX_TILES = 512
TILES_PER_MINUTE = 60
MAX_TILE_BYTES = 2 * 1024 * 1024


def tile_is_current(path, cutoff, valid):
    try:
        info = path.stat()
        return (
            info.st_mtime >= cutoff
            and 0 < info.st_size <= MAX_TILE_BYTES
            and valid(path.read_bytes())
        )
    except OSError:
        return False


def tile_path(directory, provider, tile):
    z, x, y = tile
    return directory / provider / str(z) / str(x) / str(y)


class TileCache:
    def __init__(self, directory, source):
        self.limit = source.cache_mb * 1_000_000
        entries = []
        for root in directory.glob(source.key + "-" + "[0-9a-f]" * 24):
            for path in root.glob("[0-9]*/[0-9]*/[0-9]*"):
                if path.is_file() and all(part.isdecimal() for part in path.relative_to(root).parts):
                    info = path.stat()
                    entries.append((info.st_mtime_ns, path, info.st_size))
        self.evictable = OrderedDict((path, size) for _, path, size in sorted(entries))
        self.used = sum(self.evictable.values())

    def make_room(self, additional=0, protected=0):
        if protected > self.limit:
            raise ValueError("La vista supera il limite della cache. Aumenta la cache o riduci l’area.")
        while self.used + additional > self.limit and self.evictable:
            path = next(iter(self.evictable))
            path.unlink(missing_ok=True)
            self.used -= self.evictable.pop(path)


def view_tiles(pixels, zoom):
    left, top, right, bottom = pixels
    world = 2 ** zoom
    x_min = math.floor(left / 256)
    x_count = min(world, math.ceil(right / 256) - x_min)
    y_min = max(0, math.floor(top / 256))
    y_end = min(world, math.ceil(bottom / 256))
    if x_count * max(0, y_end - y_min) > MAX_TILES:
        raise ValueError(
            f"La vista supera il limite di {MAX_TILES} tasselli. Riduci lo zoom massimo e riprova."
        )
    return [(zoom, x % world, y)
            for x in range(x_min, x_min + x_count)
            for y in range(y_min, y_end)]


class TileRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if public_osm(newurl):
            raise ValueError("Il reindirizzamento punta al server pubblico OpenStreetMap.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_tiles(directory, source, tiles, user_agent, next_request_at, cancelled, progress, valid):
    cutoff = time() - TILE_MAX_AGE_DAYS * 86400
    error = ""
    try:
        if not source.authorized:
            raise ValueError("Il download della fonte non è autorizzato.")
        source.validate()
        cache = TileCache(directory, source)
        cache.make_room()
        opener = build_opener(TileRedirect())
        protected = 0
        for index, tile in enumerate(tiles, 1):
            if cancelled.is_set():
                break
            path = tile_path(directory, source.cache_key, tile)
            old_size = cache.evictable.pop(path, 0)
            if tile_is_current(path, cutoff, valid):
                protected += old_size
            else:
                z, x, y = tile
                request = Request(source.download_url.format(s="abc"[(x + y) % 3], z=z, x=x, y=y),
                                  headers={"User-Agent": user_agent})
                remaining = next_request_at.get(source.key, 0) - monotonic()
                if cancelled.wait(max(0, remaining)):
                    break
                next_request_at[source.key] = monotonic() + 60 / TILES_PER_MINUTE
                with opener.open(request, timeout=8) as response:
                    data = response.read(MAX_TILE_BYTES + 1)
                if len(data) > MAX_TILE_BYTES or not valid(data):
                    raise ValueError("Il provider ha restituito un tassello non valido.")
                cache.make_room(len(data) - old_size, protected + len(data))
                path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
                    temporary_path = Path(temporary.name)
                    try:
                        temporary.write(data)
                        temporary.close()
                        temporary_path.replace(path)
                    finally:
                        temporary_path.unlink(missing_ok=True)
                cache.used += len(data) - old_size
                protected += len(data)
            progress(index)
    except (HTTPException, OSError, ValueError) as exc:
        logging.warning("Download cartografia %s: %s", source.key, exc)
        error = str(exc)
    return error
