from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from rescuetrack.web_access import WebAccess


class WebAccessTests(TestCase):
    def test_logout_removes_only_that_session_and_late_poll_cannot_restore_it(self):
        with TemporaryDirectory() as directory:
            sessions = {"first", "second"}
            access = WebAccess(Path(directory) / "web-access.sqlite3", session_active=sessions.__contains__)
            first, second = uuid4(), uuid4()
            access.presence(first, "::1", False, "prima", session="first")
            access.presence(second, "::1", False, "seconda", session="second")

            sessions.remove("first")
            access.end_session("first")
            state = access.presence(first, "::1", True, "prima", session="first")

            self.assertEqual(state["onlineCount"], 1)
            self.assertEqual([entry["username"] for entry in state["onlineClients"]], ["seconda"])
            self.assertEqual(len(access.history(100)["entries"]), 2)

    def test_presence_expires_and_history_survives_restart(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "web-access.sqlite3"
            access = WebAccess(path, "operatore")
            client = uuid4()
            with patch("rescuetrack.web_access.monotonic") as clock:
                clock.return_value = 10
                self.assertEqual(access.presence(client, "::1", False)["onlineCount"], 1)
                clock.return_value = 20
                self.assertEqual(access.presence(client, "::1", False)["onlineCount"], 1)
                self.assertEqual(access.presence(uuid4(), "::1", False)["onlineCount"], 2)
                self.assertEqual(len(access.history(100)["entries"]), 2)
                clock.return_value = 80
                self.assertEqual(access.presence(None, "::1", True)["onlineClients"], [])
                access.presence(client, "127.0.0.1", False)
                access.presence(client, "::1", False)

            restarted = WebAccess(path, "operatore")
            self.assertEqual(restarted.presence(None, "::1", False)["onlineCount"], 0)
            restarted.PAGE_SIZE = 2
            page = restarted.history(100)
            older = restarted.history(page["before"])
            self.assertEqual([entry["id"] for entry in page["entries"] + older["entries"]], [4, 3, 2, 1])
            self.assertEqual([entry["ip"] for entry in page["entries"]], ["::1", "127.0.0.1"])
            self.assertEqual(page["entries"][0]["username"], "operatore")
            self.assertIsNone(older["before"])
