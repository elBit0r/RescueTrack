"""Read UTF-16LE DMR Short Data messages from DSD-neo diagnostics."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import re

from .models import Communication, Position
from .xml_text import xml_text


HEADER = re.compile(
    r"Slot (\d+) Data Header - (?:Group|Indiv) - Short Data: Defined - "
    r"(?:Response Requested - )?Source: (\d+) Target: (\d+)"
)
FORMAT = re.compile(r"SD:D .*?PADb (\d+) - FMT 15 \[UTF-16LE\]")
TEXT = "Short Data Text (declared UTF-16LE; decoded UTF-16LE):"
PDU = re.compile(r"Slot (\d+) - Multi Block PDU Message")
HEX = re.compile(r"(?:[0-9a-fA-F]{2})+")
NUMBER = r"[+-]?[0-9]{1,3}\.[0-9]+"
COORDINATES = re.compile(
    rf"(?<![\w.+-])(?:geo:)?({NUMBER})\s*[,;]\s*({NUMBER})(?![\w.])", re.I
)
LABELED_COORDINATES = re.compile(
    rf"\blat(?:itudine|itude)?\s*[:=]\s*({NUMBER})[\s,;]+"
    rf"lon(?:gitudine|gitude|g)?\s*[:=]\s*({NUMBER})(?![\w.])", re.I
)


def sms_coordinates(message):
    pairs = {
        (Decimal(match[1]), Decimal(match[2]))
        for pattern in (COORDINATES, LABELED_COORDINATES)
        for match in pattern.finditer(message)
    }
    if len(pairs) == 1:
        latitude, longitude = pairs.pop()
        if -90 <= latitude <= 90 and -180 <= longitude <= 180:
            return latitude, longitude
    return None


class ShortDataSms:
    def __init__(self):
        self.reset()

    def reset(self):
        self.header = None
        self.padding = None
        self.pending_text = False
        self.payload = None

    def feed(self, line: str, sync_time: str | None) -> Communication | None:
        line = line.strip()
        if " Data Header - " in line or line == "Sync: no sync" or "CRC ERR" in line:
            self.reset()
            self.header = HEADER.fullmatch(line)
        if self.header is None:
            return None
        if match := FORMAT.match(line):
            self.padding = int(match[1])
        elif line.startswith(TEXT) and self.padding is not None:
            message = line.removeprefix(TEXT).strip()
            if message:
                return self.event(message, sync_time)
            self.pending_text = True
        elif self.pending_text and (match := PDU.fullmatch(line)):
            self.payload = bytearray() if match[1] == self.header[1] else None
        elif self.payload is not None:
            if HEX.fullmatch(line):
                self.payload.extend(bytes.fromhex(line))
            else:
                packet = bytes(self.payload)
                # The captured Hytera PDU has a two-byte prefix, optional
                # padding, and a four-byte CRC at the end.
                end = len(packet) - 4 - self.padding // 8
                if self.padding % 8 == 0 and end > 2 and packet.startswith(b"\0\0"):
                    try:
                        message = packet[2:end].decode("utf-16le").rstrip("\0").strip()
                    except UnicodeDecodeError:
                        message = ""
                    if message:
                        return self.event(message, sync_time, packet)
                self.reset()
        return None

    def event(self, message, sync_time, packet=None):
        _, source, target = map(int, self.header.groups())
        self.reset()
        if not (0 < source <= 0xFFFFFF and sync_time):
            return None
        now = datetime.now(UTC)
        try:
            hour, minute, second = map(int, sync_time.split(":"))
            received = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
        except ValueError:
            return None
        if received - now > timedelta(hours=12):
            received -= timedelta(days=1)
        message = xml_text(message)
        coords = sms_coordinates(message)
        position = Position(source, *coords, received, sms_text=message) if coords else None
        return Communication(source, received, "SMS", message, position=position,
                             source_log=f"DMR Short Data · {source} → {target}", packet=packet,
                             waypoint=position is not None)
