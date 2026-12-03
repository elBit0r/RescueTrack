from http.client import HTTPException
import logging
import math
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event
from time import monotonic, time
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PyQt6.QtCore import QBuffer, QIODevice, QMimeDatabase, QObject, QRunnable, pyqtSignal
from PyQt6.QtGui import QImage
from PyQt6.QtWebEngineCore import QWebEngineUrlRequestJob, QWebEngineUrlScheme, QWebEngineUrlSchemeHandler

from ..maps import public_osm


SCHEME = b"rescuetrack-tile"
MIN_OFFLINE_ZOOM = 12
TILE_MAX_AGE_DAYS = 30
MAX_TILES = 512
TILES_PER_MINUTE = 60
MAX_TILE_BYTES = 2 * 1024 * 1024


def tile_is_current(path, cutoff):
    try:
        info = path.stat()
        return (
            info.st_mtime >= cutoff
            and 0 < info.st_size <= MAX_TILE_BYTES
            and not QImage.fromData(path.read_bytes()).isNull()
        )
    except OSError:
        return False


def register_tile_scheme():
    QWebEngineUrlScheme.registerScheme(QWebEngineUrlScheme(SCHEME))


def tile_path(directory, provider, tile):
    z, x, y = tile
    return directory / provider / str(z) / str(x) / str(y)


def view_tiles(view, first_zoom, last_zoom):
    left, top, right, bottom = view["pixels"]
    tiles = []
    for z in range(first_zoom, last_zoom + 1):
        scale = 2 ** (z - view["zoom"]) / 256
        world = 2 ** z
        x_min = math.floor(left * scale)
        x_count = min(world, math.ceil(right * scale) - x_min)
        y_min = max(0, math.floor(top * scale))
        y_end = min(world, math.ceil(bottom * scale))
        if len(tiles) + x_count * max(0, y_end - y_min) > MAX_TILES:
            raise ValueError(
                f"La vista supera il limite di {MAX_TILES} tasselli. Riduci lo zoom massimo e riprova."
            )
        for x in range(x_min, x_min + x_count):
            for y in range(y_min, y_end):
                tiles.append((z, x % world, y))
    return tiles


class LocalTiles(QWebEngineUrlSchemeHandler):
    def __init__(self, directory: Path, parent):
        super().__init__(parent)
        self.directory = directory
        self.sources = set()

    def requestStarted(self, job):
        provider, *coordinates = job.requestUrl().path().lstrip("/").split("/")
        if provider not in self.sources or (
            len(coordinates) != 3 or any(not part.isascii() or not part.isdecimal() for part in coordinates)
        ):
            job.fail(QWebEngineUrlRequestJob.Error.UrlInvalid)
            return
        try:
            data = (self.directory / provider).joinpath(*coordinates).read_bytes()
        except OSError:
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        mime = QMimeDatabase().mimeTypeForData(data).name()
        buffer = QBuffer(job)
        buffer.setData(data)
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(mime.encode("ascii"), buffer)


class DownloadSignals(QObject):
    progress = pyqtSignal(int)
    finished = pyqtSignal(str)


class TileRedirect(HTTPRedirectHandler):
    def __init__(self, *, public_osm_test_confirmed=False):
        self.public_osm_test_confirmed = public_osm_test_confirmed

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if public_osm(newurl) and not (self.public_osm_test_confirmed and public_osm(req.full_url)):
            raise ValueError("Il reindirizzamento punta al server pubblico OpenStreetMap.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class TileDownload(QRunnable):
    def __init__(self, directory, source, tiles, user_agent, next_request_at):
        super().__init__()
        self.directory = directory
        self.source = source
        self.tiles = tiles
        self.user_agent = user_agent
        self.next_request_at = next_request_at
        self.cancelled = Event()
        self.signals = DownloadSignals()

    def run(self):
        cutoff = time() - TILE_MAX_AGE_DAYS * 86400
        error = ""
        try:
            if not self.source.authorized:
                raise ValueError("Il download della fonte non è autorizzato.")
            self.source.validate()
            opener = build_opener(TileRedirect(public_osm_test_confirmed=self.source.public_osm_test_confirmed))
            for index, tile in enumerate(self.tiles, 1):
                if self.cancelled.is_set():
                    break
                path = tile_path(self.directory, self.source.cache_key, tile)
                if not tile_is_current(path, cutoff):
                    z, x, y = tile
                    request = Request(self.source.download_url.format(s="abc"[(x + y) % 3], z=z, x=x, y=y),
                                      headers={"User-Agent": self.user_agent})
                    remaining = self.next_request_at.get(self.source.key, 0) - monotonic()
                    if self.cancelled.wait(max(0, remaining)):
                        break
                    self.next_request_at[self.source.key] = monotonic() + 60 / TILES_PER_MINUTE
                    with opener.open(request, timeout=8) as response:
                        data = response.read(MAX_TILE_BYTES + 1)
                    if len(data) > MAX_TILE_BYTES or QImage.fromData(data).isNull():
                        raise ValueError("Il provider ha restituito un tassello non valido.")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
                        temporary_path = Path(temporary.name)
                        try:
                            temporary.write(data)
                            temporary.close()
                            temporary_path.replace(path)
                        finally:
                            temporary_path.unlink(missing_ok=True)
                self.signals.progress.emit(index)
        except (HTTPException, OSError, ValueError) as exc:
            logging.warning("Download cartografia %s: %s", self.source.key, exc)
            error = str(exc)
        self.signals.finished.emit(error)
