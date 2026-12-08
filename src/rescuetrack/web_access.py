"""Persistent console access history and in-memory browser presence."""
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from threading import Lock
from time import monotonic


class WebAccess:
    TIMEOUT = 60
    PAGE_SIZE = 50

    def __init__(self, path, username=None, *, session_active=None):
        self.path = path
        self.username = username
        self.session_active = session_active
        self.clients = {}
        self.lock = Lock()
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        with closing(sqlite3.connect(path)) as database, database:
            database.execute("""
                CREATE TABLE IF NOT EXISTS accesses (
                    id INTEGER PRIMARY KEY,
                    started TEXT NOT NULL,
                    username TEXT,
                    ip TEXT NOT NULL
                )
            """)

    def presence(self, client, ip, include_clients, username=None, *, session=None):
        username = username if username is not None else self.username
        with self.lock:
            now = monotonic()
            for key, (last_seen, _) in list(self.clients.items()):
                if now - last_seen >= self.TIMEOUT:
                    del self.clients[key]
            if client is not None and (session is None or self.session_active(session)):
                key = session, client
                previous = self.clients.get(key)
                if previous is None or (previous[1]["ip"], previous[1]["username"]) != (ip, username):
                    entry = {"started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "username": username, "ip": ip}
                    with closing(sqlite3.connect(self.path)) as database, database:
                        database.execute("INSERT INTO accesses (started, username, ip) VALUES (:started, :username, :ip)",
                                         entry)
                else:
                    entry = previous[1]
                self.clients[key] = now, entry
            result = {"onlineCount": len(self.clients)}
            if include_clients:
                result["onlineClients"] = [entry for _, entry in self.clients.values()]
            return result

    def end_session(self, session):
        with self.lock:
            for key in list(self.clients):
                if key[0] == session:
                    del self.clients[key]

    def history(self, before):
        with closing(sqlite3.connect(self.path)) as database:
            database.row_factory = sqlite3.Row
            rows = database.execute("""
                SELECT id, started, username, ip FROM accesses
                WHERE id < ?
                ORDER BY id DESC LIMIT ?
            """, (before, self.PAGE_SIZE + 1)).fetchall()
        page = rows[:self.PAGE_SIZE]
        return {"entries": [dict(row) for row in page],
                "before": page[-1]["id"] if len(rows) > self.PAGE_SIZE else None}
