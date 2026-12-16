from dataclasses import replace
from datetime import UTC, datetime, time, timedelta, tzinfo
from decimal import Decimal
import re
from time import monotonic
from typing import BinaryIO, Callable

from .dmr_sms import ShortDataSms
from .dmr_voice import VoiceCalls
from .models import Communication


SYNC = re.compile(r"^(\d{2}:\d{2}:\d{2}) Sync:")
LOCN = re.compile(
    r"^\s*NMEA / LOCN; Source: (\d{1,8}); (\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}) "
    r"\(([+-]?\d+\.\d+)°, ([+-]?\d+\.\d+)°\);\s*$"
)
RF_PEAK = re.compile(r"^WARNING: RF Level (\w+) peak ([+-]?\d+(?:\.\d+)?) dBFS\b")
ANSI_COLOR = re.compile(r"\x1b\[[0-9;]*m")


class DsdNeoDiagnostics:
    def __init__(self, stream: BinaryIO, report_limit: int | None = 256, *,
                 started_at: datetime | None = None, log_modified_at: datetime | None = None,
                 log_timezone: tzinfo = UTC):
        self.stream = stream
        self.ready = False
        self.rtl_open_failed = False
        self.sync_time = None
        self.sync_received = None
        self.last_sync_at = None
        self.started_at = started_at
        self.log_modified_at = log_modified_at
        self.log_timezone = log_timezone
        self.previous_sync = None
        self.locn_reports = {}
        self.report_limit = report_limit
        self.sms = ShortDataSms()
        self.voice = VoiceCalls()

    def poll(self, notify: Callable[[Communication], None]) -> None:
        while True:
            offset = self.stream.tell()
            raw = self.stream.readline()
            if not raw.endswith(b"\n"):
                self.stream.seek(offset)
                return
            line = ANSI_COLOR.sub("", raw.decode("utf-8", errors="replace")).rstrip()
            if "RTL async read..." in line:
                self.ready = True
            if ("Failed to open rtlsdr device" in line
                    or ("RTL device index" in line and "out of range" in line)):
                self.rtl_open_failed = True
            if match := SYNC.match(line):
                if line[match.end():].strip().lower() == "no sync":
                    self.sync_time = self.sync_received = None
                    continue
                self.last_sync_at = monotonic()
                self.sync_time = match[1]
                self.sync_received = self.resolve_sync_time()
                self.voice.sync(line)
                continue
            if event := self.sms.feed(line, self.sync_received):
                notify(event)
            if event := self.voice.feed(line, self.sync_received):
                notify(event)
            if line == "Sync: no sync":
                self.sync_time = None
                self.sync_received = None
            if match := LOCN.fullmatch(line):
                self._record_locn(match)
            if match := RF_PEAK.match(line):
                notify(Communication(
                    None, datetime.now(UTC), "Livello RF",
                    f"Picco del ricevitore ({match[1]})", source_log=line, signal_dbfs=float(match[2]),
                ))

    def resolve_sync_time(self):
        try:
            clock = time.fromisoformat(self.sync_time)
        except ValueError:
            return None
        reference = self.previous_sync or self.started_at or self.log_modified_at or datetime.now(UTC)
        stamp = datetime.combine(reference.date(), clock, UTC)
        if self.previous_sync:
            if stamp < reference - timedelta(hours=12):
                stamp += timedelta(days=1)
        elif self.started_at:
            if stamp < reference.replace(microsecond=0):
                stamp += timedelta(days=1)
        elif stamp > reference + timedelta(hours=12):
            stamp -= timedelta(days=1)
        if self.started_at or self.log_modified_at:
            self.previous_sync = stamp
        return stamp

    def _record_locn(self, match: re.Match[str]) -> None:
        if self.sync_time is None:
            return
        source, fix_time, latitude, longitude = match.groups()
        try:
            fix = datetime.strptime(fix_time, "%Y/%m/%d %H:%M:%S").replace(tzinfo=UTC)
            sync = datetime.strptime(self.sync_time, "%H:%M:%S").time()
        except ValueError:
            return
        local_fix = fix.astimezone(self.log_timezone)
        received = datetime.combine(local_fix.date(), sync, self.log_timezone)
        # A fix just before midnight can be transmitted just after midnight.
        if received - local_fix < -timedelta(hours=12):
            received += timedelta(days=1)
        elif received - local_fix > timedelta(hours=12):
            received -= timedelta(days=1)
        key = received.astimezone(UTC), int(source), (Decimal(latitude), Decimal(longitude))
        self.locn_reports.setdefault(key, set()).add(fix)
        if self.report_limit is not None and len(self.locn_reports) > self.report_limit:
            del self.locn_reports[next(iter(self.locn_reports))]

    @staticmethod
    def is_locn_candidate(event: Communication) -> bool:
        # The compact timestamp format is used by embedded GPS, not by LOCN.
        return (event.position is not None and event.received_at_utc is not None
                and "/" in (event.source_log or "").partition("\t")[0])

    def enrich(self, event: Communication) -> Communication:
        if not self.is_locn_candidate(event):
            return event
        key = event.received_at_utc, event.radio_id, event.coordinates
        if fixes := self.locn_reports.get(key):
            fix = next(iter(fixes)) if len(fixes) == 1 else None
            # Repeated packets for the same LOCN fix share one waypoint.
            return replace(event, waypoint=True, gps_time_utc=fix,
                           position=replace(event.position, gps_time_utc=fix))
        return event
