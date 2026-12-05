from base64 import b64decode
from csv import DictReader
from dataclasses import replace
from io import StringIO
from os import utime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from rescuetrack.catalog import Catalog
from rescuetrack.config import Config
from rescuetrack.decoder_adapter import DsdNeoAdapter
from rescuetrack.gpx_writer import tag
from rescuetrack.models import Communication
from rescuetrack.records_csv import parse_records
from rescuetrack.session import ACTIVE_NAME, TrackingSession
from rescuetrack.tiles import tile_path
from rescuetrack.web import Console
from rescuetrack.web_maps import WebMaps


class WebRegressionTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        config_path = root / "config.toml"
        config = Config.defaults(config_path)
        self.session = TrackingSession(root / "data" / "sessions" / ACTIVE_NAME)
        self.maps = WebMaps(root / "data" / "maps", config)
        self.console = Console(config, self.session, Catalog(config_path, config),
                               self.maps, root / "data" / "receiver.json")

    def test_stale_catalog_save_and_duplicate_channel_frequencies(self):
        previous = self.console.snapshot(None, ("",) * 4)["catalogRevisions"]["channels"]
        rows = [{"name": "Operativo", "frequency": 433450000}]
        self.console.store_records("channels", {"records": rows, "previous": previous})
        with self.assertRaisesRegex(ValueError, "catalogo è cambiato"):
            self.console.store_records("channels", {"records": [], "previous": previous})
        state = self.console.snapshot(None, ("",) * 4)
        self.assertEqual(state["catalog"]["channels"][0]["name"], "Operativo")
        previous = state["catalogRevisions"]["channels"]
        rows.append({"name": "Secondo", "frequency": 433450000})
        with self.assertRaisesRegex(ValueError, "frequenza diversa"):
            self.console.store_records("channels", {"records": rows, "previous": previous})

    def test_channel_csv_rejects_duplicate_frequency_at_its_row(self):
        csv = StringIO("name;frequency_hz;notes\nUno;433450000;\nDue;433450000;\n")
        with self.assertRaisesRegex(ValueError, "Riga 3.*433450000"):
            parse_records(csv, profiles=False)

    def test_new_tracking_session_clears_communication_log(self):
        event = DsdNeoAdapter().decode("20261201\t201002\t123456\t45.13\t7.33\t0\t50")
        with self.session.connect() as database:
            self.session.append(database, event)
        self.console.notify(event)
        self.console.change_session()
        state = self.console.snapshot(None, ("",) * 4)
        self.assertEqual(state["radios"], [])
        self.assertEqual(state["log"], [])

    def test_sms_ids_distinguish_identical_messages_and_survive_log_filters(self):
        message = Communication(123456, None, "SMS", "Pronto")
        self.console.notify(message)
        first = self.console.snapshot(None, ("",) * 4)
        self.console.notify(message)
        state = self.console.snapshot(first["revision"], ("",) * 4)

        newest, oldest = state["logSmsIds"]
        self.assertNotEqual(newest, oldest)
        self.assertEqual(first["logSmsIds"], [oldest])
        self.assertEqual(state["log"][0], state["log"][1])
        self.assertEqual(state["radios"][0]["id"], 123456)
        self.assertEqual(state["radios"][0]["track"], [])
        self.assertIsNone(state["radios"][0]["latestTime"])

        filtered = self.console.snapshot(state["revision"], ("", "", "gps", ""))
        self.assertEqual(filtered["logSmsIds"], [])
        self.assertEqual(filtered["sms"], {newest: 123456, oldest: 123456})
        self.assertNotIn(newest.encode(), self.console.export_log(("",) * 4))

    def test_session_copy_and_zip_keep_sms_outside_the_visible_log(self):
        older_sms = Communication(123456, None, "SMS", "Messaggio privo di coordinate")
        self.console.notify(older_sms)
        for _ in range(self.console.log.maxlen):
            self.console.notify(Communication(None, None, "GPS", "Nessuna posizione"))
        self.assertNotIn(older_sms.data, str(self.console.snapshot(None, ("",) * 4)["log"]))

        row = "20261201\t201002\t123456\t45.13\t7.33\t0\t50"
        first = DsdNeoAdapter().decode(row)
        second = replace(DsdNeoAdapter().decode(row.replace("123456", "123457")), waypoint=True)
        with self.session.connect() as database:
            self.session.append(database, first)
            self.session.append(database, second)

        saved = self.session.path.with_name("salvata.rtsession")
        self.console.save_session(saved)
        self.assertFalse(TrackingSession(self.session.path).has_unsaved_changes())
        self.console.change_session(destination=saved)
        self.assertEqual(self.session.sms(), [])
        self.console.change_session(saved)
        state = self.console.snapshot(None, ("",) * 4)
        self.assertFalse(state["unsavedSession"])
        self.assertEqual(state["log"][0][-1], older_sms.data)

        destination = saved.with_suffix(".zip")
        self.console.export_session(destination)
        with ZipFile(destination) as archive:
            root = ET.fromstring(archive.read("tracce-e-waypoint.gpx"))
            self.assertEqual(len(root.findall(tag("trk"))), 2)
            self.assertEqual(len(root.findall(tag("wpt"))), 1)
            rows = list(DictReader(StringIO(archive.read("sms.csv").decode("utf-8-sig"))))
            self.assertEqual([row["SMS"] for row in rows], [older_sms.data])

    def test_truncated_png_is_rejected_and_replaced(self):
        image = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGAA"
                          "AAAEAAH2FzhVAAAAAElFTkSuQmCC")
        source = replace(self.maps.sources["openstreetmap"], authorized=True,
                         offline_url="https://example.test/{z}/{x}/{y}")
        self.maps.sources[source.key] = source
        tile = (12, 0, 0)
        path = tile_path(self.maps.directory, source.cache_key, tile)
        path.parent.mkdir(parents=True)
        path.write_bytes(image[:8])
        with self.assertRaises(FileNotFoundError):
            self.maps.tile(source.key, "12", "0", "0")

        with patch("rescuetrack.tiles.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = image
            self.maps.download(source, [tile])
            opener.return_value.open.assert_called_once()
        self.assertEqual(self.maps.tile(source.key, "12", "0", "0"), (image, "image/png"))
        self.assertEqual(self.maps.status()["message"], "Mappa pronta offline")

    def test_map_cache_limit_evicts_oldest_tiles_for_each_provider(self):
        source = replace(self.maps.sources["freemap"], authorized=True, cache_mb=1)
        older, newer, downloaded = (
            tile_path(self.maps.directory, source.cache_key, (12, 0, y)) for y in range(3)
        )
        older.parent.mkdir(parents=True)
        for path, timestamp in ((older, 1), (newer, 2)):
            path.write_bytes(b"a" * 400_000)
            utime(path, (timestamp, timestamp))
        other = self.maps.sources["opentopomap"]
        other_tile = tile_path(self.maps.directory, other.cache_key, (12, 0, 0))
        other_tile.parent.mkdir(parents=True)
        other_tile.write_bytes(b"b" * 400_000)

        image = b"\xff\xd8\xff" + b"\x00" * 399_995 + b"\xff\xd9"
        with patch("rescuetrack.tiles.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = image
            self.maps.download(source, [(12, 0, 2)])
        self.assertEqual(self.maps.status()["message"], "Mappa pronta offline")
        self.assertFalse(older.exists())
        self.assertTrue(newer.exists())
        self.assertEqual(downloaded.read_bytes(), image)
        self.assertTrue(other_tile.exists())
