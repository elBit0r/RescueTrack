"""Password verification, throttling and browser sessions."""
from base64 import b64decode
from binascii import Error
from collections import OrderedDict
from hashlib import pbkdf2_hmac
from hmac import compare_digest, digest
from math import ceil
from secrets import token_bytes, token_urlsafe
from threading import Lock
from time import monotonic
import re


HASH_FORMAT = re.compile(r"pbkdf2-sha256\$600000\$([a-f0-9]{32})\$([a-f0-9]{64})")


def valid_password(password):
    return isinstance(password, str) and bool(password) and all(ord(char) >= 32 and ord(char) != 127 for char in password)


def valid_username(username):
    return valid_password(username) and ":" not in username


def derive(password, salt):
    return pbkdf2_hmac("sha256", password, salt, 600_000)


def hash_password(password):
    salt = token_bytes(16)
    return f"pbkdf2-sha256$600000${salt.hex()}${derive(password.encode(), salt).hex()}"


class WebAuth:
    MAX_TRACKED = 4096
    MAX_VERIFYING = 2
    IDLE_TIMEOUT = 300
    SESSION_LIFETIME = 12 * 60 * 60

    def __init__(self, username=None, password_hash=None, *, lookup=None):
        self.lookup = lookup if lookup is not None else (
            lambda name: (password_hash, "admin") if name == username else None
        )
        self.cache_key = token_bytes(32)
        self.accepted = OrderedDict()
        self.failures = OrderedDict()
        self.verifying = set()
        self.sessions = OrderedDict()
        self.lock = Lock()

    def check(self, ip, authorization):
        """Return (authenticated, retry_after_in_seconds)."""
        identity, retry_after = self.authenticate(ip, authorization)
        return identity is not None, retry_after

    def authenticate(self, ip, authorization):
        """Return ((username, role) or None, retry_after_in_seconds)."""
        if authorization is None:
            return None, 0
        scheme, _, encoded = authorization.partition(" ")
        try:
            raw = b64decode(encoded.strip(), validate=True) if scheme.lower() == "basic" else b""
        except (Error, ValueError):
            raw = b""
        verified, retry_after = self.verify(ip, raw)
        return verified[:2] if verified is not None else None, retry_after

    def login(self, ip, username, password):
        raw = b""
        if valid_username(username) and valid_password(password):
            raw = f"{username}:{password}".encode()
        verified, retry_after = self.verify(ip, raw)
        if verified is None:
            return None, retry_after
        token = token_urlsafe(32)
        with self.lock:
            now = monotonic()
            while self.sessions and next(iter(self.sessions.values()))[2] <= now:
                self.sessions.popitem(last=False)
            if len(self.sessions) >= self.MAX_TRACKED:
                self.sessions.popitem(last=False)
            self.sessions[token] = verified[0], verified[2], now + self.SESSION_LIFETIME
        return token, 0

    def session_identity(self, token):
        with self.lock:
            session = self.sessions.get(token)
            if session is None:
                return None
            username, password_hash, expires = session
            if expires <= monotonic():
                del self.sessions[token]
                return None
        credentials = self.lookup(username)
        if credentials is None or credentials[0] != password_hash:
            self.logout(token)
            return None
        return username, credentials[1]

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)

    def session_active(self, token):
        with self.lock:
            session = self.sessions.get(token)
            return session is not None and session[2] > monotonic()

    def verify(self, ip, raw):
        username, separator, password = raw.partition(b":")
        try:
            username = username.decode()
        except UnicodeDecodeError:
            separator = b""
        with self.lock:
            now = monotonic()
            while self.failures and now - next(iter(self.failures.values()))[2] >= self.IDLE_TIMEOUT:
                self.failures.popitem(last=False)
            count, until, _ = self.failures.get(ip, (0, 0, 0))
            if until > now:
                return None, ceil(until - now)
            if ip in self.verifying:
                return None, 1
            if len(self.verifying) >= self.MAX_VERIFYING:
                return None, 1
            if not count and len(self.failures) + len(self.verifying) >= self.MAX_TRACKED:
                return None, 1
            self.verifying.add(ip)

        try:
            credentials = self.lookup(username) if separator else None
            accepted = False
            if credentials is not None:
                password_hash, role = credentials
                candidate = digest(self.cache_key, raw, "sha256"), password_hash
                with self.lock:
                    cached = self.accepted.get(username)
                accepted = (cached is not None and candidate[1] == cached[1]
                            and compare_digest(candidate[0], cached[0]))
                if not accepted:
                    salt, expected = HASH_FORMAT.fullmatch(password_hash).groups()
                    accepted = compare_digest(derive(password, bytes.fromhex(salt)), bytes.fromhex(expected))
                    accepted = accepted and self.lookup(username) == credentials
            with self.lock:
                if accepted:
                    self.accepted[username] = candidate
                    self.accepted.move_to_end(username)
                    if len(self.accepted) > self.MAX_TRACKED:
                        self.accepted.popitem(last=False)
                    self.failures.pop(ip, None)
                else:
                    now = monotonic()
                    count = min(count + 1, 10)
                    delay = min(60, 2 ** (count - 5)) if count >= 5 else 0
                    self.failures[ip] = count, now + delay, now
                    self.failures.move_to_end(ip)
            return (username, role, password_hash) if accepted else None, 0
        finally:
            with self.lock:
                self.verifying.remove(ip)
