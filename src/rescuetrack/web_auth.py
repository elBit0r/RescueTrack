"""Password hashing and throttling for HTTPS Basic authentication."""
from base64 import b64decode
from binascii import Error
from collections import OrderedDict
from hashlib import pbkdf2_hmac
from hmac import compare_digest, digest
from math import ceil
from secrets import token_bytes
from threading import Lock
from time import monotonic
import re


HASH_FORMAT = re.compile(r"pbkdf2-sha256\$600000\$([a-f0-9]{32})\$([a-f0-9]{64})")


def derive(password, salt):
    return pbkdf2_hmac("sha256", password, salt, 600_000)


def hash_password(password):
    salt = token_bytes(16)
    return f"pbkdf2-sha256$600000${salt.hex()}${derive(password.encode(), salt).hex()}"


class WebAuth:
    MAX_TRACKED = 4096
    MAX_VERIFYING = 2
    IDLE_TIMEOUT = 300

    def __init__(self, username, password_hash):
        self.username = username.encode()
        salt, expected = HASH_FORMAT.fullmatch(password_hash).groups()
        self.salt = bytes.fromhex(salt)
        self.expected = bytes.fromhex(expected)
        self.cache_key = token_bytes(32)
        self.accepted = None
        self.failures = OrderedDict()
        self.verifying = set()
        self.lock = Lock()

    def check(self, ip, authorization):
        """Return (authenticated, retry_after_in_seconds)."""
        if authorization is None:
            return False, 0
        scheme, _, encoded = authorization.partition(" ")
        try:
            raw = b64decode(encoded.strip(), validate=True) if scheme.lower() == "basic" else b""
        except (Error, ValueError):
            raw = b""
        username, separator, password = raw.partition(b":")
        candidate = None
        if separator and compare_digest(username, self.username):
            candidate = digest(self.cache_key, raw, "sha256")

        with self.lock:
            now = monotonic()
            while self.failures and now - next(iter(self.failures.values()))[2] >= self.IDLE_TIMEOUT:
                self.failures.popitem(last=False)
            count, until, _ = self.failures.get(ip, (0, 0, 0))
            if until > now:
                return False, ceil(until - now)
            if ip in self.verifying:
                return False, 1
            if candidate is not None and self.accepted is not None and compare_digest(candidate, self.accepted):
                self.failures.pop(ip, None)
                return True, 0
            if len(self.verifying) >= self.MAX_VERIFYING:
                return False, 1
            if not count and len(self.failures) + len(self.verifying) >= self.MAX_TRACKED:
                return False, 1
            self.verifying.add(ip)

        try:
            accepted = candidate is not None and compare_digest(derive(password, self.salt), self.expected)
            with self.lock:
                if accepted:
                    self.accepted = candidate
                    self.failures.pop(ip, None)
                else:
                    now = monotonic()
                    count = min(count + 1, 10)
                    delay = min(60, 2 ** (count - 5)) if count >= 5 else 0
                    self.failures[ip] = count, now + delay, now
                    self.failures.move_to_end(ip)
            return accepted, 0
        finally:
            with self.lock:
                self.verifying.remove(ip)
