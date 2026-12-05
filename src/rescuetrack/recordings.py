"""Read the finalized per-call files published by DSD-neo."""

import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


JOURNAL_NAME = "calls.jsonl"
WAV_DIRECTORY = "calls"
DMR_IDS = re.compile(r"_TGT_([0-9]{1,8})_SRC_([0-9]{1,8})(?=[_.-])")


@dataclass(frozen=True)
class Recording:
    path: Path
    started: datetime
    duration_ms: int
    source: int | None
    target: int | None
    slot: int | None
    target_kind: str | None


def radio_id(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 8:
        number = int(value)
        if 1 <= number <= 0xFFFFFF:
            return number
    return None


class RecordingJournal:
    def __init__(self, capture: Path):
        self.capture = capture
        self.offset = 0

    def poll(self):
        try:
            stream = (self.capture / JOURNAL_NAME).open("rb")
        except FileNotFoundError:
            return
        with stream:
            stream.seek(self.offset)
            while line := stream.readline():
                if not line.endswith(b"\n"):
                    break
                self.offset = stream.tell()
                try:
                    record = self.parse(json.loads(line))
                except (ValueError, TypeError, KeyError, OverflowError, OSError):
                    logging.warning("Riga non valida nel journal audio %s", self.capture)
                    continue
                if record is not None:
                    yield record

    def parse(self, entry):
        if not isinstance(entry, dict) or entry.get("v") != 1 or entry.get("type") != "publish":
            return None
        name = Path(entry["file"]).name
        if not name.endswith(".wav") or name.startswith("TEMP_"):
            return None
        path = self.capture / WAV_DIRECTORY / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size <= 44:
            return None
        started = datetime.fromtimestamp(entry["start"], UTC)
        duration = entry["duration_ms"]
        if type(duration) is not int or duration <= 0:
            return None
        slot = {0: 1, 1: 2}.get(entry.get("slot"))
        kind = None
        if "_PRIVATE_" in name:
            kind = "radio"
        elif "_GROUP_" in name:
            kind = "group"
        source = radio_id(entry.get("source"))
        target = radio_id(entry.get("target"))
        if identities := DMR_IDS.search(name):
            target = target or radio_id(identities[1])
            source = source or radio_id(identities[2])
        return Recording(path, started, duration, source, target, slot, kind)
