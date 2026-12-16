from base64 import b64decode
from csv import DictReader
from dataclasses import replace
from datetime import timedelta
from io import StringIO
import json
from wave import open as open_wave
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
from rescuetrack.recordings import JOURNAL_NAME, RecordingJournal, WAV_DIRECTORY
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

    def test_radio_activity_uses_reception_time_and_the_full_session(self):
        fix = DsdNeoAdapter().decode("20261201\t201002\t123456\t45.13\t7.33\t0\t50")
        received = fix.position.received_at_utc
        gps_time = received - timedelta(minutes=5)
        fix = replace(fix, position=replace(fix.position, gps_time_utc=gps_time))
        with self.session.connect() as database:
            self.session.append(database, fix)

        call_time = received + timedelta(minutes=1)
        self.console.notify(Communication(91, call_time, "Voce", "Chiamata"))
        for _ in range(self.console.log.maxlen):
            self.console.notify(Communication(None, None, "GPS", "Nessuna posizione"))

        state = self.console.snapshot(None, ("", "", "SMS", ""))
        radios = {radio["id"]: radio for radio in state["radios"]}
        self.assertEqual(radios[123456]["latestTime"], gps_time.isoformat())
        self.assertEqual(radios[123456]["activityTime"], received.isoformat())
        self.assertEqual(radios[91]["activityTime"], call_time.isoformat())
        self.assertIsNone(radios[91]["latestTime"])

    def test_session_zip_includes_gps_and_sms_outside_the_visible_log(self):
        older_sms = Communication(123456, None, "SMS", "Messaggio privo di coordinate")
        self.console.notify(older_sms)
        for _ in range(self.console.log.maxlen):
            self.console.notify(Communication(None, None, "GPS", "Nessuna posizione"))
        self.assertNotIn(older_sms.data, str(self.console.snapshot(None, ("",) * 4)["log"]))

        row = "20261201\t201002\t123456\t45.13\t7.33\t0\t50"
        first = DsdNeoAdapter().decode(row)
        second = replace(DsdNeoAdapter().decode("2026/12/01\t20:10:02\t123457\t45.13\t7.33\t0\t50"),
                         waypoint=True)
        with self.session.connect() as database:
            self.session.append(database, first)
            self.session.append(database, second)
        state = self.console.snapshot(None, ("",) * 4)
        self.assertEqual({radio["id"]: radio["waypoints"][0]["origin"] for radio in state["radios"]},
                         {123456: "ptt", 123457: "data"})

        destination = self.session.path.with_name("sessione.zip")
        self.console.change_session(destination=destination)
        self.assertEqual(self.session.sms(), [])
        with ZipFile(destination) as archive:
            roots = [ET.fromstring(archive.read(f"gpx/radio-{radio}.gpx")) for radio in (123456, 123457)]
            self.assertEqual(sum(len(root.findall(tag("trk"))) for root in roots), 2)
            self.assertEqual([len(root.findall(tag("wpt"))) for root in roots], [1, 1])
            rows = list(DictReader(StringIO(archive.read("comunicazioni.csv").decode("utf-8-sig"))))
            self.assertEqual([row["Dati"] for row in rows if row["Tipo"] == "SMS"], [older_sms.data])
            self.assertEqual([row["Latitudine"] for row in rows if row["Tipo"] == "GPS"], ["45.13", "45.13"])

    def test_recordings_use_capture_and_slot_and_export_in_start_order(self):
        capture = self.console.config.raw_dir.resolve() / "capture-test"
        calls = capture / WAV_DIRECTORY
        calls.mkdir(parents=True)
        started = DsdNeoAdapter().decode("20261201\t201002\t123456\t45.13\t7.33\t0\t50").received_at_utc
        voice = Communication(123456, started, "Voce", "", target_id=91,
                              target_kind="group", slot=1, capture=str(capture))
        for event in (voice, replace(voice, slot=2), replace(voice, slot=2),
                      replace(voice, capture=str(capture.with_name("capture-old")))):
            self.console.notify(event)

        publications = []
        for name, when, slot in (("second_GROUP_call.wav", 1, 1), ("first_GROUP_call.wav", 0, 0)):
            with open_wave(str(calls / name), "wb") as stream:
                stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                stream.writeframes(b"\0" * 8000)
            publications.append(json.dumps({
                "v": 1, "type": "publish", "file": f"calls/{name}",
                "start": int(started.timestamp()) + when, "duration_ms": 500,
                "source": "123456", "target": "91", "slot": slot,
            }))
        journal_path = capture / JOURNAL_NAME
        journal_path.write_text("\n".join(publications), encoding="utf-8")
        journal = RecordingJournal(capture)
        for recording in journal.poll():
            self.console.notify(recording)
        self.assertEqual(len(self.session.export_contents()[2]), 1)
        with journal_path.open("a", encoding="utf-8") as stream:
            stream.write("\n")
        for recording in journal.poll():
            self.console.notify(recording)
        for recording in RecordingJournal(capture).poll():
            self.console.notify(recording)
        state = self.console.snapshot(None, ("",) * 4)
        self.assertFalse(state["recording"])
        self.assertEqual(state["logAudioIds"][:3], [None, None, None])
        self.assertEqual(state["logAudioDurationsMs"], [None, None, None, 500])
        self.assertEqual(self.console.audio_path(state["logAudioIds"][3]), calls / "first_GROUP_call.wav")

        destination = self.session.path.with_name("audio.zip")
        self.console.export_session(destination)
        with ZipFile(destination) as archive:
            audio = [entry for entry in archive.namelist() if entry.startswith("audio/")]
            self.assertEqual(audio, ["audio/00000001_20261201T201002Z.wav", "audio/00000002_20261201T201003Z.wav"])
            rows = list(DictReader(StringIO(archive.read("comunicazioni.csv").decode("utf-8-sig"))))
            self.assertEqual([row["Tipo"] for row in rows if row["Audio"]], ["Voce", "Audio"])
        (calls / "first_GROUP_call.wav").unlink()
        self.assertFalse(any(self.console.snapshot(None, ("",) * 4)["logAudioIds"]))
        self.console.export_session(destination)
        with ZipFile(destination) as archive:
            rows = list(DictReader(StringIO(archive.read("comunicazioni.csv").decode("utf-8-sig"))))
            self.assertEqual([row["Audio"] for row in rows if row["Tipo"] == "Voce"], [""] * 4)
            self.assertEqual(len([name for name in archive.namelist() if name.startswith("audio/")]), 1)
        self.console.set_recording(True, state["sessionId"])
        self.console.change_session(discard=True)
        self.assertFalse(self.console.snapshot(None, ("",) * 4)["recording"])
        self.assertTrue((calls / "second_GROUP_call.wav").is_file())
        with self.assertRaises(FileNotFoundError):
            self.console.audio_path(state["logAudioIds"][3])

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
