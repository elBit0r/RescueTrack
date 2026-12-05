from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from rescuetrack.config import data_directory
from rescuetrack.file_lock import file_lock
from rescuetrack.web_settings import configure_profile, prompt_decoder, setup


class WebSetupTest(unittest.TestCase):
    def test_running_profile_blocks_configuration(self):
        with TemporaryDirectory() as temporary:
            config = Path(temporary) / "config.toml"
            lock = data_directory(config) / "sessions" / ".session.lock"
            lock.parent.mkdir(parents=True)
            with file_lock(lock), patch("builtins.input", side_effect=["", "q"]) as prompt:
                with patch("rescuetrack.web_settings.save_settings") as save:
                    self.assertFalse(configure_profile(config))
                    self.assertEqual(prompt.call_count, 2)
                    save.assert_not_called()
            with patch("rescuetrack.web_settings.save_settings") as save:
                self.assertTrue(configure_profile(config))
                save.assert_called_once_with(config)

    def test_running_service_requires_consent_before_any_configuration(self):
        module = "rescuetrack.web_settings"
        result = CompletedProcess([], 0, stdout="LoadState=loaded\nActiveState=active\n")
        with TemporaryDirectory() as temporary:
            unit = Path(temporary) / "rescuetrack.service"
            unit.touch()
            with (
                patch(f"{module}.SERVICE_UNIT", unit),
                patch(f"{module}.sys.argv", ["/usr/bin/rescuetrack"]),
                patch(f"{module}.sys.stdin.isatty", return_value=True),
                patch(f"{module}.os.geteuid", return_value=0),
                patch(f"{module}.subprocess.run", return_value=result) as run,
                patch("builtins.input", return_value="n"),
                redirect_stdout(StringIO()),
            ):
                self.assertEqual(setup(unit, explicit_config=False), 1)
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0][:2], ["systemctl", "show"])

    def test_configured_decoder_can_be_kept_or_reinstalled(self):
        module = "rescuetrack.web_settings"
        directory = Path("/tmp/decoder")
        saved = str(directory / "saved")
        reinstalled = directory / "reinstalled"
        with (
            patch(f"{module}.which", return_value=saved),
            patch(f"{module}.release_architecture", return_value="aarch64"),
            patch(f"{module}.install_decoder", return_value=reinstalled) as install,
            patch("builtins.input", side_effect=["", "i"]),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(prompt_decoder(saved, "dsd-neo", directory), (saved, True))
            install.assert_not_called()
            self.assertEqual(prompt_decoder(saved, "dsd-neo", directory), (str(reinstalled), False))
            install.assert_called_once()
