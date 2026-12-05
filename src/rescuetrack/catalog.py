"""Persistent channel and radio catalogs."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .config import data_directory
from .file_lock import file_lock


PROFILE_ICONS = ("Radio", "Squadra", "Veicolo", "Base")


@dataclass
class Channel:
    name: str
    frequency: int
    notes: str = ""


@dataclass
class Profile:
    radio_id: int
    name: str = "Operatore sconosciuto"
    notes: str = ""
    icon: str = "Radio"
    color: str = "#247cb6"


class Catalog:
    def __init__(self, config_path, config):
        self.path = data_directory(config_path) / "catalog.json"
        initial_channel = (Channel("Canale di esempio", 433_450_123, "Frequenza dimostrativa per la beta")
                           if config.frequency_hz is None else Channel("Canale configurato", config.frequency_hz))
        initial_profile = Profile(1234567, "Radio di esempio", "ID dimostrativo per la beta")
        self.defaults = {"channels": [asdict(initial_channel)], "profiles": [asdict(initial_profile)],
                         "default_frequency": None, "auto_listen": False}

    def lock(self):
        return file_lock(self.path.with_suffix(".lock"))

    def read(self):
        return {**self.defaults, **self.read_stored()}

    @staticmethod
    def revision(records, key):
        state = (records[key], None)
        if key == "channels":
            state = (records[key], records["default_frequency"], records["auto_listen"])
        return sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()

    def read_stored(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def write(self, records):
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                json.dump(records, stream, ensure_ascii=False)
                stream.close()
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)

    def store(self, key, records, *, previous, default_frequency=..., auto_listen=...):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock():
            stored = self.read_stored()
            if previous != self.revision({**self.defaults, **stored}, key):
                raise ValueError("Il catalogo è cambiato. Riapri la finestra per aggiornarlo.")
            saved = {**stored, key: records}
            if key == "channels":
                frequencies = {record["frequency"] for record in records}
                if len(frequencies) != len(records):
                    raise ValueError("Ogni canale deve avere una frequenza diversa.")
                if default_frequency is ...:
                    prior = saved.get("default_frequency")
                    default_frequency = prior if type(prior) is int and prior in frequencies else None
                if default_frequency is not None and (
                    type(default_frequency) is not int or default_frequency not in frequencies
                ):
                    raise ValueError("Scegli una frequenza predefinita presente nell’elenco dei canali.")
                saved["default_frequency"] = default_frequency
                if auto_listen is not ...:
                    if type(auto_listen) is not bool:
                        raise ValueError("L’ascolto automatico richiede un valore booleano.")
                    saved["auto_listen"] = auto_listen
            self.write(saved)


def validate_records(key, records):
    if not isinstance(records, list) or len(records) > 500:
        raise ValueError("Sono ammesse al massimo 500 voci.")
    profiles = key == "profiles"
    number = "radio_id" if profiles else "frequency"
    limit = 0xFFFFFF if profiles else 2**32 - 1
    seen = set()
    normalized = []
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Voce non valida.")
        name, notes, value = record.get("name"), record.get("notes", ""), record.get(number)
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise ValueError("Il nome deve contenere da 1 a 200 caratteri.")
        if not isinstance(notes, str) or len(notes) > 2000:
            raise ValueError("Le note possono contenere fino a 2000 caratteri.")
        if type(value) is not int or not 1 <= value <= limit:
            raise ValueError(f"{'ID radio' if profiles else 'Frequenza'} non valido.")
        if profiles:
            icon, color = record.get("icon"), record.get("color")
            if value in seen:
                raise ValueError(f"ID radio duplicato: {value}.")
            if icon not in PROFILE_ICONS or not isinstance(color, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
                raise ValueError("Icona o colore non valido.")
            seen.add(value)
            normalized.append(asdict(Profile(value, name.strip(), notes, icon, color)))
        else:
            normalized.append(asdict(Channel(name.strip(), value, notes)))
    return normalized
