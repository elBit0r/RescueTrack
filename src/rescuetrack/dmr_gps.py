"""Read Hytera GPS reports from completed DSD-neo UDP-compressed PDUs."""

from datetime import UTC, datetime, time, timedelta, tzinfo
from decimal import Decimal
import re

from .models import Communication, Position


HEADER = re.compile(
    r"Slot ([12]) Data Header - Indiv - Confirmed Delivery - "
    r"(?:Response Requested - )?Source: (\d{1,8}) Target: (\d{1,8})"
)
SAP = re.compile(r"SAP 03 \[UDP Comp\].*? - PAD (\d{1,2})\b")
DATA_HEADER = re.compile(r"Slot ([12]) Data Header - ")
UNKNOWN_PORTS = ("Src Port Idx: 116 (Manufacturer Specific); "
                 "Dst Port Idx: 116 (Manufacturer Specific); Unknown Decode Format;")
PDU = re.compile(r"Slot ([12]) - Multi Block PDU Message")
HEX = re.compile(r"(?:[\da-fA-F]{2})+")
FIX = re.compile(rb"A(\d{6})(\d{6})([NS])(\d{4}\.\d{4})([EW])(\d{5}\.\d{4})")


def received_near_fix(fix: datetime, clock: time, zone: tzinfo) -> datetime:
    local_fix = fix.astimezone(zone)
    received = datetime.combine(local_fix.date(), clock, zone)
    if received - local_fix < -timedelta(hours=12):
        received += timedelta(days=1)
    elif received - local_fix > timedelta(hours=12):
        received -= timedelta(days=1)
    return received.astimezone(UTC)


def coordinate(raw: bytes, hemisphere: bytes, limit: int) -> Decimal:
    degrees, minutes = divmod(Decimal(raw.decode("ascii")), 100)
    if minutes >= 60 or degrees + minutes / 60 > limit:
        raise ValueError("Coordinate Hytera non valide")
    value = (degrees + minutes / 60).quantize(Decimal("0.0000001"))
    return -value if hemisphere in (b"S", b"W") else value


class HyteraGps:
    def __init__(self, log_timezone: tzinfo):
        self.log_timezone = log_timezone
        self.addresses = {}
        self.header = None
        self.packet = None
        self.unknown_ports = False

    def feed(self, line: str, clock: str | None) -> Communication | None:
        line = line.strip()
        if self.packet is not None:
            slot, address, payload = self.packet
            if HEX.fullmatch(line) and len(line) <= 256:
                payload.extend(bytes.fromhex(line))
                if len(payload) >= 10:
                    # The decoded dump includes outer padding and four CRC bytes.
                    end = 12 + int.from_bytes(payload[8:10], "big")
                    size = end + address[2] + 4
                    if size <= 128 and len(payload) < size:
                        return None
                    self.packet = None
                    if size <= 128 and size == len(payload) and clock is not None:
                        return self.decode(payload[:end], slot, *address[:2], clock)
                return None
            self.packet = None

        if header := DATA_HEADER.match(line):
            self.addresses.pop(header[1], None)
            self.header = HEADER.fullmatch(line)
        elif self.header is not None:
            if sap := SAP.match(line):
                slot, source, target = self.header.groups()
                self.addresses[slot] = int(source), int(target), int(sap[1])
            self.header = None
        if pdu := PDU.fullmatch(line):
            slot = pdu[1]
            address = self.addresses.pop(slot, None)
            if address is not None and self.unknown_ports:
                self.packet = slot, address, bytearray()
        elif line.endswith("Sync: no sync"):
            self.addresses.clear()
        self.unknown_ports = line == UNKNOWN_PORTS
        return None

    def decode(self, packet: bytes, slot: str, source: int, target: int,
               clock: str) -> Communication | None:
        # Port indices 116/116 and opcode 08C0 identify the observed report.
        if (not 0 < source <= 0xFFFFFF or not 0 <= target <= 0xFFFFFF
                or packet[3:7] != b"tt\x08\xc0" or packet[-1:] != b"\x03"
                or int.from_bytes(packet[15:18], "big") != source):
            return None
        # The fix follows the Hytera application header and the eight-byte address field.
        if not (match := FIX.match(packet, 26)):
            return None
        try:
            fix = datetime.strptime((match[2] + match[1]).decode("ascii"), "%d%m%y%H%M%S").replace(tzinfo=UTC)
            latitude = coordinate(match[4], match[3], 90)
            longitude = coordinate(match[6], match[5], 180)
            received = received_near_fix(fix, time.fromisoformat(clock), self.log_timezone)
        except ValueError:
            return None
        position = Position(source, latitude, longitude, received, gps_time_utc=fix)
        return Communication(source, received, "GPS", "GPS · Hytera UDP", position,
                             waypoint=True, gps_time_utc=fix, target_id=target or None,
                             target_kind="radio", slot=int(slot))
