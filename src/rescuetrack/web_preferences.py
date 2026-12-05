"""Operational preferences stored alongside the web console's data."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .config import RECEIVER_FIELDS, validate_receiver


def receiver_preferences(path, config):
    defaults = {key: getattr(config, key) for key in RECEIVER_FIELDS}
    return validate_receiver(read_preferences(path, defaults))


def read_preferences(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_preferences(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(values, stream, ensure_ascii=False)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
