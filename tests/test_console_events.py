from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from rescuetrack import gpx_writer
from rescuetrack.decoder_adapter import DsdNeoAdapter
from rescuetrack.decoder_diagnostics import DsdNeoDiagnostics
from rescuetrack.gpx_writer import archive, archive_waypoints, export_operator, tag
from rescuetrack.models import Communication
from rescuetrack.receiver import ReceiverEvent, _drain, import_log
from rescuetrack.session import TrackingSession
from rescuetrack.tracking import Operator
from rescuetrack.xml_text import xml_text


ROW = "2026/11/30\t20:10:00\t00123456\t45.12\t7.33\t0\t50\n"


class ConsoleEventTests(unittest.TestCase):
    def test_xml_text_keeps_unicode_and_xml_whitespace(self):
        self.assertEqual(xml_text("È\t\n\r📍\u0000\ufffe"), "È\t\n\r📍\ufffd\ufffd")

    def test_gpx_error_does_not_stop_later_radio_waypoint(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            source = directory / "positions.tsv"
            source.write_text(ROW + ROW.replace("00123456", "00123457"), encoding="ascii")
            output = directory / "gpx"
            import_log(source, DsdNeoAdapter(), output)
            first = output / "123456" / "123456.gpx"
            original = first.read_bytes()
            load_archive = gpx_writer._load_archive

            def load_radio(path, radio_id):
                if radio_id == 123456:
                    raise ET.ParseError(str(first))
                return load_archive(path, radio_id)

            events = []
            with source.open("rb") as stream, patch.object(gpx_writer, "_load_archive", load_radio):
                _drain(stream, DsdNeoAdapter(), output, final=True, notify=events.append,
                       classify=lambda event: replace(event, waypoint=event.radio_id == 123457))

            self.assertEqual(first.read_bytes(), original)
            root = ET.parse(output / "123457" / "123457.gpx")
            self.assertEqual(len(root.findall(tag("wpt"))), 1)
            self.assertEqual(events[-1], ReceiverEvent("gpx_partial", f"Radio 123456: {first}"))

    def test_short_data_sms_fallback_and_coordinate_waypoint(self):
        def capture(payload, padding=0):
            return (
                "20:10:01 Sync: +DMR MS/DM MODE/MONO | DATA\n"
                " Slot 1 Data Header - Group - Short Data: Defined - Source: 123458 Target: 654321\n"
                f"  SD:D [DD_HEAD] - SAP 10 [Short DT] - BLOCKS 02 - DD 15 - PADb {padding} "
                "- FMT 15 [UTF-16LE]\n"
                "20:10:02 Sync: +DMR MS/DM MODE/MONO | R12U\n"
                " Short Data Text (declared UTF-16LE; decoded UTF-16LE): \n"
                " Slot 1 - Multi Block PDU Message\n"
                + "".join(f"  {payload[start:start + 24]}\n" for start in range(0, len(payload), 24))
                + " DMR PDU Payload [00][00]\n"
            ).encode()

        observed = "000049004E002000550053004300490054004100F789CED0"
        message = "Posizione 45.12, 7.33"
        packet = b"\0\0" + message.encode("utf-16le") + b"\0" * 4 + b"\x01\x02\x03\x04"
        events = []
        DsdNeoDiagnostics(BytesIO(capture(observed) + capture(packet.hex(), 32))).poll(events.append)
        plain, located = events
        self.assertEqual((plain.kind, plain.data, plain.radio_id), ("SMS", "IN USCITA", 123458))
        self.assertEqual((plain.target_id, plain.target_kind, plain.slot), (654321, "group", 1))
        self.assertIsNone(plain.position)
        self.assertTrue(located.waypoint)
        self.assertEqual(tuple(map(str, located.coordinates)), ("45.12", "7.33"))
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            session = TrackingSession(directory / "active.sqlite3")
            with session.connect() as database:
                session.append(database, located)
            saved, = session.events()
            self.assertEqual((saved.kind, saved.data, saved.position.sms_text), ("SMS", message, message))
            archive_waypoints(directory, [saved.position])
            root = ET.parse(directory / "123458" / "123458.gpx")
            waypoint = root.find(tag("wpt"))
            self.assertEqual(waypoint.findtext(tag("desc")), message)
            self.assertEqual(waypoint.findtext(tag("sym")), "Letter")

    def test_voice_link_control_separates_transmissions_and_slots(self):
        source = BytesIO((
            "23:59:59 Sync: +DMR MS/DM MODE/MONO | Color Code=01 | VLC\n"
            " SLOT 1 TGT=91 SRC=1234 FLCO=0x00 FID=0x00 SVC=0x00 Group Call\n"
            " SLOT 1 TGT=91 SRC=1234 Group Call\n"
            "00:00:00 Sync: +DMR [SLOT1] slot2 | Color Code=01 | VC1*\n"
            " SLOT 1 TGT=91 SRC=1234 Group Call\n"
            "00:00:00 Sync: +DMR slot1 [SLOT2] | Color Code=01 | VLC\n"
            " SLOT 2 TGT=2135 SRC=1234 FLCO=0x03 FID=0x00 SVC=0x00 Private Call\n"
            "00:00:00 Sync: +DMR [SLOT1] slot2 | Color Code=01 | TLC\n"
            " SLOT 1 TGT=91 SRC=1234 Group Call\n"
            "00:00:00 Sync: +DMR [SLOT1] slot2 | Color Code=01 | VLC\n"
            " SLOT 1 TGT=91 SRC=1234 Group Call\n"
            "00:00:00 Sync: +DMR slot1 [SLOT2] | Color Code=01 | TLC\n"
            " SLOT 2 TGT=777 SRC=999 Private Call\n"
        ).encode())
        events = []
        DsdNeoDiagnostics(source, started_at=datetime(2026, 11, 30, 23, 58, tzinfo=UTC)).poll(events.append)
        self.assertEqual([(e.radio_id, e.target_id, e.target_kind, e.slot) for e in events],
                         [(1234, 91, "group", 1), (1234, 2135, "radio", 2), (1234, 91, "group", 1)])
        self.assertEqual(events[1].received_at_utc, datetime(2026, 12, 1, tzinfo=UTC))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "active.sqlite3"
            session = TrackingSession(path)
            for event in events:
                session.append_communication(event)
            self.assertEqual(TrackingSession(path).communications(),
                             [replace(event, source_log=None) for event in events])

    def test_diagnostics_enrich_matching_locn_and_keep_rf_peak_separate(self):
        source = BytesIO((
            "Starting RTL async read...\n"
            "20:10:00 Sync: +DMR MS/DM MODE/MONO\n"
            "\x1b[33m NMEA / LOCN; Source: 123456; 2026/11/30 20:09:57 (45.12°, 7.33°);\n"
            "WARNING: RF Level HOT peak -0.5 dBFS: lower RF gain\n"
        ).encode())
        diagnostics = DsdNeoDiagnostics(source)
        events = []
        diagnostics.poll(events.append)
        self.assertTrue(diagnostics.ready)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].signal_dbfs, -0.5)
        self.assertIsNone(events[0].radio_id)

        adapter = DsdNeoAdapter()
        other_radio = adapter.decode(ROW.replace("00123456", "00123457"))
        self.assertIsNone(diagnostics.enrich(other_radio).gps_time_utc)
        report = diagnostics.enrich(adapter.decode(ROW))
        self.assertEqual(report.gps_time_utc.isoformat(), "2026-11-30T20:09:57+00:00")
        self.assertEqual(report.heading, 50)
        self.assertTrue(report.waypoint)
        self.assertEqual(report.position.gps_time_utc, report.gps_time_utc)
        self.assertIsNone(report.signal_dbfs)

    def test_capture_recovery_keeps_locn_and_voice_gps_separate(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            positions = directory / "positions.tsv"
            positions.write_text(ROW + ROW.replace("20:10:00", "20:10:02") +
                                 ROW.replace("2026/11/30\t20:10:00", "20261130\t201002"),
                                 encoding="ascii")
            output = directory / "gpx"
            import_log(positions, DsdNeoAdapter(), output)
            path = output / "123456" / "123456.gpx"
            self.assertEqual(len(ET.parse(path).findall(f".//{tag('trkpt')}")), 2)
            locn = " NMEA / LOCN; Source: 123456; 2026/11/30 20:09:57 (45.12°, 7.33°);\n"
            (directory / "decoder.log").write_text(
                f"20:10:00 Sync: +DMR MS/DM MODE/MONO\n{locn}"
                f"20:10:02 Sync: +DMR MS/DM MODE/MONO\n{locn}", encoding="utf-8")
            with (directory / "decoder.log").open("rb") as diagnostic:
                reader = DsdNeoDiagnostics(diagnostic)
                reader.poll(lambda event: None)
                archive_waypoints(output, [reader.enrich(DsdNeoAdapter().decode(ROW)).position])
            self.assertEqual(len(ET.parse(path).findall(tag("wpt"))), 2)

            import_log(positions, DsdNeoAdapter(), output)
            repaired = path.read_bytes()
            import_log(positions, DsdNeoAdapter(), output)
            self.assertEqual(path.read_bytes(), repaired)
            root = ET.parse(path)
            self.assertCountEqual([point.findtext(tag("time")) for point in root.findall(tag("wpt"))],
                                  ["2026-11-30T20:09:57Z", "2026-11-30T20:10:02Z"])
            track_point, = root.findall(f".//{tag('trkpt')}")
            self.assertEqual(track_point.findtext(tag("time")), "2026-11-30T20:10:02Z")

    def test_locn_without_fix_time_is_published_during_capture(self):
        zone = ZoneInfo("Europe/Rome")
        started = datetime(2026, 11, 30, 22, 59, 58, tzinfo=UTC)
        adapter = DsdNeoAdapter(zone)
        row = ROW.replace("2026/11/30\t20:10:00", "2026/12/01\t00:00:02")
        diagnostics = DsdNeoDiagnostics(BytesIO((
            "23:59:59 Sync: +DMR MS/DM MODE/MONO\n"
            "00:00:02 Sync: +DMR MS/DM MODE/MONO\n"
            " NMEA / LOCN; Source: 123456; (45.12°, 7.33°);\n"
        ).encode()), started_at=started, log_timezone=zone)
        diagnostics.poll(lambda event: None)
        with TemporaryDirectory() as folder:
            output = Path(folder)
            reports = []
            pending = {}
            _drain(BytesIO(row.encode("ascii")), adapter, output, final=False,
                   notify=reports.append, classify=diagnostics.enrich, pending=pending)
            report, = [event for event in reports if isinstance(event, Communication)]
            self.assertEqual(pending, {})
            self.assertTrue(report.waypoint)
            self.assertIsNone(report.gps_time_utc)
            self.assertIsNone(report.position.gps_time_utc)
            self.assertFalse(diagnostics.enrich(adapter.decode(row.replace("00123456", "00123457"))).waypoint)
            root = ET.parse(output / "123456" / "123456.gpx")
            waypoint, = root.findall(tag("wpt"))
            self.assertEqual(waypoint.findtext(tag("time")), "2026-11-30T23:00:02Z")
            self.assertEqual(root.findall(f".//{tag('trkpt')}"), [])

    def test_import_uses_local_sync_time_to_match_a_utc_locn_fix(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            positions = directory / "positions.tsv"
            positions.write_text(ROW.replace("2026/11/30\t20:10:00", "2026/12/01\t00:00:02"),
                                 encoding="ascii")
            positions.with_name("decoder.log").write_text(
                "00:00:02 Sync: +DMR slot1 [slot2] | Color Code=15 | R34C\n"
                " NMEA / LOCN; Source: 123456; 2026/11/30 22:59:58 (45.12°, 7.33°);\n",
                encoding="utf-8")
            output = directory / "gpx"
            import_log(positions, DsdNeoAdapter(ZoneInfo("Europe/Rome")), output)
            root = ET.parse(output / "123456" / "123456.gpx")
            point, = root.findall(tag("wpt"))
            self.assertEqual(point.findtext(tag("time")), "2026-11-30T22:59:58Z")
            self.assertEqual(root.findall(f".//{tag('trkpt')}"), [])

    def test_invalid_fixes_are_visible_but_never_archived(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            source = directory / "positions.tsv"
            source.write_text(ROW + ROW.replace("45.12", "91") +
                              ROW.replace("00123456", "00000000"), encoding="ascii")
            events = []
            with source.open("rb") as stream, self.assertLogs(level="WARNING"):
                _drain(stream, DsdNeoAdapter(), directory, final=True, notify=events.append)
            reports = [event for event in events if isinstance(event, Communication)]
            self.assertEqual(len(reports), 3)
            self.assertEqual(reports[0].speed_kmh, 0)
            self.assertEqual(reports[0].heading, 50)
            self.assertIsNone(reports[1].position)
            self.assertIsNone(reports[2].radio_id)
            self.assertIsNotNone(reports[2].coordinates)
            self.assertEqual(sum(event.state == "decode_error" for event in events
                                 if isinstance(event, ReceiverEvent)), 1)
            root = ET.parse(directory / "123456" / "123456.gpx")
            self.assertEqual(len(root.findall(f".//{tag('trkpt')}")), 1)

    def test_track_includes_waypoints_in_time_order_without_duplicates(self):
        adapter = DsdNeoAdapter()
        earlier = adapter.decode(ROW)
        later = adapter.decode(ROW.replace("20:10", "20:11"))
        newest = replace(adapter.decode(ROW.replace("20:10", "20:12")), waypoint=True)
        waypoint = replace(adapter.decode(ROW.replace("20:10:00", "20:10:30")), waypoint=True)
        coincident = replace(earlier, waypoint=True)
        operator = Operator()
        for event in (later, earlier, waypoint, waypoint, coincident, newest, replace(newest, waypoint=False)):
            operator.update(event)
        self.assertEqual(operator.track, [earlier.position, waypoint.position, later.position, newest.position])
        self.assertEqual(operator.waypoints, [waypoint.position, coincident.position, newest.position])
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            exported = directory / "export.gpx"
            export_operator(exported, "Squadra", operator.track, operator.waypoints)
            archive(directory, operator.track)
            archive_waypoints(directory, operator.waypoints)
            archive_waypoints(directory, operator.waypoints)
            for path in (exported, directory / "123456" / "123456.gpx"):
                root = ET.parse(path).getroot()
                self.assertEqual([node.tag for node in root], [tag("wpt")] * 3 + [tag("trk")])
                self.assertEqual([point.findtext(tag("time")) for point in root.findall(f".//{tag('trkpt')}")],
                                 ["2026-11-30T20:10:00Z", "2026-11-30T20:10:30Z",
                                  "2026-11-30T20:11:00Z", "2026-11-30T20:12:00Z"])
