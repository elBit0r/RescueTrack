"""Tile cache and offline map downloads."""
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
        opener = build_opener(TileRedirect())
        for index, tile in enumerate(tiles, 1):
            if cancelled.is_set():
                break
            path = tile_path(directory, source.cache_key, tile)
            if not tile_is_current(path, cutoff, valid):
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
                path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
                    temporary_path = Path(temporary.name)
                    try:
                        temporary.write(data)
                        temporary.close()
                        temporary_path.replace(path)
                    finally:
                        temporary_path.unlink(missing_ok=True)
            progress(index)
    except (HTTPException, OSError, ValueError) as exc:
        logging.warning("Download cartografia %s: %s", source.key, exc)
        error = str(exc)
    return error
