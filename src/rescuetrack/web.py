"""Headless operator console with an embedded HTTPS server."""
import csv
import io
import json
import logging
import os
import re
import socket
import ssl
import subprocess
from collections import deque
from dataclasses import asdict, replace
from decimal import InvalidOperation
from hashlib import sha256
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from pathlib import Path
from shutil import copyfileobj, which
from sqlite3 import Error as SQLiteError
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Event, RLock, Thread
from time import monotonic
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, ZipFile

from .capture import capture
from .catalog import Catalog, Channel, Profile, validate_records
from .communications import HEADERS, matches, recipient, values
from .config import Config, RECEIVER_FIELDS, data_directory, initialize_storage, validate_receiver
from .decoder_diagnostics import ANSI_COLOR
from .file_lock import file_lock
from .gpx_reader import read_overlay
from .gpx_writer import export_operator
from .models import Communication
from .receiver import probe_devices
from .recordings import Recording, RecordingJournal, WAV_DIRECTORY
from .records_csv import parse_records, render_records
from .session import ACTIVE_NAME, TrackingSession, prepare_session_directory
from .symbols import SYMBOLS
from .tracking import Operator
from .version import __version__
from .web_access import WebAccess
from .web_auth import WebAuth, hash_password, valid_password
from .web_maps import WebMaps
from .web_preferences import receiver_preferences, save_preferences
from .web_settings import WebSettings
from .web_tls import tls_context
from .web_users import WebUsers, open_users


ROOT = Path(__file__).parent
LOGGER = logging.getLogger(__name__)
CATALOG_CSV = {"channels": "canali.csv", "profiles": "anagrafica-id.csv"}
CATALOG_BODY_LIMIT = 8 * 1024 * 1024
GPX_BODY_LIMIT = 8 * 1024 * 1024
DECODER_OUTPUT_LIMIT = 64 * 1024
SESSION_COOKIE = "__Host-RescueTrack"
SESSION_HEADER = "X-RescueTrack-Session"
ASSETS = {
    "/": (ROOT / "web_assets/index.html", "text/html"),
    "/login": (ROOT / "web_assets/login.html", "text/html"),
    "/login.js": (ROOT / "web_assets/login.js", "text/javascript"),
    "/console.css": (ROOT / "web_assets/console.css", "text/css"),
    "/console.js": (ROOT / "web_assets/console.js", "text/javascript"),
    "/manifest.webmanifest": (ROOT / "web_assets/manifest.webmanifest", "application/manifest+json"),
    "/rescuetrack-192.png": (ROOT / "web_assets/rescuetrack-192.png", "image/png"),
    "/rescuetrack.png": (ROOT / "web_assets/rescuetrack.png", "image/png"),
    "/leaflet.css": (ROOT / "web_assets/leaflet.css", "text/css"),
    "/leaflet.js": (ROOT / "web_assets/leaflet.js", "text/javascript"),
}


def coordinates(point):
    return [float(point.latitude), float(point.longitude)]


def operators_for(events):
    operators = {}
    for event in events:
        operators.setdefault(event.radio_id, Operator()).update(event)
    return operators


class Console:
    def __init__(self, config, session, catalog, maps, preferences_path):
        self.receiver_preferences = preferences_path
        self.configured_frequency = config.frequency_hz
        self.config = replace(config, **receiver_preferences(preferences_path, config))
        self.decoder_log = max(config.raw_dir.glob("capture-*/decoder.log"),
                               key=lambda path: path.parent.stat().st_mtime, default=None)
        self.devices_done = Event()
        self.devices_done.set()
        self.session = session
        self.catalog = catalog
        self.maps = maps
        self.lock = RLock()
        self.switching_session = False
        self.session_id = uuid4().hex
        self.thread = None
        self.closing = False
        self.stop_requested = Event()
        self.state = "stopped"
        self.message = ""
        self.recording = False
        for path in session.capture_paths():
            if path.parent.parent == self.config.raw_dir.resolve():
                for recording in RecordingJournal(path.parent).poll():
                    session.append_recording(recording)
        self.log = deque(((event, uuid4().hex if event.kind == "SMS" else None)
                          for event in session.communications(500)), maxlen=500)
        self.instance = uuid4().hex
        self.revision = 0

    @property
    def checking_devices(self):
        return not self.devices_done.is_set()

    def snapshot(self, revision, filters):
        with self.lock:
            current = f"{self.instance}-{self.revision}"
            records = self.catalog.read()
            profiles = {item["radio_id"]: item for item in records["profiles"]}
            rows, kinds = self.log_rows(filters, profiles)
            audio = self.session.recording_links()
            log_audio = [audio.get(event.communication_id, (None, None)) for _, _, event in rows]
            sms = {sms_id: event.radio_id for event, sms_id in self.log if sms_id}
            frequency = self.config.frequency_hz
            if self.thread is None and records["default_frequency"] is not None:
                frequency = records["default_frequency"]
            result = {
                "state": self.state,
                "unsavedSession": self.session.has_unsaved_changes(),
                "sessionId": self.session_id,
                "message": self.message,
                "frequency": frequency,
                "log": [row for row, _, _ in rows],
                "logSmsIds": [sms_id for _, sms_id, _ in rows],
                "logAudioIds": [identifier for identifier, _ in log_audio],
                "logAudioDurationsMs": [duration for _, duration in log_audio],
                "recording": self.recording,
                "sms": sms,
                "kinds": kinds,
                "revision": current,
                "catalog": records,
                "catalogRevisions": {key: self.catalog.revision(records, key) for key in CATALOG_CSV},
                "mapJob": self.maps.status(),
                "providers": self.maps.providers(),
                "checkingDevices": self.checking_devices,
            }
            if revision != current:
                operators = operators_for(self.session.events())
                activity = self.session.radio_activity()
                for radio in activity:
                    operators.setdefault(radio, Operator())
                result["radios"] = [
                    {
                        "id": radio,
                        "name": profiles.get(radio, {}).get("name", f"Radio {radio}"),
                        "color": profiles.get(radio, {}).get("color", ""),
                        "icon": profiles.get(radio, {}).get("icon", "Radio"),
                        "notes": profiles.get(radio, {}).get("notes", ""),
                        "latestTime": operator.track[-1].track_time.isoformat() if operator.track else None,
                        "activityTime": activity.get(radio),
                        "track": [coordinates(point) for point in operator.track],
                        "waypoints": [
                            {
                                "position": coordinates(point),
                                "time": point.track_time.isoformat(),
                                "origin": "sms" if point.sms_text else "ptt" if point.embedded_gps else "data",
                            }
                            for point in sorted(operator.waypoints, key=lambda point: point.track_time, reverse=True)
                        ],
                    }
                    for radio, operator in operators.items()
                    if operator.track or radio in activity
                ]
        return result

    def log_rows(self, filters, profiles):
        rows = []
        for event, sms_id in reversed(self.log):
            profile = profiles.get(event.radio_id)
            name = (profile["name"] if profile else Profile(event.radio_id).name) if event.radio_id else ""
            row = values(event, name)
            if matches(row, filters):
                rows.append((row, sms_id, event))
        return rows, sorted({event.kind for event, _ in self.log})

    def export_log(self, filters):
        with self.lock:
            profiles = {item["radio_id"]: item for item in self.catalog.read()["profiles"]}
            rows, _ = self.log_rows(filters, profiles)
        with io.StringIO(newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("Tipo", *HEADERS[1:]))
            writer.writerows(row for row, _, _ in rows)
            return stream.getvalue().encode("utf-8-sig")

    def export_gpx(self, radio, destination):
        with self.lock:
            operator = operators_for(event for event in self.session.events() if event.radio_id == radio).get(radio)
            profiles = self.catalog.read()["profiles"]
        if operator is None:
            raise FileNotFoundError("Nessuna traccia per questa radio.")
        name = next((profile["name"] for profile in profiles if profile["radio_id"] == radio), f"Radio {radio}")
        export_operator(destination, name, operator.track, operator.waypoints)

    def store_records(self, key, payload):
        records = validate_records(key, payload.get("records"))
        with self.lock:
            self.catalog.store(key, records, previous=payload.get("previous"),
                               default_frequency=payload.get("default_frequency", ...),
                               auto_listen=payload.get("auto_listen", ...))
            self.revision += 1

    def audio_path(self, identifier):
        return self.recording_file(self.session.recording_path(identifier))

    def recording_file(self, path):
        if (path.parent.name != WAV_DIRECTORY or path.parent.parent.parent != self.config.raw_dir.resolve()
                or path.resolve() != path or not path.is_file()):
            raise FileNotFoundError
        return path

    def export_session(self, destination):
        with self.lock:
            points, messages, recordings = self.session.export_contents()
            names = {profile["radio_id"]: profile["name"] for profile in self.catalog.read()["profiles"]}
        with TemporaryDirectory(dir=destination.parent) as directory, ZipFile(destination, "w", ZIP_DEFLATED) as archive:
            links = {}
            rows = []
            for index, (filename, started, communication) in enumerate(recordings, 1):
                try:
                    source = self.recording_file(Path(filename)).open("rb")
                except FileNotFoundError:
                    continue
                stamp = started[:19].replace("-", "").replace(":", "")
                entry = f"audio/{index:08d}_{stamp}Z.wav"
                with source, archive.open(entry, "w", force_zip64=True) as target:
                    copyfileobj(source, target)
                if communication is not None:
                    links[communication] = entry
                else:
                    rows.append((started, "Audio", "", "", "", "", "", "", "Chiamata non associata", entry))
            for radio, operator in sorted(operators_for(points).items()):
                gpx = Path(directory) / f"radio-{radio}.gpx"
                export_operator(gpx, names.get(radio, f"Radio {radio}"), operator.track, operator.waypoints)
                archive.write(gpx, f"gpx/{gpx.name}")
            for event in [*messages, *(point for point in points if point.kind == "GPS")]:
                latitude, longitude = event.coordinates or ("", "")
                rows.append((event.received_at_utc.isoformat() if event.received_at_utc else "",
                             event.kind, event.radio_id, names.get(event.radio_id, ""), recipient(event),
                             event.slot, latitude, longitude, event.data, links.get(event.communication_id, "")))
            with io.StringIO(newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(("Ricezione (UTC)", "Tipo", "ID radio", "Operatore", "Destinatario",
                                 "Slot", "Latitudine", "Longitudine", "Dati", "Audio"))
                writer.writerows(sorted(rows, key=lambda row: row[0]))
                archive.writestr("comunicazioni.csv", stream.getvalue().encode("utf-8-sig"))

    def check_session_change(self, expected):
        if self.switching_session or self.closing:
            raise ValueError("Cambio di sessione o chiusura della console già in corso.")
        if expected is not None and expected != self.session_id:
            raise ValueError("La sessione attiva è cambiata. Riapri il comando dal menu.")

    def change_session(self, *, discard=False, destination=None, expected=None):
        with self.lock:
            self.check_session_change(expected)
            self.switching_session = True
            resume = self.thread is not None and not self.stop_requested.is_set()
            thread = self.stop()
            frequency = self.config.frequency_hz
        try:
            if thread is not None:
                thread.join()
            if destination is not None:
                self.export_session(destination)
            with self.lock:
                if self.closing:
                    raise ValueError("Chiusura della console in corso.")
                if not discard and self.session.has_unsaved_changes():
                    self.session.preserve()
                self.session.replace([])
                self.recording = False
                self.log.clear()
                self.session_id = uuid4().hex
                self.revision += 1
        finally:
            self.resume_receiver(resume, frequency)
        with self.lock:
            if self.state != "error":
                self.message = "Nuova sessione"

    def set_recording(self, enabled, expected):
        if type(enabled) is not bool:
            raise ValueError("Impostazione della registrazione non valida.")
        with self.lock:
            self.check_session_change(expected)
            if self.recording == enabled:
                return
            self.switching_session = True
            resume = self.thread is not None and not self.stop_requested.is_set()
            thread = self.stop()
            frequency = self.config.frequency_hz
        try:
            if thread is not None:
                thread.join()
            with self.lock:
                self.recording = enabled
        finally:
            self.resume_receiver(resume, frequency)

    def resume_receiver(self, resume, frequency):
        with self.lock:
            self.switching_session = False
            if resume and not self.closing:
                try:
                    self.start(frequency)
                except (ValueError, RuntimeError) as error:
                    self.state = "error"
                    self.message = str(error)

    def receiver_status(self):
        with self.lock:
            settings = {key: getattr(self.config, key) for key in RECEIVER_FIELDS}
            decoder = self.config.decoder
        return {"settings": settings, "decoder": decoder, "available": which(decoder) is not None}

    def health(self):
        with self.lock:
            healthy = not (self.closing or self.state in {"starting", "retrying", "error", "stopping"})
            return {"ok": healthy, "receiver": self.state}, 200 if healthy else 503

    def store_receiver(self, payload):
        settings = validate_receiver(payload)
        with self.lock:
            if self.thread is not None or self.switching_session or self.checking_devices or self.closing:
                raise ValueError("Ferma il ricevitore e attendi la fine della diagnostica.")
            save_preferences(self.receiver_preferences, settings)
            self.config = replace(self.config, **settings)

    def list_devices(self):
        with self.lock:
            if self.thread is not None or self.switching_session or self.checking_devices or self.closing:
                raise ValueError("Ferma il ricevitore e attendi la fine della diagnostica.")
            self.devices_done.clear()
            config = self.config
        try:
            with TemporaryFile() as output:
                code = probe_devices(config, output, timeout=12)
                return {"code": code, "output": self.decoder_output(output)}
        except subprocess.TimeoutExpired as error:
            raise ValueError("Il decoder non ha completato la diagnostica entro 12 secondi.") from error
        except BlockingIOError as error:
            raise ValueError("Acquisizione già attiva per questa cartella raw.") from error
        finally:
            self.devices_done.set()

    @staticmethod
    def decoder_output(stream):
        size = stream.seek(0, os.SEEK_END)
        stream.seek(max(0, size - DECODER_OUTPUT_LIMIT))
        data = stream.read(min(size, DECODER_OUTPUT_LIMIT))
        return ANSI_COLOR.sub("", data.decode("utf-8", errors="replace"))

    def read_decoder_log(self):
        with self.lock:
            path = self.decoder_log
        if path is None:
            return {"name": None, "output": ""}
        try:
            with path.open("rb") as stream:
                return {"name": path.parent.name, "output": self.decoder_output(stream)}
        except FileNotFoundError:
            return {"name": None, "output": ""}

    def start_if_configured(self):
        records = self.catalog.read()
        if records["auto_listen"] is not True:
            return
        frequency = records["default_frequency"] or self.configured_frequency
        try:
            self.start(frequency)
        except ValueError as error:
            self.state = "error"
            self.message = f"Avvio automatico del ricevitore: {error}"

    def start(self, frequency):
        with self.lock:
            if self.closing:
                raise ValueError("Chiusura della console in corso.")
            if self.thread is not None or self.switching_session:
                raise ValueError("Acquisizione o cambio sessione già in corso.")
            if self.checking_devices:
                raise ValueError("Attendi la fine della diagnostica.")
            if type(frequency) is not int or not 1 <= frequency <= 2**32 - 1:
                raise ValueError("Inserire una frequenza valida in Hz.")
            self.config = replace(self.config, frequency_hz=frequency)
            self.stop_requested.clear()
            self.state = "starting"
            self.message = ""
            self.thread = Thread(target=self.receive, args=(self.config, self.recording))
            self.thread.start()

    def stop(self, *, closing=False):
        with self.lock:
            if closing:
                self.closing = True
            thread = self.thread
            if thread is not None:
                self.state = "stopping"
                self.stop_requested.set()
            return thread

    def receive(self, config, recording):
        try:
            capture(config, self.session, stop=self.stop_requested,
                    notify=self.notify, on_recovered=self.recovered, recording=recording)
        finally:
            with self.lock:
                if self.state != "error":
                    self.state = "stopped"
                    self.message = ""
                self.thread = None

    def recovered(self, event):
        with self.lock:
            self.revision += 1

    def notify(self, event):
        with self.lock:
            if isinstance(event, Communication):
                evicted_sms = len(self.log) == self.log.maxlen and self.log[0][1]
                sms_id = uuid4().hex if event.kind == "SMS" else None
                if event.kind in ("SMS", "Voce"):
                    identifier = self.session.append_communication(event)
                    event = replace(event, communication_id=identifier)
                self.log.append((event, sms_id))
                if event.position or event.kind in ("SMS", "Voce") or evicted_sms:
                    self.revision += 1
            elif isinstance(event, Recording):
                if self.session.append_recording(event):
                    self.revision += 1
            elif event.state in {"tracking_reconciled", "retention_applied"}:
                self.revision += 1
            elif event.state == "decoder_log":
                self.decoder_log = Path(event.message)
            elif not self.stop_requested.is_set():
                if event.state in {"starting", "retrying", "error", "active"}:
                    self.state = event.state
                    self.message = "" if event.state == "active" else event.message
                elif event.message:
                    self.message = event.message


class Server(ThreadingHTTPServer):
    def __init__(self, address, console, auth, context, hostname, access, *, users=None):
        ip, port = address
        if ip.version == 6:
            self.address_family = socket.AF_INET6
        self.bind_ip = ip
        self.console = console
        self.auth = auth
        self.users = users
        self.context = context
        self.hostname = hostname
        self.access = access
        self.notify_socket = os.environ.get("NOTIFY_SOCKET")
        if self.notify_socket and self.notify_socket.startswith("@"):
            self.notify_socket = "\0" + self.notify_socket[1:]
        self.watchdog_interval = 0
        self.watchdog_at = 0
        if self.notify_socket:
            try:
                watchdog_pid = int(os.environ.get("WATCHDOG_PID", os.getpid()))
                watchdog_usec = int(os.environ.get("WATCHDOG_USEC", "0"))
                if watchdog_pid == os.getpid() and watchdog_usec > 0:
                    self.watchdog_interval = watchdog_usec / 2_000_000
            except (ValueError, OverflowError):
                LOGGER.warning("Configurazione del watchdog systemd non valida.")
        super().__init__((str(ip), port), Handler)

    def notify_systemd(self, message):
        if self.notify_socket:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notifier:
                    notifier.setblocking(False)
                    notifier.sendto(message, self.notify_socket)
            except OSError as error:
                LOGGER.warning("Notifica systemd non inviata: %s", error)

    def service_actions(self):
        # A heartbeat from the serving loop stops if the loop stalls.
        now = monotonic()
        if self.watchdog_interval and now >= self.watchdog_at:
            self.notify_systemd(b"WATCHDOG=1")
            self.watchdog_at = now + self.watchdog_interval

    def finish_request(self, request, client_address):
        request.settimeout(10)
        with self.context.wrap_socket(request, server_side=True, do_handshake_on_connect=False) as connection:
            try:
                connection.do_handshake()
            except (ssl.SSLError, ConnectionError, TimeoutError):
                return
            super().finish_request(connection, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def headers_for(self, size, content_type, status, *, authenticate=False, filename=None, byte_range=None,
                    retry_after=0, cookie=None, location=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: http: https:; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if byte_range is not None:
            self.send_header("Accept-Ranges", "bytes")
            if byte_range:
                self.send_header("Content-Range", byte_range)
        if authenticate:
            self.send_header("WWW-Authenticate", 'Basic realm="RescueTrack", charset="UTF-8"')
        if retry_after:
            self.send_header("Retry-After", str(retry_after))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        if location is not None:
            self.send_header("Location", location)
        self.end_headers()

    def reply(self, body, content_type, status=200, **options):
        if content_type.startswith("text/") or content_type == "application/json":
            content_type += "; charset=utf-8"
        self.headers_for(len(body), content_type, status, **options)
        self.wfile.write(body)

    def download(self, path, content_type):
        with path.open("rb") as stream:
            self.headers_for(path.stat().st_size, content_type, 200, filename=path.name)
            copyfileobj(stream, self.wfile)

    def play_audio(self, path):
        with path.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            header = self.headers.get("Range")
            if header is None:
                self.headers_for(size, "audio/wav", 200, byte_range="")
                copyfileobj(stream, self.wfile)
                return
            match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", header)
            if match and match[1]:
                start = int(match[1])
                end = min(int(match[2]), size - 1) if match[2] else size - 1
            elif match and match[2]:
                start, end = max(0, size - int(match[2])), size - 1
            else:
                start, end = 0, -1
            if not 0 <= start <= end < size:
                self.headers_for(0, "audio/wav", 416, byte_range=f"bytes */{size}")
                return
            remaining = end - start + 1
            self.headers_for(remaining, "audio/wav", 206, byte_range=f"bytes {start}-{end}/{size}")
            stream.seek(start)
            while remaining:
                block = stream.read(min(remaining, 64 * 1024))
                if not block:
                    break
                self.wfile.write(block)
                remaining -= len(block)

    def json(self, body, status=200, **options):
        self.reply(json.dumps(body, ensure_ascii=False).encode(), "application/json", status, **options)

    def valid_host(self):
        hosts = self.headers.get_all("Host", [])
        try:
            hostname = urlsplit("//" + hosts[0]).hostname if len(hosts) == 1 else None
            if hostname is not None and hostname == self.server.hostname:
                valid_host = True
            elif hostname == "localhost":
                valid_host = self.server.bind_ip.is_loopback
            else:
                host = ip_address(hostname)
                valid_host = self.server.bind_ip == host or (
                    self.server.bind_ip.is_unspecified and host.version == self.server.bind_ip.version
                )
        except ValueError:
            valid_host = False
        if not valid_host:
            self.json({"error": "Host non valido."}, 400)
            return False
        return True

    def session_token(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        token = cookie.get(SESSION_COOKIE)
        return token.value if token else None

    def session_cookie(self, token):
        cookie = f"{SESSION_COOKIE}={token or ''}; Path=/; Secure; HttpOnly; SameSite=Strict"
        return cookie if token else cookie + "; Max-Age=0"

    def session_binding(self, token):
        # The page gets a fingerprint, never the secret in the HttpOnly cookie.
        return sha256(token.encode()).hexdigest() if token else "local"

    def check_session_binding(self, token, *, required=False):
        binding = self.headers.get(SESSION_HEADER)
        if (required or binding is not None) and binding != self.session_binding(token):
            self.json({"error": "La sessione della scheda è cambiata.", "code": "session_changed"}, 409)
            return False
        return True

    def end_session(self, token):
        if token is not None:
            self.server.auth.logout(token)
            self.server.access.end_session(token)

    def auth_unavailable(self):
        LOGGER.exception("Archivio utenti non disponibile")
        self.json({"error": "Archivio utenti non disponibile."}, 503)

    def authorized(self, *, page=False):
        self.username, self.role = None, "user"
        self.auth_session = None
        auth = self.server.auth
        if auth is None:
            return True
        ip = self.client_address[0]
        authorization = self.headers.get("Authorization")
        # A browser with cached Basic credentials must still use the console login.
        browser = page or "Sec-Fetch-Mode" in self.headers or SESSION_HEADER in self.headers
        token = self.session_token()
        try:
            identity = auth.session_identity(token)
            retry_after = 0
            if identity is None and not browser and token is None:
                identity, retry_after = auth.authenticate(ip, authorization)
        except SQLiteError:
            self.auth_unavailable()
            return False
        if identity is not None:
            if not page and not self.check_session_binding(token, required=token is not None and self.command == "POST"):
                return False
            self.username, self.role = identity
            self.auth_session = token
            return True
        if page:
            self.headers_for(0, "text/plain", 303, location="/login")
        elif browser or token is not None:
            self.json({"error": "Autenticazione richiesta."}, 401)
        else:
            if retry_after:
                self.reply(b"Troppi tentativi di autenticazione", "text/plain", 429, retry_after=retry_after)
            else:
                if authorization is not None:
                    LOGGER.warning("Autenticazione web fallita da %s", ip)
                self.reply(b"Autenticazione richiesta", "text/plain", 401, authenticate=True)
        return False

    def require_admin(self):
        if self.role == "admin":
            return True
        self.json({"error": "Operazione riservata agli amministratori."}, 403)
        return False

    def account_permissions(self):
        return {"username": self.username, "role": self.role,
                "manageUsers": self.role == "admin" and self.server.users is not None}

    def do_GET(self):
        if not self.valid_host():
            return
        target = urlsplit(self.path)
        path = target.path
        if path == "/login" and self.server.auth is None:
            self.headers_for(0, "text/plain", 303, location="/")
            return
        if (path == "/" or path not in ASSETS) and not self.authorized(page=path == "/"):
            return
        params = parse_qs(target.query)
        filters = tuple(params.get(key, [""])[0].strip().casefold() for key in ("radio", "name", "kind", "query"))
        console = self.server.console
        try:
            if path in ASSETS:
                asset, content_type = ASSETS[path]
                body = asset.read_bytes()
                if path == "/":
                    body = body.replace(b"{{version}}", escape(__version__).encode("utf-8"))
                    body = body.replace(b"{{session_binding}}", self.session_binding(self.auth_session).encode("ascii"))
                self.reply(body, content_type)
            elif path == "/healthz":
                body, status = console.health()
                self.json(body, status)
            elif path == "/api/bootstrap":
                self.json({"providers": console.maps.providers(), "logHeaders": ("Tipo", *HEADERS[1:]),
                           "icons": SYMBOLS, "configuredFrequency": console.configured_frequency,
                           **self.account_permissions()})
            elif path == "/api/users":
                if self.require_admin():
                    if self.server.users is None:
                        self.json({"error": "Configura gli account con --setup."}, 404)
                    else:
                        self.json({"users": self.server.users.list(), "username": self.username})
            elif path == "/api/receiver":
                self.json(console.receiver_status())
            elif path == "/api/decoder/log":
                self.json(console.read_decoder_log())
            elif path == "/api/maps/providers":
                self.json(console.maps.settings())
            elif path == "/api/state":
                state = console.snapshot(params.get("revision", [""])[0], filters)
                try:
                    client = UUID(self.headers.get("X-RescueTrack-Client", ""))
                except ValueError:
                    client = None
                state.update(self.server.access.presence(
                    client, self.client_address[0], params.get("online") == ["1"], self.username,
                    session=self.auth_session))
                state.update(self.account_permissions())
                self.json(state)
            elif path == "/api/accesses":
                before = int(params.get("before", [str(2**63 - 1)])[0])
                if not 0 < before < 2**63:
                    raise ValueError("Pagina del registro accessi non valida.")
                self.json(self.server.access.history(before))
            elif path == "/export/log.csv":
                self.reply(console.export_log(filters), "text/csv", filename="comunicazioni.csv")
            elif re.fullmatch(r"/api/recordings/[0-9a-f]{32}", path):
                try:
                    self.play_audio(console.audio_path(path.rsplit("/", 1)[1]))
                except (BrokenPipeError, ConnectionResetError):
                    pass
            elif path == "/export/session.zip":
                with TemporaryDirectory() as directory:
                    destination = Path(directory) / "sessione.zip"
                    console.export_session(destination)
                    self.download(destination, "application/zip")
            elif path.startswith("/export/gpx/"):
                radio = path.removeprefix("/export/gpx/")
                if not radio.isascii() or not radio.isdecimal() or len(radio) > 8:
                    raise FileNotFoundError
                with TemporaryDirectory() as directory:
                    destination = Path(directory) / f"operatore_{radio}.gpx"
                    console.export_gpx(int(radio), destination)
                    self.download(destination, "application/gpx+xml")
            elif path.startswith("/tiles/") and path.count("/") == 5:
                body, mime = console.maps.tile(*path.removeprefix("/tiles/").split("/"))
                self.reply(body, mime)
            else:
                raise FileNotFoundError
        except FileNotFoundError:
            self.json({"error": "Risorsa non trovata."}, 404)
        except (OSError, SQLiteError, ValueError, InvalidOperation) as error:
            self.json({"error": str(error)}, 400)

    def body_size(self, limit, content_type):
        size = int(self.headers.get("Content-Length", "0"))
        if (not 0 < size <= limit or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != content_type):
            raise ValueError("Formato o dimensione della richiesta non validi.")
        return size

    def json_body(self, limit):
        payload = json.loads(self.rfile.read(self.body_size(limit, "application/json")))
        if not isinstance(payload, dict):
            raise ValueError("Richiesta non valida.")
        return payload

    def change_session(self, console):
        choice = self.headers.get("X-Session-Action")
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "sessione.zip" if choice == "save" else None
            console.change_session(discard=choice == "discard", destination=destination,
                                   expected=self.headers.get("X-Session-Id"))
            if destination is not None:
                self.download(destination, "application/zip")
            else:
                self.json({"ok": True})

    def catalog_csv(self, key, action):
        profiles = key == "profiles"
        if action == "import":
            size = self.body_size(CATALOG_BODY_LIMIT, "application/octet-stream")
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError("Caricamento del CSV incompleto.")
            with io.StringIO(body.decode("utf-8-sig"), newline="") as stream:
                records = parse_records(stream, profiles=profiles)
            self.json({"records": validate_records(key, [asdict(record) for record in records])})
        else:
            payload = self.json_body(CATALOG_BODY_LIMIT)
            entries = validate_records(key, payload.get("records"))
            record_type = Profile if profiles else Channel
            with io.StringIO(newline="") as stream:
                render_records(stream, (record_type(**entry) for entry in entries), profiles=profiles)
                data = stream.getvalue().encode("utf-8-sig")
            self.reply(data, "text/csv", filename=CATALOG_CSV[key])

    def login(self):
        auth = self.server.auth
        if auth is None:
            self.json({"error": "Il profilo usa l’accesso locale."}, 400)
            return
        payload = self.json_body(64 * 1024)
        ip = self.client_address[0]
        try:
            token, retry_after = auth.login(ip, payload.get("username"), payload.get("password"))
        except SQLiteError:
            self.auth_unavailable()
            return
        if retry_after:
            self.json({"error": "Troppi tentativi. Riprova tra qualche secondo."}, 429, retry_after=retry_after)
        elif token is None:
            LOGGER.warning("Autenticazione web fallita da %s", ip)
            self.json({"error": "Nome utente o password non validi."}, 401)
        else:
            self.end_session(self.session_token())
            self.json({"ok": True}, cookie=self.session_cookie(token))

    def do_POST(self):
        if not self.valid_host():
            return
        # A browser must preflight cross-origin requests that use this header.
        if self.headers.get("X-RescueTrack") != "1":
            self.json({"error": "Richiesta non autorizzata."}, 403)
            return
        try:
            if self.path == "/api/login":
                self.login()
                return
            if self.path == "/api/logout":
                if self.server.auth is not None:
                    token = self.session_token()
                    if token is not None and not self.check_session_binding(token, required=True):
                        return
                    self.end_session(token)
                self.json({"ok": True}, cookie=self.session_cookie(None))
                return
            if not self.authorized():
                return
            console = self.server.console
            route = self.path.split("/")
            if (len(route) == 4 and route[1] == "api" and route[2] in CATALOG_CSV
                    and route[3] in {"import", "export"}):
                if route[3] == "import" and not self.require_admin():
                    return
                self.catalog_csv(route[2], route[3])
                return
            if len(route) == 4 and route[1:3] == ["api", "users"] and route[3] in {"add", "delete", "role", "passwd"}:
                if not self.require_admin():
                    return
                if self.server.users is None:
                    self.json({"error": "Configura gli account con --setup."}, 404)
                    return
                payload = self.json_body(8192)
                self.server.users.change(route[3], payload.get("username"), role=payload.get("role"),
                                         password=payload.get("password"), actor=self.username)
            elif self.path == "/api/start":
                console.start(self.json_body(1024).get("frequency"))
            elif self.path == "/api/stop":
                console.stop()
            elif self.path in {"/api/channels", "/api/profiles"}:
                if not self.require_admin():
                    return
                console.store_records(self.path.removeprefix("/api/"), self.json_body(CATALOG_BODY_LIMIT))
            elif self.path == "/api/session/new":
                self.json_body(1024)
                self.change_session(console)
                return
            elif self.path == "/api/recording":
                console.set_recording(self.json_body(1024).get("enabled"), self.headers.get("X-Session-Id"))
            elif self.path == "/api/receiver":
                console.store_receiver(self.json_body(1024))
            elif self.path == "/api/decoder/devices":
                self.json(console.list_devices())
                return
            elif self.path == "/api/maps/providers":
                payload = self.json_body(512 * 1024)
                console.maps.store(payload.get("records"), payload.get("previous"))
            elif self.path == "/api/maps/gpx":
                size = self.body_size(GPX_BODY_LIMIT, "application/octet-stream")
                body = self.rfile.read(size)
                if len(body) != size:
                    raise ValueError("Caricamento del GPX incompleto.")
                try:
                    segments, waypoints = read_overlay(io.BytesIO(body))
                except ParseError as error:
                    raise ValueError(f"GPX non valido: {error}") from error
                self.json({"segments": segments, "waypoints": waypoints})
                return
            elif self.path == "/api/maps/download":
                console.maps.start(self.json_body(1024))
            elif self.path == "/api/maps/cancel":
                console.maps.cancel()
            else:
                self.json({"error": "Comando non trovato."}, 404)
                return
        except PermissionError as error:
            self.json({"error": str(error)}, 403)
            return
        except (ValueError, OSError, SQLiteError, InvalidOperation, TypeError) as error:
            self.json({"error": str(error)}, 400)
            return
        self.json({"ok": True})


def run(config_path, bind, port, password_file):
    from signal import SIGTERM, signal

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    data = data_directory(config_path)
    directory = data / "sessions"
    prepare_session_directory(directory)
    with file_lock(directory / ".session.lock", wait=False):
        settings = WebSettings.load(config_path)
        bind = bind if bind is not None else settings.bind
        port = port if port is not None else settings.port
        users = None
        if password_file is not None:
            if settings.managed_users or WebUsers.for_profile(config_path).path.exists():
                raise ValueError("--password-file è disponibile solo per i profili senza archivio utenti.")
            password = password_file.read_text(encoding="utf-8").rstrip("\r\n")
            if not valid_password(password):
                raise ValueError("Il file della password deve contenere una password.")
            auth = WebAuth(settings.username, hash_password(password))
            del password
            if settings.legacy_password:
                settings.save(config_path)
        else:
            users = open_users(config_path, settings)
            auth = WebAuth(lookup=users.credentials) if users is not None else None
            if users is not None and (not settings.managed_users or settings.password_hash is not None):
                replace(settings, password_hash=None, legacy_password=False, managed_users=True).save(config_path)
        if not bind.is_loopback and auth is None:
            raise ValueError("Per un indirizzo non locale configura la password con --setup o --password-file.")

        initialize_storage(config_path)
        config = Config.load(config_path) if config_path.exists() else Config.defaults(config_path)
        if settings.decoder is not None:
            config = replace(config, decoder=settings.decoder)
        context = tls_context(config_path, config, bind)
        maps = WebMaps(data / "maps", config)
        console = Console(config, TrackingSession(directory / ACTIVE_NAME), Catalog(config_path, config),
                          maps, data / "receiver.json")
        access = WebAccess(data / "web-access.sqlite3", session_active=auth.session_active if auth else None)
        with Server((bind, port), console, auth, context, config.web_hostname, access, users=users) as server:
            def interrupt(signum, frame):
                raise KeyboardInterrupt

            previous = signal(SIGTERM, interrupt)
            try:
                console.start_if_configured()
                host = config.web_hostname or (f"[{bind}]" if bind.version == 6 else str(bind))
                LOGGER.info("RescueTrack Web · https://%s:%d", host, server.server_port)
                server.notify_systemd(b"READY=1")
                server.serve_forever(poll_interval=min(0.5, (server.watchdog_interval or 1) / 2))
            finally:
                signal(SIGTERM, previous)
                map_worker = maps.cancel(closing=True)
                worker = console.stop(closing=True)
                console.devices_done.wait()
                if worker is not None:
                    worker.join()
                if map_worker is not None:
                    map_worker.join()
    return 0
