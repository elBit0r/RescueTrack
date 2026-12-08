from base64 import b64encode
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from rescuetrack.web_auth import WebAuth, hash_password
from rescuetrack.web_settings import WebSettings


def basic(value):
    return "Basic " + b64encode(value.encode()).decode()


class WebAuthTest(unittest.TestCase):
    def test_throttled_login_skips_user_lookup(self):
        lookup = Mock(return_value=None)
        auth = WebAuth(lookup=lookup)
        with patch("rescuetrack.web_auth.monotonic", return_value=100):
            for _ in range(5):
                self.assertEqual(auth.login("192.0.2.1", "test", "incorrect"), (None, 0))
            lookup.reset_mock()
            self.assertEqual(auth.login("192.0.2.1", "test", "incorrect"), (None, 1))
            lookup.assert_not_called()

    def test_backoff_is_per_ip_and_resets_after_success(self):
        auth = WebAuth("admin", hash_password("prova:è"))
        correct = basic("admin:prova:è")
        with patch("rescuetrack.web_auth.monotonic", return_value=100) as now:
            for _ in range(10):
                self.assertEqual(auth.check("192.0.2.1", None), (False, 0))
            for _ in range(5):
                self.assertEqual(auth.check("192.0.2.1", "Basic !!!"), (False, 0))
            self.assertEqual(auth.check("192.0.2.1", correct), (False, 1))
            self.assertEqual(auth.check("192.0.2.2", correct), (True, 0))
            now.return_value = 101
            self.assertEqual(auth.check("192.0.2.1", basic("other:wrong")), (False, 0))
            self.assertEqual(auth.check("192.0.2.1", correct), (False, 2))
            now.return_value = 103
            self.assertEqual(auth.check("192.0.2.1", correct), (True, 0))
            self.assertEqual(auth.check("192.0.2.1", "Basic !!!"), (False, 0))
            self.assertEqual(auth.check("192.0.2.1", correct), (True, 0))

    def test_legacy_settings_round_trip(self):
        with TemporaryDirectory() as temporary:
            config = Path(temporary) / "config.toml"
            path = WebSettings.path_for(config)
            path.write_text(json.dumps({"password": "prova:è", "port": 8081}))
            settings = WebSettings.load(config)
            self.assertTrue(settings.legacy_password)
            settings.save(config)
            self.assertNotIn("password", json.loads(path.read_text()))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            migrated = WebSettings.load(config)
            self.assertFalse(migrated.legacy_password)
            self.assertEqual(migrated.username, "admin")
            self.assertEqual(migrated.port, 8081)
            auth = WebAuth(migrated.username, migrated.password_hash)
            self.assertEqual(auth.check("127.0.0.1", basic("admin:prova:è")), (True, 0))
