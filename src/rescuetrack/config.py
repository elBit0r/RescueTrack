from dataclasses import dataclass, field
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

from .file_lock import file_lock


def default_config_path() -> Path:
    return Path.home() / ".config" / "rescuetrack" / "config.toml"


def data_directory(config_path: Path) -> Path:
    if config_path == default_config_path():
        return Path.home() / "RescueTrack" / "data"
    return config_path.resolve().parent / "data"


def initialize_storage(config_path: Path) -> None:
    if config_path != default_config_path():
        return
    data_directory(config_path).mkdir(parents=True, exist_ok=True)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(config_path.parent / ".config.lock"):
        try:
            with config_path.open("x", encoding="utf-8") as stream:
                stream.write(
                    "# Impostare frequency_hz con la frequenza della radio in Hz.\n"
                    'decoder = "dsd-neo"\n'
                    "rtl_device = 0\n"
                )
        except FileExistsError:
            pass


RECEIVER_RANGES = {
    "rtl_device": (0, 2**31 - 1),
    "gain_db": (0, 49),
    "ppm": (-(2**31), 2**31 - 1),
}
RECEIVER_FIELDS = (*RECEIVER_RANGES, "auto_ppm")


def validate_receiver(values):
    for key, (low, high) in RECEIVER_RANGES.items():
        value = values.get(key)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} deve essere un intero tra {low} e {high}")
    if type(values.get("auto_ppm")) is not bool:
        raise ValueError("auto_ppm deve essere true o false")
    return {key: values[key] for key in RECEIVER_FIELDS}


@dataclass(frozen=True)
class Config:
    raw_dir: Path
    gpx_dir: Path
    frequency_hz: int | None = None
    rtl_device: int = 0
    gain_db: int = 0
    ppm: int = 0
    decoder: str = "dsd-neo"
    auto_ppm: bool = True
    offline_tile_urls: dict[str, str] = field(default_factory=dict)
    tls_cert_file: Path | None = None
    tls_key_file: Path | None = None
    web_hostname: str | None = None
    sync_timeout_minutes: int = 5
    decoder_retention_days: int = 0
    audio_retention_days: int = 0
    capture_retention_mib: int = 0

    @classmethod
    def defaults(cls, path: Path) -> "Config":
        data = data_directory(path)
        archive = data if path == default_config_path() else data / "gpx"
        return cls(raw_dir=data / "raw", gpx_dir=archive)

    @classmethod
    def load(cls, path: Path) -> "Config":
        with path.open("rb") as stream:
            values = tomllib.load(stream)
        defaults = cls.defaults(path)
        for key in ("raw_dir", "gpx_dir"):
            default = getattr(defaults, key)
            values[key] = (path.resolve().parent / Path(values.get(key, default)).expanduser()).resolve()
        tls_files = ("tls_cert_file", "tls_key_file")
        if any(key in values for key in tls_files):
            for key in tls_files:
                value = values.get(key)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("Configura tls_cert_file e tls_key_file con entrambi i percorsi PEM.")
                values[key] = (path.resolve().parent / Path(value).expanduser()).resolve()
        if "web_hostname" in values:
            hostname = values["web_hostname"]
            if not isinstance(hostname, str) or not 1 <= len(hostname) <= 253 or not all(
                re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                for label in hostname.split(".")
            ):
                raise ValueError("web_hostname deve essere un nome DNS senza porta.")
            values["web_hostname"] = hostname.lower()
        config = cls(**values)
        validate_receiver({key: getattr(config, key) for key in RECEIVER_FIELDS})
        for key in ("sync_timeout_minutes", "decoder_retention_days", "audio_retention_days",
                    "capture_retention_mib"):
            value = getattr(config, key)
            if type(value) is not int or value < 0:
                raise ValueError(f"{key} deve essere un intero non negativo")
        if not isinstance(config.offline_tile_urls, dict):
            raise ValueError("offline_tile_urls deve essere una tabella TOML")
        for provider, template in config.offline_tile_urls.items():
            if provider not in {"OpenStreetMap", "OpenTopoMap", "FreeMap"}:
                raise ValueError(f"Sorgente offline sconosciuta: {provider}")
            if not isinstance(template, str) or any(
                marker not in template for marker in ("{z}", "{x}", "{y}")
            ):
                raise ValueError(f"L'URL offline di {provider} deve contenere {{z}}, {{x}} e {{y}}")
            sample = template.replace("{z}", "15").replace("{x}", "1").replace("{y}", "1").replace("{s}", "a")
            url = urlsplit(sample)
            host = (url.hostname or "").rstrip(".")
            if url.scheme not in {"https", "http"} or not host or "{" in sample or "}" in sample:
                raise ValueError(f"URL offline non valido per {provider}")
            if host == "tile.openstreetmap.org" or host.endswith(".tile.openstreetmap.org"):
                raise ValueError("Il server pubblico OpenStreetMap non consente il download offline")
        frequency = config.frequency_hz
        if frequency is not None and (type(frequency) is not int or not 1 <= frequency <= 2**32 - 1):
            raise ValueError("frequency_hz deve essere un intero tra 1 e 4294967295")
        if not isinstance(config.decoder, str) or not config.decoder.strip():
            raise ValueError("decoder deve indicare un eseguibile")
        if "/" in config.decoder or "\\" in config.decoder:
            values["decoder"] = str((path.resolve().parent / Path(config.decoder).expanduser()).resolve())
            config = cls(**values)
        return config
