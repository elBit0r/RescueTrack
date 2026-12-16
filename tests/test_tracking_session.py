from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from rescuetrack.capture_archive import prune_captures
from rescuetrack.config import Config
from rescuetrack.decoder_adapter import DsdNeoAdapter
from rescuetrack.gpx_writer import archive
from rescuetrack.receiver import ReceiverEvent, import_log, listen
from rescuetrack.session import ACTIVE_NAME, CaptureJournal, TrackingSession
from rescuetrack.tracking import Operator


class TrackingSessionTests(unittest.TestCase):
    def test_saves_hytera_udp_gps_without_a_positions_log_row(self):
        fix = b"A095442161226S4512.0000W00719.8000"
        packet = bytearray(80)
        packet[3:7] = b"tt\x08\xc0"
        packet[8:10] = b"\0\x38"
        packet[15:18] = (20100).to_bytes(3, "big")
        packet[26:26 + len(fix)] = fix
        packet[67] = 3

        def packet_log(stamp, source):
            return (
                f"{stamp} Sync: +DMR [slot1] slot2 | Color Code=15 | DATA\n"
                f" Slot 1 Data Header - Indiv - Confirmed Delivery - Response Requested - "
                f"Source: {source} Target: 1\n"
                "  SAP 03 [UDP Comp] - FINAL 1 (FINAL) - BLOCKS 05 - PAD 08 - S 0 - NS 5 - FSN 8\n"
                f"{stamp} Sync: +DMR [slot1] slot2 | Color Code=15 | R34C\n"
                " Src Port Idx: 116 (Manufacturer Specific); Dst Port Idx: 116 (Manufacturer Specific); "
                "Unknown Decode Format;\n"
                " Slot 1 - Multi Block PDU Message\n"
                + "".join(f"  {packet[index:index + 12].hex().upper()}\n"
                          for index in range(0, len(packet), 12))
            )

        diagnostic = (packet_log("09:54:43", 20100) + packet_log("09:54:45", 20100)
                      + packet_log("09:54:46", 20101))

        class SimulatedDecoder(DsdNeoAdapter):
            def command(self, config, position_log):
                return [sys.executable, "-c",
                        "import sys, time; print(sys.argv[1], flush=True); time.sleep(5)",
                        "Starting RTL async read...\n" + diagnostic]

        with TemporaryDirectory() as folder:
            root = Path(folder)
            session = TrackingSession(root / ACTIVE_NAME)
            config = Config(root / "raw", root / "gpx")
            stop = Event()
            events = []

            def notify(event):
                if getattr(event, "kind", None) == "GPS":
                    events.append(event)
                    stop.set()

            with session.connect() as database:
                listen(config, SimulatedDecoder(), stop=stop, notify=notify, journal=CaptureJournal(database))
            self.assertEqual([event.radio_id for event in events], [20100, 20100])
            self.assertEqual(events[0].position.received_at_utc.isoformat(), "2026-12-16T09:54:43+00:00")
            point, = session.events()
            self.assertTrue(point.waypoint)
            self.assertEqual(point.position.gps_time_utc.isoformat(), "2026-12-16T09:54:42+00:00")

            positions, = config.raw_dir.glob("capture-*/positions.tsv")
            self.assertEqual(positions.stat().st_size, 0)
            imported = root / "imported"
            import_log(positions, DsdNeoAdapter(), imported)
            for directory in (config.gpx_dir, imported):
                gpx = ET.parse(directory / "20100" / "20100.gpx")
                waypoint, = gpx.findall("{*}wpt")
                self.assertEqual(waypoint.findtext("{*}time"), "2026-12-16T09:54:42Z")
                self.assertEqual(waypoint.attrib, {"lat": "-45.2000000", "lon": "-7.3300000"})

    def test_replays_sms_waypoint_after_midnight_without_duplicates(self):
        class IdleDecoder(DsdNeoAdapter):
            def command(self, config, position_log):
                return [sys.executable, "-c", "pass"]

        with TemporaryDirectory() as folder:
            root = Path(folder)
            config = Config(root / "raw", root / "gpx", decoder_retention_days=1)
            session = TrackingSession(root / ACTIVE_NAME)
            previous_capture = config.raw_dir / "capture-old"
            previous_capture.mkdir(parents=True)
            positions = previous_capture / "positions.tsv"
            positions.touch()
            (previous_capture / "locn-waypoints").touch()
            (previous_capture / "capture-started-at").write_text("2026-12-01T23:59:58+00:00")
            (previous_capture / "decoder.log").write_text(
                "23:59:59 Sync: +DMR MS/DM MODE/MONO\n"
                "00:00:01 Sync: +DMR MS/DM MODE/MONO | DATA\n"
                " Slot 1 Data Header - Group - Short Data: Defined - Source: 123458 Target: 654321\n"
                " SD:D [DD_HEAD] - SAP 10 - PADb 0 - FMT 15 [UTF-16LE]\n"
                " Short Data Text (declared UTF-16LE; decoded UTF-16LE): Posizione 45.12, 7.33\n",
                encoding="ascii",
            )
            diagnostic = previous_capture / "decoder.log"
            os.utime(diagnostic, (1, 1))
            recovered = []
            with session.connect() as database, patch(
                "rescuetrack.receiver.import_log", wraps=import_log
            ) as replay:
                journal = CaptureJournal(database)
                journal.register(positions)
                for _ in range(2):
                    stop = Event()

                    def notify(event):
                        if event.state == "decoder_log":
                            stop.set()

                    listen(config, IdleDecoder(), stop=stop, notify=notify, journal=journal,
                           on_recovered=recovered.append)

                self.assertEqual(sum(call.args[0] == positions for call in replay.call_args_list), 1)
            self.assertFalse(diagnostic.exists())
            self.assertTrue(positions.is_file())
            event, = session.events()
            self.assertEqual(len(recovered), 1)
            self.assertTrue(event.waypoint)
            self.assertEqual(event.position.track_time.isoformat(), "2026-12-02T00:00:01+00:00")
            root = ET.parse(config.gpx_dir / "123458" / "123458.gpx")
            waypoint, = root.findall("{*}wpt")
            self.assertEqual(waypoint.findtext("{*}time"), "2026-12-02T00:00:01Z")

    def test_retention_budget_removes_oldest_closed_files_first(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            config = Config(root / "raw", root / "gpx", capture_retention_mib=1)
            closed = config.raw_dir / "capture-closed"
            active = config.raw_dir / "capture-active"
            (closed / "calls").mkdir(parents=True)
            active.mkdir()
            old_log = closed / "decoder.log"
            newer_audio = closed / "calls" / "sample.wav"
            active_log = active / "decoder.log"
            for path, timestamp in ((old_log, 1), (newer_audio, 2), (active_log, 1)):
                path.write_bytes(b"0" * (768 * 1024))
                os.utime(path, (timestamp, timestamp))

            self.assertTrue(prune_captures([closed], config))
            self.assertFalse(old_log.exists())
            self.assertTrue(newer_audio.is_file())
            self.assertTrue(active_log.is_file())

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
            live = Operator()
            with session.connect() as database:
                journal = CaptureJournal(database)

                def notify(event):
                    if isinstance(event, ReceiverEvent):
                        return
                    reported.append(event.waypoint)
                    live.update(event)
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
            events = TrackingSession(session.path).events()
            self.assertEqual([event.waypoint for event in events], [False, True])
            restored = Operator()
            for event in events:
                restored.update(event)
            self.assertEqual(live.track, [events[1].position, events[0].position])
            self.assertEqual(restored.track, live.track)
            self.assertEqual(live.waypoints, [event.position for event in events])
            self.assertEqual(restored.waypoints, live.waypoints)
            gpx = ET.parse(config.gpx_dir / "123456" / "123456.gpx")
            track, = gpx.findall(".//{*}trkpt")
            self.assertEqual(track.attrib["lat"], "45.12")
            self.assertCountEqual([point.findtext("{*}time") for point in gpx.findall("{*}wpt")],
                                  ["2026-12-01T20:10:01Z", "2026-12-01T20:10:03Z"])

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

    def test_recovery_keeps_coincident_voice_from_another_capture(self):
        class IdleDecoder(DsdNeoAdapter):
            def command(self, config, position_log):
                return [sys.executable, "-c", "pass"]

        adapter = IdleDecoder()
        for voice_capture in ("capture-a", "capture-z"):
            with self.subTest(voice_capture=voice_capture), TemporaryDirectory() as folder:
                root = Path(folder)
                config = Config(root / "raw", root / "gpx")
                session = TrackingSession(root / ACTIVE_NAME)
                voice = config.raw_dir / voice_capture / "positions.tsv"
                locn = config.raw_dir / "capture-locn" / "positions.tsv"
                voice.parent.mkdir(parents=True)
                locn.parent.mkdir()
                voice.write_text("20261201\t201002\t123456\t45.13\t7.33\t0\t0\n", encoding="ascii")
                locn.write_text("2026/12/01\t20:10:02\t123456\t45.13\t7.33\t0\t0\n", encoding="ascii")
                locn.with_name("locn-waypoints").touch()
                locn.with_name("decoder.log").write_text(
                    "20:10:02 Sync: +DMR MS/DM MODE/MONO\n"
                    " NMEA / LOCN; Source: 123456; 2026/12/01 20:10:01 (45.13°, 7.33°);\n",
                    encoding="utf-8")
                event = adapter.decode(voice.read_text(encoding="ascii"))
                legacy_point = replace(event.position, embedded_gps=False)
                archive(config.gpx_dir, [legacy_point])
                with session.connect() as database:
                    journal = CaptureJournal(database)
                    journal.register(voice)
                    journal.register(locn)
                    journal.record(voice, replace(event, position=legacy_point), voice.stat().st_size)
                    for _ in range(2):
                        stop = Event()

                        def notify(event):
                            if isinstance(event, ReceiverEvent) and event.state == "decoder_log":
                                stop.set()

                        listen(config, adapter, stop=stop, notify=notify, journal=journal)
                        self.assertEqual(sorted((event.waypoint, event.position.embedded_gps)
                                                for event in session.events()), [(False, True), (True, False)])
                        gpx = ET.parse(config.gpx_dir / "123456" / "123456.gpx")
                        self.assertEqual(len(gpx.findall(".//{*}trkpt")), 1)
                        self.assertEqual(len(gpx.findall("{*}wpt")), 2)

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
from rescuetrack.capture_archive import prune_captures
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
            self.assertEqual(len(gpx.findall(".//{*}wpt")), 2)
            with session.connect() as database:
                self.assertEqual(CaptureJournal(database).offsets()[position_log], position_log.stat().st_size)

            self.assertEqual(restart(), [])
            self.assertEqual(len(session.events()), 2)

            session.replace([])
            self.assertEqual(restart(), [])
            self.assertEqual(session.events(), [])
