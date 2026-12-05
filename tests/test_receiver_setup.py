from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from rescuetrack.__main__ import main
from rescuetrack.config import Config
from rescuetrack.receiver import probe_devices, probe_rtl_input, rtl_devices
from rescuetrack.web_preferences import save_preferences
from rescuetrack.web_settings import prompt_receiver


class ReceiverSetupTest(unittest.TestCase):
    def test_devices_uses_saved_receiver_settings(self):
        with TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            preferences = config.parent / "data" / "receiver.json"
            preferences.parent.mkdir()
            settings = {"rtl_device": 2, "gain_db": 19, "ppm": -2, "auto_ppm": False}
            save_preferences(preferences, settings)
            with patch.object(sys, "argv", ["rescuetrack", "--config", str(config), "devices"]), \
                    patch("rescuetrack.__main__.probe_devices", return_value=0) as probe:
                self.assertEqual(main(), 0)
            used = probe.call_args.args[0]
            self.assertEqual({key: getattr(used, key) for key in settings}, settings)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        decoder = root / "decoder"
        decoder.write_text(f"""#!{sys.executable}
import sys
import time

if "--rtl-list" in sys.argv:
    print("Unrecognized option '--rtl-list'", file=sys.stderr)
    sys.exit(1)
print("NOTICE: RTL Input: Found 3 device(s):", flush=True)
print("NOTICE:   0:  Realtek, RTL2838, SN: 001", flush=True)
print("NOTICE:   1:  Realtek, RTL2838, SN: 002", flush=True)
print("NOTICE:   2:  Realtek, RTL2838, SN: 003", flush=True)
index = sys.argv[sys.argv.index("-i") + 1].split(":")[1]
if index == "0":
    print("Failed to open rtlsdr device 0.", flush=True)
    sys.exit(1)
if index == "2":
    print("Please fix the device permissions", flush=True)
    print("Failed to open rtlsdr device 2.", flush=True)
    sys.exit(1)
print("Starting RTL async read...", flush=True)
time.sleep(30)
""")
        decoder.chmod(0o755)
        self.config = Config(raw_dir=root / "raw", gpx_dir=root / "gpx", decoder=str(decoder))

    def test_lists_devices_on_213_even_if_first_device_cannot_open(self):
        output = BytesIO()
        self.assertEqual(probe_devices(self.config, output, timeout=3), 0)
        self.assertEqual(list(rtl_devices(output.getvalue())), [0, 1, 2])
        self.assertEqual(rtl_devices(b"NOTICE:  0:  \x02\xff\n"), {0: "RTL-SDR (descrizione non disponibile)"})

    def test_rejects_failed_open_and_can_select_another_device(self):
        opened, log = probe_rtl_input(self.config, timeout=3)
        self.assertFalse(opened)
        self.assertIn(b"Failed to open rtlsdr device 0", log)
        output = StringIO()
        with patch("builtins.input", side_effect=["0", "1"]), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(prompt_receiver(self.config), 1)
        self.assertIn("Apertura non confermata", output.getvalue())
        self.assertNotIn("sudo usermod", output.getvalue())
        self.assertIn("Dispositivo RTL-SDR 1 aperto e rilasciato", output.getvalue())
        self.assertFalse(list(self.config.raw_dir.glob("capture-*")))

    def test_denied_usb_access_suggests_udev_and_group(self):
        output = StringIO()
        with patch("builtins.input", side_effect=["2", "s"]), redirect_stdout(output), redirect_stderr(output):
            self.assertIsNone(prompt_receiver(self.config))
        diagnostic = output.getvalue()
        self.assertIn("sudo apt install librtlsdr0", diagnostic)
        self.assertIn("sudo usermod -aG plugdev", diagnostic)
        self.assertIn("sudo udevadm control --reload-rules", diagnostic)
