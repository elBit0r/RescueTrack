from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from xml.etree import ElementTree as ET

from rescuetrack.config import Config
from rescuetrack.decoder_adapter import DsdNeoAdapter
from rescuetrack.receiver import ReceiverEvent, listen
from rescuetrack.session import ACTIVE_NAME, CaptureJournal, TrackingSession


class TrackingSessionTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "Verifica dei permessi POSIX")
    def test_session_files_are_private_on_creation_and_reopen(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder) / "sessions"
            path = directory / ACTIVE_NAME
            session = TrackingSession(path)
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            event = DsdNeoAdapter().decode("2026/12/01\t20:10:00\t00123456\t45.12\t7.33\t0\t0")
            with session.connect() as database:
                session.append(database, event)
            directory.chmod(0o775)
            path.chmod(0o644)

            session = TrackingSession(path)

            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            restored, = session.events()
            self.assertEqual(restored.position, event.position)

    def test_listen_waits_for_locn_and_keeps_later_voice_gps_live(self):
        locn_row = "2026/12/01\t20:10:02\t00123456\t45.13\t7.33\t0\t0\n"
        voice_row = "20261201\t201003\t00123456\t45.12\t7.33\t0\t0\n"
        diagnostic = ("20:10:02 Sync: +DMR MS/DM MODE/MONO\n"
                      " NMEA / LOCN; Source: 123456; 2026/12/01 20:10:01 (45.13°, 7.33°);\n")

        class SimulatedDecoder(DsdNeoAdapter):
            def command(self, config, position_log):
                return [sys.executable, "-c",
                        "from pathlib import Path; import sys, time; "
                        "print('RTL async read...', flush=True); "
                        "Path(sys.argv[1]).write_text(sys.argv[2], encoding='ascii'); time.sleep(5)",
                        str(position_log), locn_row + voice_row]

        with TemporaryDirectory() as folder:
            root = Path(folder)
            session = TrackingSession(root / ACTIVE_NAME)
            config = Config(root / "raw", root / "gpx")
            stop = Event()
            reported = []
            with session.connect() as database:
                journal = CaptureJournal(database)

                def notify(event):
                    if isinstance(event, ReceiverEvent):
                        return
                    reported.append(event.waypoint)
                    if event.waypoint:
                        stop.set()
                        return
                    self.assertEqual(event.source_log, voice_row)
                    position_log, = journal.offsets()
                    self.assertEqual(journal.offsets()[position_log], 0)
                    self.assertEqual(len(session.events()), 1)
                    with position_log.with_name("decoder.log").open("a", encoding="utf-8") as log:
                        log.write(diagnostic)

                listen(config, SimulatedDecoder(), stop=stop, notify=notify, journal=journal)
                position_log, = journal.offsets()
                self.assertEqual(journal.offsets()[position_log], position_log.stat().st_size)
            self.assertEqual(reported, [False, True])
            self.assertEqual([event.waypoint for event in session.events()], [False, True])
            gpx = ET.parse(config.gpx_dir / "123456" / "123456.gpx")
            track, = gpx.findall(".//{*}trkpt")
            self.assertEqual(track.attrib["lat"], "45.12")
            waypoint, = gpx.findall("{*}wpt")
            self.assertEqual(waypoint.findtext("{*}time"), "2026-12-01T20:10:01Z")

    def test_recovery_reclassifies_a_committed_locn_in_the_active_session(self):
        class IdleDecoder(DsdNeoAdapter):
            def command(self, config, position_log):
                return [sys.executable, "-c", "pass"]

        with TemporaryDirectory() as folder:
            root = Path(folder)
            config = Config(root / "raw", root / "gpx")
            session = TrackingSession(root / ACTIVE_NAME)
            capture = config.raw_dir / "capture-old"
            capture.mkdir(parents=True)
            row = "2026/12/01\t20:10:02\t00123456\t45.13\t7.33\t0\t0\n"
            positions = capture / "positions.tsv"
            positions.write_text(row, encoding="ascii")
            (capture / "locn-waypoints").touch()
            (capture / "decoder.log").write_text(
                "20:10:02 Sync: +DMR MS/DM MODE/MONO\n"
                " NMEA / LOCN; Source: 123456; 2026/12/01 20:10:01 (45.13°, 7.33°);\n",
                encoding="utf-8")
            states = []
            stop = Event()

            def notify(event):
                states.append(event.state)
                if event.state == "decoder_log":
                    stop.set()

            with session.connect() as database:
                journal = CaptureJournal(database)
                journal.register(positions)
                journal.record(positions, DsdNeoAdapter().decode(row), positions.stat().st_size)
                listen(config, IdleDecoder(), stop=stop, notify=notify, journal=journal)

            point, = session.events()
            self.assertTrue(point.waypoint)
            self.assertIn("tracking_reconciled", states)

    def test_multiple_radios_waypoints_and_saved_copy(self):
        adapter = DsdNeoAdapter()
        row = "2026/12/01\t20:10:00\t00123456\t45.12\t7.33\t12\t50"
        first = adapter.decode(row)
        second = adapter.decode(row.replace("00123456", "00123457"))
        waypoint = replace(first, waypoint=True)

        with TemporaryDirectory() as folder:
            directory = Path(folder)
            session = TrackingSession(directory / ACTIVE_NAME)
            with session.connect() as database:
                for event in (first, second, first, waypoint):
                    session.append(database, event)
            saved = directory / "prova.rtsession"
            session.save(saved)
            session.preserve()
            session.replace([])
            self.assertEqual(session.events(), [])
            restored = session.read(saved)
            self.assertEqual([event.position for event in restored],
                             [first.position, second.position, waypoint.position])
            self.assertEqual([event.waypoint for event in restored], [False, False, True])
            self.assertEqual(restored[0].speed_kmh, first.speed_kmh)
            preserved, = directory.glob("sessione-*.rtsession")
            self.assertEqual(session.read(preserved), restored)
            session.replace(restored)
            self.assertEqual(session.events(), restored)

    def test_recovers_committed_points_after_process_crash(self):
        script = """
import os
from pathlib import Path
import sys
from rescuetrack.decoder_adapter import DsdNeoAdapter
from rescuetrack.session import TrackingSession

session = TrackingSession(Path(sys.argv[1]))
adapter = DsdNeoAdapter()
point = adapter.decode("2026/12/01\\t20:10:00\\t00123456\\t45.12\\t7.33\\t0\\t0")
with session.connect() as database:
    session.append(database, point)
    database.execute("DELETE FROM points")
    os._exit(17)
"""
        with TemporaryDirectory() as folder:
            path = Path(folder) / ACTIVE_NAME
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
            result = subprocess.run([sys.executable, "-c", script, str(path)], env=env)
            self.assertEqual(result.returncode, 17)
            if os.name == "posix":
                journal = path.with_name(path.name + "-journal")
                journal.chmod(0o644)
                path.chmod(0o644)
            point, = TrackingSession(path).events()
            self.assertEqual(point.radio_id, 123456)

    def test_start_recovers_uncommitted_decoder_positions_for_the_active_session(self):
        script = """
import os
from pathlib import Path
import sys
from rescuetrack.config import Config
from rescuetrack.decoder_adapter import DsdNeoAdapter
from rescuetrack.receiver import listen
from rescuetrack.session import CaptureJournal, TrackingSession

class SimulatedDecoder(DsdNeoAdapter):
    def command(self, config, position_log):
        rows = ("20261201\\t201000\\t00123456\\t45.12\\t7.33\\t12\\t50\\n"
                "2026/12/01\\t20:10:02\\t00123456\\t45.13\\t7.33\\t0\\t0\\n")
        diagnostic = ("20:10:02 Sync: +DMR MS/DM MODE/MONO\\n"
                      " NMEA / LOCN; Source: 123456; 2026/12/01 20:10:01 (45.13°, 7.33°);\\n")
        return [sys.executable, "-c",
                "from pathlib import Path; import sys; "
                "sys.stdout.buffer.write(sys.argv[3].encode('utf-8')); sys.stdout.buffer.flush(); "
                "Path(sys.argv[1]).write_bytes(sys.argv[2].encode('ascii'))",
                str(position_log), rows, diagnostic]

root = Path(sys.argv[1])
session = TrackingSession(root / "session-active.sqlite3")
with session.connect() as database:
    database.create_function("interrupt_capture", 0, lambda: os._exit(17))
    database.execute(
        "CREATE TEMP TRIGGER interrupt_second_point BEFORE INSERT ON points "
        "WHEN NEW.latitude = '45.13' BEGIN SELECT interrupt_capture(); END"
    )
    listen(Config(root / "raw", root / "gpx"), SimulatedDecoder(),
           journal=CaptureJournal(database))
"""

        class IdleDecoder(DsdNeoAdapter):
            def command(self, config, position_log):
                return [sys.executable, "-c", "pass"]

        with TemporaryDirectory() as folder:
            root = Path(folder)
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
            result = subprocess.run([sys.executable, "-c", script, str(root)], env=env, timeout=10)
            self.assertEqual(result.returncode, 17)
            session = TrackingSession(root / ACTIVE_NAME)
            self.assertEqual(len(session.events()), 1)
            config = Config(root / "raw", root / "gpx")
            position_log, = config.raw_dir.glob("capture-*/positions.tsv")
            first_row = position_log.read_bytes().splitlines(keepends=True)[0]
            with session.connect() as database:
                self.assertEqual(CaptureJournal(database).offsets(), {position_log: len(first_row)})

            def restart():
                stop = Event()
                recovered = []

                def stop_after_recovery(event):
                    if isinstance(event, ReceiverEvent) and event.state == "decoder_log":
                        stop.set()

                with session.connect() as database:
                    listen(config, IdleDecoder(), stop=stop, notify=stop_after_recovery,
                           journal=CaptureJournal(database), on_recovered=recovered.append)
                return recovered

            point, = restart()
            self.assertTrue(point.waypoint)
            self.assertEqual(point.gps_time_utc.isoformat(), "2026-12-01T20:10:01+00:00")
            self.assertEqual([event.waypoint for event in session.events()], [False, True])
            gpx = ET.parse(config.gpx_dir / "123456" / "123456.gpx")
            self.assertEqual(len(gpx.findall(".//{*}trkpt")), 1)
            self.assertEqual(len(gpx.findall(".//{*}wpt")), 1)
            with session.connect() as database:
                self.assertEqual(CaptureJournal(database).offsets()[position_log], position_log.stat().st_size)

            self.assertEqual(restart(), [])
            self.assertEqual(len(session.events()), 2)

            session.replace([])
            self.assertEqual(restart(), [])
            self.assertEqual(session.events(), [])
