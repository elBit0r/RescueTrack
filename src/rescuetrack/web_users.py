"""Per-profile user accounts shared by the console, setup and CLI."""
from contextlib import closing
import os
import sqlite3

from .web_auth import hash_password, valid_password, valid_username


ROLES = ("admin", "user")


class WebUsers:
    def __init__(self, path):
        self.path = path

    @classmethod
    def for_profile(cls, config_path):
        return cls(config_path.resolve().with_suffix(".users.sqlite3"))

    def connect(self):
        # Keep SQLite from silently creating an empty store if the file disappears.
        return sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)

    def initialize(self, username, password_hash):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
        with closing(self.connect()) as database, database:
            database.execute("BEGIN IMMEDIATE")
            database.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('admin', 'user'))
                )
            """)
            if database.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None:
                if password_hash is None:
                    raise ValueError("Configura il primo amministratore con --setup.")
                database.execute("INSERT INTO users VALUES (?, ?, 'admin')", (username, password_hash))

    def credentials(self, username):
        with closing(self.connect()) as database:
            return database.execute("SELECT password_hash, role FROM users WHERE username = ?", (username,)).fetchone()

    def list(self):
        with closing(self.connect()) as database:
            return [{"username": name, "role": role}
                    for name, role in database.execute("SELECT username, role FROM users ORDER BY username")]

    def change(self, action, username, *, role=None, password=None, actor=None):
        if not valid_username(username):
            raise ValueError("Nome utente non valido.")
        if action == "add" and (len(username.encode()) > 256 or username.strip() != username):
            raise ValueError("Nome utente non valido.")
        if action in ("add", "role") and role not in ROLES:
            raise ValueError("Ruolo non valido.")
        password_hash = None
        if action in ("add", "passwd"):
            if not valid_password(password) or len(password.encode()) > 1024:
                raise ValueError("Inserisci una password valida di massimo 1024 byte.")
            password_hash = hash_password(password)

        with closing(self.connect()) as database, database:
            database.execute("BEGIN IMMEDIATE")
            if actor is not None and database.execute(
                    "SELECT 1 FROM users WHERE username = ? AND role = 'admin'", (actor,)).fetchone() is None:
                raise PermissionError("Operazione riservata agli amministratori.")
            current = database.execute("SELECT role FROM users WHERE username = ?", (username,)).fetchone()
            if action == "add":
                if current is not None:
                    raise ValueError("Il nome utente è già in uso.")
                database.execute("INSERT INTO users VALUES (?, ?, ?)", (username, password_hash, role))
                return
            if current is None:
                raise ValueError("Utente inesistente.")
            if current[0] == "admin" and (action == "delete" or (action == "role" and role == "user")):
                if database.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0] == 1:
                    raise ValueError("Deve rimanere almeno un amministratore.")
            if action == "delete":
                database.execute("DELETE FROM users WHERE username = ?", (username,))
            elif action == "role":
                database.execute("UPDATE users SET role = ? WHERE username = ?", (role, username))
            elif action == "passwd":
                database.execute("UPDATE users SET password_hash = ? WHERE username = ?", (password_hash, username))
            else:
                raise ValueError("Operazione utente sconosciuta.")


def open_users(config_path, settings):
    users = WebUsers.for_profile(config_path)
    if settings.managed_users and not users.path.is_file():
        raise ValueError(f"Archivio utenti mancante: {users.path}")
    if users.path.exists() or settings.password_hash is not None:
        users.initialize(settings.username, settings.password_hash)
        return users
    return None
