"""Persistent tracking points for the console's active and saved sessions."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import NamedTemporaryFile
from uuid import uuid4
from wave import Error as WaveError, open as open_wave

from .models import Communication, Position
from .tracking import point_key


SESSION_VERSION = 8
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


CREATE_SMS = """
CREATE TABLE sms (radio INTEGER, received TEXT, data TEXT NOT NULL, latitude TEXT, longitude TEXT)
"""
INSERT_COMMUNICATION = """
INSERT INTO communications (radio, received, data, latitude, longitude, kind, target, target_kind, slot, capture)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def communication_values(event):
    latitude, longitude = event.coordinates or (None, None)
    return (event.radio_id, utc_text(event.received_at_utc) if event.received_at_utc else None,
            event.data, decimal_text(latitude), decimal_text(longitude),
            event.kind, event.target_id, event.target_kind, event.slot, event.capture)


def load_communications(database, *, limit=None, sms_only=False, legacy=False):
    if legacy:
        query = "SELECT radio, received, data, latitude, longitude, 'SMS', NULL, NULL, NULL, NULL FROM sms ORDER BY rowid"
        params = ()
    else:
        columns = "radio, received, data, latitude, longitude, kind, target, target_kind, slot, rowid"
        where = " WHERE kind = 'SMS'" if sms_only else ""
        query = f"SELECT {columns} FROM communications{where} ORDER BY rowid"
        params = ()
        if limit is not None:
            query = (f"SELECT {columns} FROM (SELECT rowid AS rowid, * FROM communications{where} "
                     "ORDER BY rowid DESC LIMIT ?) ORDER BY rowid")
            params = (limit,)
    messages = []
    for radio, received, data, lat, lon, kind, target, target_kind, slot, communication_id in database.execute(query, params):
        if (not isinstance(data, str) or (radio is not None and (type(radio) is not int or not 0 <= radio <= 0xFFFFFF))
                or (received is not None and not isinstance(received, str)) or (lat is None) != (lon is None)):
            raise ValueError("La sessione contiene una comunicazione non valida.")
        if (kind not in ("SMS", "Voce") or
                (target is not None and (type(target) is not int or not 1 <= target <= 0xFFFFFF)) or
                target_kind not in (None, "group", "radio") or slot not in (None, 1, 2)):
            raise ValueError("La sessione contiene metadati DMR non validi.")
        stamp = datetime.fromisoformat(received) if received is not None else None
        coordinates = None
        if lat is not None:
            latitude, longitude = Decimal(lat), Decimal(lon)
            if not (latitude.is_finite() and -90 <= latitude <= 90
                    and longitude.is_finite() and -180 <= longitude <= 180):
                raise ValueError("La sessione contiene coordinate SMS non valide.")
            coordinates = latitude, longitude
        if stamp is not None and stamp.utcoffset() is None:
            raise ValueError("La sessione contiene un SMS senza fuso orario.")
        messages.append(Communication(radio, stamp, kind, data, anonymous_coordinates=coordinates,
                                      target_id=target, target_kind=target_kind, slot=slot,
                                      communication_id=communication_id))
    return messages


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
    if version not in (1, 2, 3, 4, 5, 6, 7, SESSION_VERSION):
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
            elif version not in (2, 3, 4, 5, 6, 7, SESSION_VERSION):
                raise ValueError("Versione della sessione attiva non supportata.")
            if version < 3:
                database.execute(CREATE_CAPTURES)
            if 0 < version < 4:
                database.execute("ALTER TABLE points ADD COLUMN embedded_gps INTEGER NOT NULL DEFAULT 0")
            if version < 5:
                database.execute(CREATE_SMS)
                if version:
                    database.execute(
                        "INSERT INTO sms SELECT radio, received, sms_text, latitude, longitude "
                        "FROM points WHERE sms_text IS NOT NULL AND sms_text != '' ORDER BY rowid"
                    )
                database.execute("CREATE TABLE session_state (unsaved INTEGER NOT NULL)")
                database.execute(
                    "INSERT INTO session_state SELECT EXISTS(SELECT 1 FROM points UNION ALL SELECT 1 FROM sms)"
                )
                for table, action in (("points", "INSERT"), ("points", "UPDATE"),
                                      ("points", "DELETE"), ("sms", "INSERT")):
                    database.execute(
                        f"CREATE TRIGGER {table}_{action.lower()}_unsaved AFTER {action} ON {table} "
                        "BEGIN UPDATE session_state SET unsaved = 1 WHERE unsaved = 0; END"
                    )
            if version < 6:
                database.execute("ALTER TABLE sms RENAME TO communications")
                database.execute("ALTER TABLE communications ADD COLUMN kind TEXT NOT NULL DEFAULT 'SMS'")
                database.execute("ALTER TABLE communications ADD COLUMN target INTEGER")
                database.execute("ALTER TABLE communications ADD COLUMN target_kind TEXT")
                database.execute("ALTER TABLE communications ADD COLUMN slot INTEGER")
            if version < 7:
                database.execute("ALTER TABLE communications ADD COLUMN capture TEXT")
                database.execute(
                    "CREATE INDEX voice_capture ON communications(capture, slot, radio, target) WHERE kind = 'Voce'"
                )
                database.execute("""
                    CREATE TABLE recordings (
                        id TEXT PRIMARY KEY NOT NULL,
                        path TEXT UNIQUE NOT NULL,
                        started TEXT NOT NULL,
                        communication INTEGER UNIQUE
                    )
                """)
            if version < 8:
                database.execute("ALTER TABLE recordings ADD COLUMN duration_ms INTEGER")
            if version == 7:
                for identifier, path in database.execute("SELECT id, path FROM recordings").fetchall():
                    if not Path(path).is_file():
                        continue
                    try:
                        with open_wave(path, "rb") as wav:
                            duration = round(wav.getnframes() * 1000 / wav.getframerate())
                    except (OSError, EOFError, WaveError):
                        continue
                    database.execute("UPDATE recordings SET duration_ms = ? WHERE id = ?", (duration, identifier))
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

    def sms(self, limit=None):
        with self.connect() as database:
            return load_communications(database, limit=limit, sms_only=True)

    def communications(self, limit=None):
        with self.connect() as database:
            return load_communications(database, limit=limit)

    def radio_activity(self):
        with self.connect() as database:
            return dict(database.execute("""
                SELECT radio, MAX(received)
                FROM (
                    SELECT radio, received FROM points
                    UNION ALL
                    SELECT radio, received FROM communications
                )
                WHERE radio > 0
                GROUP BY radio
            """))

    def append_communication(self, event):
        with self.connect() as database:
            row = database.execute(INSERT_COMMUNICATION, communication_values(event))
            if event.position is not None:
                database.execute(INSERT_POINT, point_values(event))
            return row.lastrowid

    def append_recording(self, recording):
        with self.connect() as database:
            database.execute("BEGIN IMMEDIATE")
            communication = None
            if recording.source and recording.target and recording.slot:
                # The diagnostic header can precede the first audio frame by part of a second.
                start = int(recording.started.timestamp())
                end = start + (recording.duration_ms + 999) // 1000
                rows = database.execute("""
                    SELECT rowid FROM communications
                    WHERE kind = 'Voce' AND capture = ? AND slot = ? AND radio = ? AND target = ?
                      AND (? IS NULL OR target_kind = ?)
                      AND unixepoch(received) BETWEEN ? AND ?
                    LIMIT 2
                """, (str(recording.path.parent.parent), recording.slot, recording.source,
                      recording.target, recording.target_kind, recording.target_kind,
                      start - 1, end)).fetchall()
                if len(rows) == 1 and not database.execute(
                    "SELECT 1 FROM recordings WHERE communication = ?", rows[0]
                ).fetchone():
                    communication = rows[0][0]
            inserted = database.execute("""
                INSERT INTO recordings (id, path, started, communication, duration_ms)
                VALUES (?, ?, ?, ?, ?) ON CONFLICT(path) DO NOTHING
            """, (uuid4().hex, str(recording.path), utc_text(recording.started),
                  communication, recording.duration_ms)).rowcount
            if inserted:
                database.execute("UPDATE session_state SET unsaved = 1")
            return bool(inserted)

    def recording_links(self):
        with self.connect() as database:
            rows = database.execute("""
                SELECT communication, id, duration_ms, path FROM recordings
                WHERE communication >= (SELECT coalesce(max(rowid), 0) - 499 FROM communications)
            """)
            return {communication: (identifier, duration) for communication, identifier, duration, path in rows
                    if Path(path).is_file()}

    def recording_path(self, identifier):
        with self.connect() as database:
            row = database.execute("SELECT path FROM recordings WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise FileNotFoundError
        return Path(row[0])

    def export_contents(self):
        with self.connect() as database:
            database.execute("BEGIN")
            recordings = database.execute(
                "SELECT path, started, communication FROM recordings ORDER BY started, path"
            ).fetchall()
            return load_points(database), load_communications(database), recordings

    def capture_paths(self):
        with self.connect() as database:
            return tuple(CaptureJournal(database).offsets())

    def has_unsaved_changes(self):
        with self.connect() as database:
            return bool(database.execute("SELECT unsaved FROM session_state").fetchone()[0])

    def save_current(self, destination: Path):
        with self.connect() as database:
            # Hold the writer reservation across the backup and the saved marker.
            database.execute("BEGIN IMMEDIATE")
            self.save(destination)
            database.execute("UPDATE session_state SET unsaved = 0")

    def replace(self, events, messages=()):
        with self.connect() as database:
            database.execute("DELETE FROM captures")
            database.execute("DELETE FROM points")
            database.execute("DELETE FROM recordings")
            database.execute("DELETE FROM communications")
            database.executemany(INSERT_COMMUNICATION, map(communication_values, messages))
            database.executemany(INSERT_POINT, map(point_values, events))
            database.execute("UPDATE session_state SET unsaved = 0")

    def read(self, source: Path):
        events, _ = self.read_contents(source)
        return events

    def read_contents(self, source: Path):
        if source.resolve() == self.path.resolve() or source.name == ACTIVE_NAME:
            raise ValueError("Selezionare un file di sessione salvato.")
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as database:
            database.execute("PRAGMA trusted_schema = OFF")
            events = load_points(database)
            version = database.execute("PRAGMA user_version").fetchone()[0]
            messages = (load_communications(database, legacy=version == 5) if version >= 5
                        else [event for event in events if event.kind == "SMS"])
            return events, messages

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
            if not database.execute("SELECT 1 FROM points UNION ALL SELECT 1 FROM communications UNION ALL SELECT 1 FROM recordings LIMIT 1").fetchone():
                return
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        self.save(self.path.parent / f"sessione-{stamp}.rtsession")
