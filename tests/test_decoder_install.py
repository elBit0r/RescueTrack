from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from rescuetrack.decoder_adapter import decoder_command
from rescuetrack.decoder_install import install_decoder, select_decoder


class DecoderInstallTests(unittest.TestCase):
    def test_pinned_download_is_verified_before_replacing_decoder(self):
        image = b"fixture for the official AppImage"
        checksum = sha256(image).hexdigest()
        with (
            TemporaryDirectory() as folder,
            patch("rescuetrack.decoder_install.release_architecture", return_value="x86_64"),
            patch("rescuetrack.decoder_install.BUILDS", {"x86_64": checksum}),
            patch("rescuetrack.decoder_install.urlopen") as download,
        ):
            directory = Path(folder)
            download.return_value = BytesIO(image)
            path = install_decoder(directory)
            self.assertEqual(path.read_bytes(), image)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o700)
            request, = download.call_args.args
            self.assertTrue(request.full_url.endswith(
                "/v2.13.0/dsd-neo-linux-x86_64-portable-v2.13.0.AppImage"
            ))

            download.return_value = BytesIO(b"corrupted download")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                install_decoder(directory)
            self.assertEqual(path.read_bytes(), image)
            self.assertEqual(list(directory.iterdir()), [path])

            download.return_value = BytesIO(image)
            with patch.object(download.return_value, "read", side_effect=[image, KeyboardInterrupt]):
                with self.assertRaises(KeyboardInterrupt):
                    install_decoder(directory)
            self.assertEqual(path.read_bytes(), image)
            self.assertEqual(list(directory.iterdir()), [path])

    @unittest.skipUnless(os.name == "posix", "Verifica dell’AppImage Linux")
    def test_non_executable_local_appimage_is_copied_without_changing_original(self):
        image = b"\x7fELF\x00\x00\x00\x00AI\x02payload"
        with TemporaryDirectory() as folder, patch(
            "rescuetrack.decoder_install.platform.system", return_value="Linux",
        ):
            original = Path(folder) / "DSD neo.AppImage"
            original.write_bytes(image)
            original.chmod(0o600)
            directory = original.parent / "managed"

            path = select_decoder(str(original), directory)

            self.assertEqual(path.parent, directory)
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.read_bytes(), image)
            self.assertEqual(original.stat().st_mode & 0o777, 0o600)
            self.assertEqual(decoder_command(str(path), "-h"),
                             [str(path), "--appimage-extract-and-run", "-h"])
