from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from rescuetrack.web import Handler, SESSION_COOKIE, SESSION_HEADER
from rescuetrack.web_auth import WebAuth, hash_password
from rescuetrack.web_settings import WebSettings
from rescuetrack.web_users import WebUsers, open_users


def basic(username, password):
    return "Basic " + b64encode(f"{username}:{password}".encode()).decode()


class BrowserSessionBindingTest(unittest.TestCase):
    def test_browser_mutations_require_the_session_that_opened_the_page(self):
        handler = object.__new__(Handler)
        auth = Mock()
        auth.session_identity.return_value = ("secondo", "admin")
        handler.server = SimpleNamespace(auth=auth)
        handler.command = "POST"
        handler.client_address = ("127.0.0.1", 0)
        handler.headers = {"Cookie": f"{SESSION_COOKIE}=second"}
        handler.json = Mock()

        self.assertFalse(handler.authorized())
        self.assertEqual(handler.json.call_args.args[1], 409)
        handler.headers[SESSION_HEADER] = handler.session_binding("first")
        self.assertFalse(handler.authorized())
        self.assertEqual(handler.json.call_args.args[0]["code"], "session_changed")

        handler.headers[SESSION_HEADER] = handler.session_binding("second")
        self.assertTrue(handler.authorized())
        self.assertEqual((handler.username, handler.auth_session), ("secondo", "second"))


class WebUsersTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.config = Path(temporary.name) / "config.toml"
        self.users = WebUsers.for_profile(self.config)
        self.users.initialize("admin", hash_password("admin-test"))

    def test_authentication_tracks_roles_and_revokes_cached_credentials(self):
        self.users.change("add", "operatore", role="user", password="old")
        auth = WebAuth(lookup=self.users.credentials)
        ip = "127.0.0.1"
        self.assertEqual(auth.authenticate(ip, basic("operatore", "old")), (("operatore", "user"), 0))

        cli = WebUsers.for_profile(self.config)
        cli.change("role", "operatore", role="admin")
        self.assertEqual(auth.authenticate(ip, basic("operatore", "old")), (("operatore", "admin"), 0))
        cli.change("passwd", "operatore", password="new")
        self.assertEqual(auth.authenticate(ip, basic("operatore", "old")), (None, 0))
        self.assertEqual(auth.authenticate(ip, basic("operatore", "new")), (("operatore", "admin"), 0))
        cli.change("delete", "operatore")
        self.assertEqual(auth.authenticate(ip, basic("operatore", "new")), (None, 0))
        self.assertEqual(cli.list(), [{"username": "admin", "role": "admin"}])

    def test_concurrent_removal_and_demotion_preserve_last_admin(self):
        self.users.change("add", "secondo", role="admin", password="second-test")
        with ThreadPoolExecutor(max_workers=2) as workers:
            changes = [
                workers.submit(self.users.change, "delete", "admin"),
                workers.submit(self.users.change, "role", "secondo", role="user"),
            ]
        errors = [change.exception() for change in changes if change.exception() is not None]
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], ValueError)
        self.assertEqual(sum(user["role"] == "admin" for user in self.users.list()), 1)

    def test_migration_preserves_name_and_uses_existing_store_on_retry(self):
        config = self.config.with_name("precedente.toml")
        settings = WebSettings(username="recuetrack", password_hash=hash_password("precedente"))
        accounts = open_users(config, settings)
        self.assertEqual(accounts.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(accounts.credentials("recuetrack"), (settings.password_hash, "admin"))
        accounts.change("passwd", "recuetrack", password="nuova")
        retried = open_users(config, settings)
        self.assertNotEqual(retried.credentials("recuetrack")[0], settings.password_hash)

    def test_missing_managed_archive_requires_recovery(self):
        config = self.config.with_name("mancante.toml")
        with self.assertRaisesRegex(ValueError, "Archivio utenti mancante"):
            open_users(config, WebSettings(managed_users=True))

    def test_browser_logout_revokes_only_that_session_and_password_reset_revokes_the_rest(self):
        auth = WebAuth(lookup=self.users.credentials)
        ip = "127.0.0.1"
        first, retry_after = auth.login(ip, "admin", "admin-test")
        self.assertEqual(retry_after, 0)
        second, _ = auth.login(ip, "admin", "admin-test")
        self.assertNotEqual(first, second)
        self.assertEqual(auth.session_identity(first), ("admin", "admin"))
        auth.logout(first)
        self.assertIsNone(auth.session_identity(first))
        self.assertEqual(auth.session_identity(second), ("admin", "admin"))
        self.users.change("passwd", "admin", password="nuova")
        self.assertIsNone(auth.session_identity(second))
        self.assertEqual(auth.authenticate(ip, basic("admin", "nuova")), (("admin", "admin"), 0))
