from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

from rescuetrack.__main__ import main
from rescuetrack.config import Config
from rescuetrack.decoder_adapter import DsdNeoAdapter
from rescuetrack.gpx_writer import archive, tag
from rescuetrack.receiver import import_log


FIXTURE = Path(__file__).parent / "fixtures" / "dsd-neo-positions.tsv"


class PositionArchiveTests(unittest.TestCase):
    def test_cli_import_uses_default_output_for_missing_alternate_config(self):
        with TemporaryDirectory() as folder:
            config = Path(folder) / "profile.toml"
            with patch.object(sys, "argv", ["rescuetrack", "--config", str(config), "import-log", str(FIXTURE)]), \
                    self.assertLogs(level="INFO"):
                self.assertEqual(main(), 0)
            self.assertTrue((config.parent / "data/gpx/123456/123456.gpx").is_file())
            self.assertFalse(config.exists())

    def test_import_and_restart(self):
        with TemporaryDirectory() as temp:
            output = Path(temp)
            with self.assertLogs(level="INFO") as logs:
                import_log(FIXTURE, DsdNeoAdapter(), output)
            self.assertIn("Punti aggiunti 3, duplicati 1, righe scartate 3", logs.output[-1])
            files = sorted(output.glob("*/*.gpx"))
            self.assertEqual([path.relative_to(output).as_posix() for path in files],
                             ["123456/123456.gpx", "654321/654321.gpx"])
            before = [path.read_bytes() for path in files]
            for path, expected in zip(files, [["20:10:00", "20:20:00"], ["20:10:00"]]):
                root = ET.parse(path).getroot()
                self.assertEqual(root.tag, tag("gpx"))
                self.assertEqual(root.attrib["version"], "1.1")
                self.assertEqual(len(root.findall(tag("trk"))), 1)
                points = root.findall(f".//{tag('trkpt')}")
                self.assertEqual([point.findtext(tag("time")) for point in points],
                                 [f"2026-11-30T{stamp}Z" for stamp in expected])
                self.assertTrue(all(point.find(tag("ele")) is None for point in points))
            with self.assertLogs(level="INFO") as logs:
                import_log(FIXTURE, DsdNeoAdapter(), output)
            self.assertIn("Punti aggiunti 0, duplicati 4, righe scartate 3", logs.output[-1])
            self.assertEqual([path.read_bytes() for path in files], before)

    def test_failed_replace_preserves_previous_file(self):
        adapter = DsdNeoAdapter()
        with TemporaryDirectory() as temp:
            output = Path(temp)
            with FIXTURE.open() as stream:
                first = adapter.parse(next(stream))
                next(stream)
                second = adapter.parse(next(stream))
            archive(output, [first])
            path = output / "123456" / "123456.gpx"
            before = path.read_bytes()
            with patch("rescuetrack.gpx_writer.os.replace", side_effect=OSError("test failure")):
                with self.assertRaises(OSError):
                    archive(output, [second])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertEqual(archive(output, [second]), (1, 0))

    def test_log_timezone_and_invalid_rows(self):
        adapter = DsdNeoAdapter(ZoneInfo("Europe/Rome"))
        suffix = "\t00000001\t-90\t180\t0\t0"
        event = adapter.parse("2026/11/30\t20:10:00" + suffix)
        self.assertEqual(event.received_at_utc, datetime(2026, 11, 30, 19, 10, tzinfo=UTC))
        self.assertIsNone(event.gps_time_utc)
        for line in (
            "2026/10/25\t02:30:00" + suffix,
            "2026/03/29\t02:30:00" + suffix,
            "2026/11/30\t20:10:00" + suffix.replace("-90", "NaN"),
            "2026/11/30\t20:10:00" + suffix.replace("180", "180.01"),
            "2026/11/30\t20:10:00" + suffix.replace("00000001", "16777216"),
        ):
            with self.subTest(line=line), self.assertRaises(ValueError):
                adapter.parse(line)

    def test_antimeridian_is_written_in_gpx_range(self):
        adapter = DsdNeoAdapter()
        line = "2026/11/30\t20:10:00\t00000001\t-90\t{}\t0\t0"
        positions = [adapter.parse(line.format(lon)) for lon in ("180", "-180")]
        with TemporaryDirectory() as temp:
            output = Path(temp)
            self.assertEqual(archive(output, positions), (1, 1))
            root = ET.parse(output / "1" / "1.gpx")
            point, = root.findall(f".//{tag('trkpt')}")
            self.assertEqual(point.get("lon"), "-180")

    def test_compact_embedded_gps_log_timestamp(self):
        event = DsdNeoAdapter().parse("20261130\t214802\t00012345\t45.12\t7.33\t0\t 0\t ")
        self.assertEqual(event.radio_id, 12345)
        self.assertEqual(event.received_at_utc, datetime(2026, 11, 30, 21, 48, 2, tzinfo=UTC))

    def test_decoder_command_preserves_frequency_and_device(self):
        config = Config(Path("raw"), Path("gpx"), frequency_hz=169800001,
                        rtl_device=2, gain_db=22, ppm=-2)
        adapter = DsdNeoAdapter()
        positions = Path("positions.tsv")
        manual = ["dsd-neo", "-fs", "-i", "rtl:2:169.800001M:22:-2:48:0:2",
                  "-o", "null", "-L", str(positions), "-Z"]
        self.assertEqual(adapter.command(config, positions), [*manual, "--auto-ppm"])
        self.assertEqual(
            adapter.command(replace(config, auto_ppm=False), positions), manual,
        )
