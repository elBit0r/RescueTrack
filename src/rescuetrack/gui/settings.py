import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from PyQt6.QtCore import QSettings

from ..config import Config
from ..maps import DEFAULT_MAPS, MapSource


PROFILE_ICONS = ("Radio", "Squadra", "Veicolo", "Base")


@dataclass
class Channel:
    name: str
    frequency: int
    notes: str = ""

    @property
    def label(self):
        mhz, hz = divmod(self.frequency, 1_000_000)
        return f"{self.name} — {mhz}.{hz:06d}".rstrip("0").rstrip(".") + " MHz"


@dataclass
class Profile:
    radio_id: int
    name: str = "Operatore sconosciuto"
    notes: str = ""
    icon: str = "Radio"
    color: str = "#247cb6"


class Preferences:
    def __init__(self, path: Path):
        self.qt = QSettings("RescueTrack", "Console DMR")
        self.warning = ""
        try:
            self.base = Config.load(path)
        except FileNotFoundError:
            self.base = Config.defaults(path)
        except (OSError, ValueError, TypeError) as error:
            self.warning = str(error)
            self.base = Config.defaults(path)
        defaults = [
            replace(source, offline_url=self.base.offline_tile_urls.get(source.name, ""))
            for source in DEFAULT_MAPS
        ]
        self.maps = [MapSource(**entry) for entry in self.read("maps", [asdict(item) for item in defaults])]
        self.receiver = self.read("receiver", {})
        if self.base.frequency_hz is None:
            initial_channel = Channel("Canale di esempio", 433_450_123, "Frequenza dimostrativa per la beta")
        else:
            initial_channel = Channel("Canale configurato", self.base.frequency_hz)
        self.channels = [Channel(**entry) for entry in self.read("channels", [asdict(initial_channel)])]
        initial_profile = Profile(1234567, "Radio di esempio", "ID dimostrativo per la beta")
        profiles = self.read("profiles", [asdict(initial_profile)])
        self.profiles = {profile.radio_id: profile for profile in (Profile(**entry) for entry in profiles)}
        self.options = self.read("options", {"theme": "Scuro", "stale": 900, "auto_scroll": True})

    def config(self, frequency=None):
        values = {**asdict(self.base), **self.receiver, "frequency_hz": frequency}
        for key in ("raw_dir", "gpx_dir"):
            values[key] = Path(values[key]).expanduser().resolve()
        return Config(**values)

    def read(self, key, default):
        return json.loads(self.qt.value(key, json.dumps(default), type=str))

    def store(self, key, value):
        self.qt.setValue(key, json.dumps(value, ensure_ascii=False))
        self.qt.sync()
        if self.qt.status() != QSettings.Status.NoError:
            raise OSError("Impossibile salvare le preferenze")

    def profile(self, radio_id):
        return self.profiles.get(radio_id) or Profile(radio_id)
