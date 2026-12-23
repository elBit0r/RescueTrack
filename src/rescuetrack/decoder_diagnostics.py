from dataclasses import replace
from datetime import UTC, datetime, time, timedelta, tzinfo
from decimal import Decimal
import re
from time import monotonic
from typing import BinaryIO, Callable

from .dmr_gps import HyteraGps, received_near_fix
from .dmr_sms import ShortDataSms
from .dmr_voice import VoiceCalls
from .models import Communication


SYNC = re.compile(r"^(\d{2}:\d{2}:\d{2}) Sync:")
LOCN = re.compile(
    r"^\s*NMEA / LOCN; Source: (\d{1,8}); (?:(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}) )?"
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
        self.hytera_gps = HyteraGps(log_timezone)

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
            if event := self.hytera_gps.feed(line, self.sync_time):
                notify(event)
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
        local_date = reference.astimezone(self.log_timezone).date()
        if self.previous_sync:
            earliest = reference - timedelta(hours=12)
        elif self.started_at:
            earliest = reference.replace(microsecond=0)
        else:
            earliest = None
        stamp = datetime.combine(local_date, clock, self.log_timezone).astimezone(UTC)
        if earliest is not None and stamp < earliest:
            stamp = datetime.combine(local_date + timedelta(days=1), clock, self.log_timezone).astimezone(UTC)
        elif earliest is None and stamp > reference + timedelta(hours=12):
            stamp = datetime.combine(local_date - timedelta(days=1), clock, self.log_timezone).astimezone(UTC)
        if self.started_at or self.log_modified_at:
            self.previous_sync = stamp
        return stamp

    def _record_locn(self, match: re.Match[str]) -> None:
        if self.sync_time is None:
            return
        source, fix_time, latitude, longitude = match.groups()
        fix = None
        received = self.sync_received
        if fix_time is not None:
            try:
                fix = datetime.strptime(fix_time, "%Y/%m/%d %H:%M:%S").replace(tzinfo=UTC)
                sync = time.fromisoformat(self.sync_time)
            except ValueError:
                return
            received = received_near_fix(fix, sync, self.log_timezone)
        if received is None:
            return
        key = received, int(source), (Decimal(latitude), Decimal(longitude))
        fixes = self.locn_reports.setdefault(key, set())
        if fix is not None:
            fixes.add(fix)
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
        fixes = self.locn_reports.get(key)
        if fixes is not None:
            fix = next(iter(fixes)) if len(fixes) == 1 else None
            # Repeated packets for the same LOCN fix share one waypoint.
            return replace(event, waypoint=True, gps_time_utc=fix,
                           position=replace(event.position, gps_time_utc=fix))
        return event
