"""Select a local decoder or install the pinned upstream Linux AppImage."""

from hashlib import sha256
from http.client import HTTPException
import os
from pathlib import Path
import platform
from shutil import which
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.request import Request, urlopen

from .version import __version__


DSD_NEO_VERSION = "2.13.0"
RELEASE_URL = f"https://github.com/arancormonk/dsd-neo/releases/download/v{DSD_NEO_VERSION}"
BUILDS = {
    "x86_64": "c2add0b58d866f92dc27f677aaa29ae48202423ccc65cd65323716616dbdccf3",
    "aarch64": "8b7d8e7d1806d6b33b42c12cd8e033983bdf206957a942c56b7cacf32c98c0be",
}
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024


def release_architecture():
    machine = platform.machine().lower()
    return machine if platform.system() == "Linux" and machine in BUILDS else None


def decoder_directory():
    data_home = Path(os.environ.get("XDG_DATA_HOME") or "")
    if not data_home.is_absolute():
        data_home = Path.home() / ".local" / "share"
    return data_home / "rescuetrack" / "decoder"


def install_decoder(directory, cancelled, progress):
    arch = release_architecture()
    if arch is None:
        raise ValueError("Installazione automatica disponibile su Linux x86_64 e ARM64.")
    name = f"dsd-neo-linux-{arch}-portable-v{DSD_NEO_VERSION}.AppImage"
    request = Request(f"{RELEASE_URL}/{name}", headers={"User-Agent": f"RescueTrack/{__version__}"})
    if cancelled.is_set():
        raise InterruptedError("Installazione annullata.")
    deadline = monotonic() + 180
    try:
        with urlopen(request, timeout=10) as response:
            return save_appimage(response, directory, name=name, expected=BUILDS[arch],
                                 cancelled=cancelled, progress=progress, deadline=deadline)
    except HTTPException as error:
        raise OSError(f"Download di DSD-neo interrotto: {error}") from error


def select_decoder(value, directory):
    value = value.strip()
    if not value:
        raise ValueError("Indicare l’eseguibile o selezionare un file AppImage.")
    path = Path(value).expanduser()
    if "/" not in value and "\\" not in value:
        installed = which(value)
        if installed:
            return Path(installed).absolute()
    path = path.resolve()
    if not path.is_file():
        raise ValueError(f"File del decoder non trovato: {path}")
    if os.access(path, os.X_OK):
        return path
    if platform.system() == "Linux" and path.suffix.lower() == ".appimage":
        with path.open("rb") as source:
            header = source.read(11)
            if not header.startswith(b"\x7fELF") or header[8:] != b"AI\x02":
                raise ValueError("Il file selezionato non è un’AppImage di tipo 2.")
            source.seek(0)
            return save_appimage(source, directory)
    raise ValueError(f"Il file del decoder non è eseguibile: {path}")


def save_appimage(source, directory, *, name=None, expected=None, cancelled=None, progress=None, deadline=None):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary_path = None
    digest = sha256()
    size = 0
    try:
        with NamedTemporaryFile(dir=directory, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            while chunk := source.read(128 * 1024):
                if cancelled is not None and cancelled.is_set():
                    raise InterruptedError("Installazione annullata.")
                if deadline is not None and monotonic() > deadline:
                    raise TimeoutError("Tempo massimo per il download superato.")
                size += len(chunk)
                if expected is not None and size > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Il download supera la dimensione prevista per DSD-neo.")
                digest.update(chunk)
                temporary.write(chunk)
                if progress is not None:
                    progress(size)
            checksum = digest.hexdigest()
            if expected is not None and checksum != expected:
                raise ValueError("Checksum SHA-256 non valido. Il decoder precedente è stato conservato.")
            temporary_path.chmod(0o700)
            temporary.flush()
            os.fsync(temporary.fileno())
        if cancelled is not None and cancelled.is_set():
            raise InterruptedError("Installazione annullata.")
        destination = directory / (name or f"dsd-neo-locale-{checksum}.AppImage")
        temporary_path.replace(destination)
        return destination
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
