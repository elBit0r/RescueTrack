"""Persistent tracking points for the console's active and saved sessions."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import NamedTemporaryFile

from .models import Communication, Position
from .tracking import point_key


SESSION_VERSION = 4
ACTIVE_NAME = "session-active.sqlite3"
CREATE_POINTS = """
CREATE TABLE points (
    radio INTEGER NOT NULL,
    waypoint INTEGER NOT NULL,
    track_time TEXT NOT NULL,
    latitude TEXT NOT NULL,
    longitude TEXT NOT NULL,
    received TEXT NOT NULL,
    gps_time TEXT,
    speed TEXT,
    heading TEXT,
    altitude TEXT,
    sms_text TEXT,
    embedded_gps INTEGER NOT NULL DEFAULT 0,
    UNIQUE (radio, waypoint, track_time, latitude, longitude)
)
"""
SELECT_POINTS = """
SELECT radio, waypoint, track_time, latitude, longitude, received, gps_time,
       speed, heading, altitude, {sms_text}, {embedded_gps} FROM points ORDER BY rowid
"""
INSERT_POINT = """
INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (radio, waypoint, track_time, latitude, longitude) DO UPDATE SET embedded_gps = 1
WHERE excluded.embedded_gps = 1 AND points.embedded_gps = 0
"""
CREATE_CAPTURES = """
CREATE TABLE captures (
    position_log TEXT PRIMARY KEY NOT NULL,
    committed_offset INTEGER NOT NULL DEFAULT 0
)
"""


def prepare_session_directory(directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)


def protect_session_files(path: Path) -> None:
    # Create the database privately before SQLite opens it. Keep existing
    # journals intact so SQLite can recover an interrupted transaction.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    for suffix in ("", "-journal", "-wal", "-shm"):
        file = path.with_name(path.name + suffix)
        try:
            fd = os.open(file, flags if suffix else flags | os.O_CREAT, 0o600)
        except FileNotFoundError:
            if suffix:
                continue
            raise
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f"Il file della sessione deve essere un file regolare senza collegamenti: {file}")
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)


def utc_text(value):
    return value.astimezone(timezone.utc).isoformat()


def decimal_text(value):
    if value is None:
        return None
    if not value:
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def load_points(database):
    version = database.execute("PRAGMA user_version").fetchone()[0]
    if version not in (1, 2, 3, SESSION_VERSION):
        raise ValueError("Formato della sessione non riconosciuto.")
    events = []
    query = SELECT_POINTS.format(sms_text="NULL" if version == 1 else "sms_text",
                                 embedded_gps="embedded_gps" if version >= 4 else "0")
    for radio, waypoint, _, lat, lon, received, gps, speed, heading, altitude, sms, embedded in database.execute(query):
        latitude, longitude = Decimal(lat), Decimal(lon)
        received_at = datetime.fromisoformat(received)
        gps_time = datetime.fromisoformat(gps) if gps else None
        if not (type(radio) is int and 1 <= radio <= 0xFFFFFF and waypoint in (0, 1)
                and latitude.is_finite() and -90 <= latitude <= 90
                and longitude.is_finite() and -180 <= longitude <= 180
                and received_at.utcoffset() is not None
                and (gps_time is None or gps_time.utcoffset() is not None) and embedded in (0, 1)):
            raise ValueError("La sessione contiene un punto GPS non valido.")
        point = Position(radio, latitude, longitude, received_at, gps_time, sms, embedded_gps=bool(embedded))
        events.append(Communication(
            radio, received_at, "SMS" if sms else "GPS", sms or "Sessione di tracciamento", position=point,
            waypoint=bool(waypoint), speed_kmh=Decimal(speed) if speed is not None else None,
            heading=Decimal(heading) if heading is not None else None,
            altitude=Decimal(altitude) if altitude is not None else None,
        ))
    return events


def point_values(event):
    point = event.position
    time, latitude, longitude = point_key(point)
    return (
        point.radio_id, int(event.waypoint), utc_text(time), decimal_text(latitude),
        decimal_text(longitude), utc_text(point.received_at_utc),
        utc_text(point.gps_time_utc) if point.gps_time_utc is not None else None,
        decimal_text(event.speed_kmh), decimal_text(event.heading), decimal_text(event.altitude), point.sms_text,
        int(point.embedded_gps),
    )


class CaptureJournal:
    """Track which position logs belong to the active session and how far they were saved."""

    def __init__(self, database):
        self.database = database

    def register(self, path: Path) -> None:
        with self.database:
            self.database.execute("INSERT INTO captures (position_log) VALUES (?)", (str(path),))

    def offsets(self) -> dict[Path, int]:
        return {
            Path(path): offset for path, offset in
            self.database.execute("SELECT position_log, committed_offset FROM captures")
        }

    def record(self, path: Path, event: Communication, offset: int, *,
               checkpoint: int | None = None) -> bool:
        with self.database:
            capture = self.database.execute(
                "UPDATE captures SET committed_offset = MAX(committed_offset, ?) "
                "WHERE position_log = ? AND committed_offset < ?",
                (offset if checkpoint is None else checkpoint, str(path), offset),
            )
            if not capture.rowcount:
                return False
            inserted = self.database.execute(INSERT_POINT, point_values(event))
            return bool(inserted.rowcount)

    def advance(self, path: Path, offset: int) -> None:
        with self.database:
            self.database.execute(
                "UPDATE captures SET committed_offset = ? WHERE position_log = ? AND committed_offset < ?",
                (offset, str(path), offset),
            )

    def record_point(self, event: Communication) -> bool:
        with self.database:
            return bool(self.database.execute(INSERT_POINT, point_values(event)).rowcount)

    def reconcile_locn(self, event: Communication) -> bool:
        values = point_values(event)
        radio, _, _, latitude, longitude, received, *_ = values
        with self.database:
            removed = self.database.execute(
                "DELETE FROM points WHERE radio = ? AND waypoint = 0 AND track_time = ? "
                "AND latitude = ? AND longitude = ? AND received = ? AND gps_time IS NULL AND embedded_gps = 0",
                (radio, received, latitude, longitude, received),
            )
            if removed.rowcount:
                self.database.execute(INSERT_POINT, values)
            return bool(removed.rowcount)


class TrackingSession:
    def __init__(self, path: Path):
        self.path = path
        prepare_session_directory(path.parent)
        if os.name == "posix":
            protect_session_files(path)
        with self.connect() as database:
            database.execute("BEGIN IMMEDIATE")
            version = database.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                database.execute(CREATE_POINTS)
            elif version == 1:
                database.execute("ALTER TABLE points ADD COLUMN sms_text TEXT")
            elif version not in (2, 3, SESSION_VERSION):
                raise ValueError("Versione della sessione attiva non supportata.")
            if version < 3:
                database.execute(CREATE_CAPTURES)
            if 0 < version < 4:
                database.execute("ALTER TABLE points ADD COLUMN embedded_gps INTEGER NOT NULL DEFAULT 0")
            if version != SESSION_VERSION:
                database.execute(f"PRAGMA user_version = {SESSION_VERSION}")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("PRAGMA synchronous = FULL")
            yield database

    def append(self, database, event):
        CaptureJournal(database).record_point(event)

    def events(self):
        with self.connect() as database:
            return load_points(database)

    def replace(self, events):
        with self.connect() as database:
            database.execute("DELETE FROM captures")
            database.execute("DELETE FROM points")
            database.executemany(INSERT_POINT, map(point_values, events))

    def read(self, source: Path):
        if source.resolve() == self.path.resolve() or source.name == ACTIVE_NAME:
            raise ValueError("Selezionare un file di sessione salvato.")
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as database:
            database.execute("PRAGMA trusted_schema = OFF")
            return load_points(database)

    def save(self, destination: Path):
        if destination.resolve() == self.path.resolve() or destination.name == ACTIVE_NAME:
            raise ValueError("Scegliere un nome diverso dall’archivio della sessione attiva.")
        with NamedTemporaryFile(dir=destination.parent, prefix=".session-", delete=False) as temporary:
            path = Path(temporary.name)
        try:
            with self.connect() as source, closing(sqlite3.connect(path)) as target:
                source.backup(target)
            with path.open("rb+") as stream:
                os.fsync(stream.fileno())
            path.replace(destination)
        finally:
            path.unlink(missing_ok=True)

    def preserve(self):
        """Keep the current session before starting or opening another one."""
        with self.connect() as database:
            if not database.execute("SELECT 1 FROM points LIMIT 1").fetchone():
                return
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        self.save(self.path.parent / f"sessione-{stamp}.rtsession")
