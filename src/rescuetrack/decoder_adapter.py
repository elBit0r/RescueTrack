from datetime import UTC, datetime, tzinfo
from decimal import Decimal
from pathlib import Path
import re
from typing import Protocol

from .config import Config
from .models import Communication, Position
from .recordings import JOURNAL_NAME, WAV_DIRECTORY


def decoder_command(decoder: str, *arguments: str) -> list[str]:
    appimage_options = ["--appimage-extract-and-run"] if decoder.lower().endswith(".appimage") else []
    return [decoder, *appimage_options, *arguments]


class DecoderAdapter(Protocol):
    def command(self, config: Config, position_log: Path, *, recording=False) -> list[str]: ...

    def parse(self, line: str) -> Position: ...


class DsdNeoAdapter:
    def __init__(self, log_timezone: tzinfo = UTC):
        self.log_timezone = log_timezone

    def command(self, config: Config, position_log: Path, *, recording=False) -> list[str]:
        if config.frequency_hz is None:
            raise ValueError("Impostare frequency_hz in config.toml")
        # Six decimal places in MHz preserve the configured integer Hz.
        mhz, hz = divmod(config.frequency_hz, 1_000_000)
        source = f"rtl:{config.rtl_device}:{mhz}.{hz:06d}M:{config.gain_db}:{config.ppm}:48:0:2"
        command = decoder_command(config.decoder, "-fs", "-i", source, "-o", "null", "-L", str(position_log), "-Z")
        if recording:
            directory = position_log.parent
            command.extend(("-P", "-7", str(directory / WAV_DIRECTORY),
                            "--wav-journal", str(directory / JOURNAL_NAME)))
        if config.auto_ppm:
            command.append("--auto-ppm")
        return command

    def parse(self, line: str) -> Position:
        event = self.decode(line)
        if event.position is None or event.radio_id is None:
            raise ValueError(event.data if event.radio_id else "ID radio DMR non valido")
        return event.position

    def decode(self, line: str) -> Communication:
        fields = line.rstrip("\r\n").split("\t")
        # Some builds append a tab after the heading.
        if len(fields) == 8 and not fields[-1].strip():
            fields.pop()
        if len(fields) != 7:
            raise ValueError("attesi sette campi nel log -L")
        date, time, source, lat, lon, speed, heading = (field.strip() for field in fields)
        if not re.fullmatch(r"[0-9]{1,8}", source) or not 0 <= int(source) <= 0xFFFFFF:
            raise ValueError("ID radio DMR non valido")
        embedded_gps = bool(re.fullmatch(r"[0-9]{8}", date) and re.fullmatch(r"[0-9]{6}", time))
        if embedded_gps:
            stamp = datetime.strptime(f"{date} {time}", "%Y%m%d %H%M%S")
        else:
            stamp = datetime.strptime(date.replace("/", "-") + " " + time, "%Y-%m-%d %H:%M:%S")
        candidates = {
            stamp.replace(tzinfo=self.log_timezone, fold=fold).astimezone(UTC)
            for fold in (0, 1)
        }
        valid = {item for item in candidates if item.astimezone(self.log_timezone).replace(tzinfo=None) == stamp}
        if len(valid) != 1:
            raise ValueError("ora del log ambigua o inesistente nel fuso indicato")
        received = valid.pop()
        radio_id = int(source) or None
        try:
            latitude = self._number(lat, -90, 90)
            longitude = self._number(lon, -180, 180)
            velocity = self._number(speed, 0)
            course = self._number(heading, 0, 360)
        except ValueError as error:
            return Communication(radio_id, received, "GPS non valido", str(error), source_log=line)
        position = Position(radio_id, latitude, longitude, received, embedded_gps=embedded_gps) if radio_id else None
        fields = ["GPS"]
        if radio_id is None:
            fields.append("ID assente")
        if velocity:
            fields.append(f"{velocity} km/h")
        if course:
            fields.append(f"Direzione {course}°")
        return Communication(
            radio_id, received, "GPS", " · ".join(fields), position=position,
            source_log=line, speed_kmh=velocity, heading=course,
            anonymous_coordinates=(latitude, longitude) if radio_id is None else None,
        )

    @staticmethod
    def _number(value: str, minimum: int, maximum: int | None = None) -> Decimal:
        if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
            raise ValueError("valore numerico non valido")
        number = Decimal(value)
        if number < minimum or (maximum is not None and number > maximum):
            raise ValueError("valore numerico fuori intervallo")
        return number
