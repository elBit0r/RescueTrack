"""Persistent web settings and the interactive setup command."""
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from io import BytesIO
from ipaddress import IPv4Address, IPv6Address, ip_address
from pathlib import Path
from shlex import quote
from shutil import which
import json
import os
import subprocess
import sys
from tempfile import NamedTemporaryFile

from .config import Config, data_directory
from .decoder_install import DSD_NEO_VERSION, install_decoder, release_architecture, select_decoder
from .decoder_diagnostics import ANSI_COLOR
from .file_lock import file_lock
from .receiver import probe_devices, probe_rtl_input, rtl_devices
from .session import prepare_session_directory
from .web_auth import HASH_FORMAT, hash_password
from .web_preferences import receiver_preferences, save_preferences
from .web_tls import tls_context


DEFAULT_BIND = ip_address("127.0.0.1")
DEFAULT_PORT = 8080
DEFAULT_USERNAME = "rescuetrack"
PACKAGE_COMMAND = Path("/usr/bin/rescuetrack")
SERVICE = "rescuetrack.service"
SERVICE_UNIT = Path("/usr/lib/systemd/system") / SERVICE
SERVICE_CONFIG = Path("/var/lib/rescuetrack/config.toml")


def valid_password(password):
    return isinstance(password, str) and bool(password) and all(ord(char) >= 32 and ord(char) != 127 for char in password)


def valid_username(username):
    return valid_password(username) and ":" not in username


@dataclass(frozen=True)
class WebSettings:
    bind: IPv4Address | IPv6Address = DEFAULT_BIND
    port: int = DEFAULT_PORT
    password_hash: str | None = field(default=None, repr=False)
    decoder: str | None = None
    username: str = DEFAULT_USERNAME
    legacy_password: bool = False

    @staticmethod
    def path_for(config_path):
        return config_path.resolve().with_suffix(".web.json")

    @classmethod
    def load(cls, config_path):
        path = cls.path_for(config_path)
        try:
            values = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
        if not isinstance(values, dict):
            raise ValueError(f"Configurazione web non valida in {path}.")
        bind = values.get("bind", str(DEFAULT_BIND))
        port = values.get("port", DEFAULT_PORT)
        password = values.get("password")
        password_hash = values.get("password_hash")
        decoder = values.get("decoder")
        # Older profiles with a saved password authenticated as admin.
        default_username = "admin" if password is not None or password_hash is not None else DEFAULT_USERNAME
        username = values.get("username", default_username)
        if (not isinstance(bind, str) or type(port) is not int or not 1 <= port <= 65535
                or not valid_username(username)
                or (password is not None and (not valid_password(password) or password_hash is not None))
                or (password_hash is not None and (not isinstance(password_hash, str)
                                                    or not HASH_FORMAT.fullmatch(password_hash)))
                or (decoder is not None and (not isinstance(decoder, str) or not Path(decoder).is_absolute()))):
            raise ValueError(f"Configurazione web non valida in {path}.")
        if password is not None:
            password_hash = hash_password(password)
        return cls(bind=ip_address(bind), port=port, password_hash=password_hash,
                   decoder=decoder, username=username, legacy_password=password is not None)

    def save(self, config_path):
        path = self.path_for(config_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                values = {"bind": str(self.bind), "port": self.port, "username": self.username,
                          "password_hash": self.password_hash}
                if self.decoder is not None:
                    values["decoder"] = self.decoder
                json.dump(values, stream)
                stream.write("\n")
                stream.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        return path


def prompt_bind(default):
    while True:
        value = input(f"Indirizzo IP di bind (0.0.0.0 per tutte le interfacce IPv4) [{default}]: ").strip()
        try:
            return ip_address(value) if value else default
        except ValueError:
            print("Inserisci un indirizzo IPv4 o IPv6 valido.", file=sys.stderr)


def prompt_port(default):
    while True:
        value = input(f"Porta [{default}]: ").strip()
        if not value:
            return default
        if value.isascii() and value.isdecimal() and len(value) <= 5 and 1 <= int(value) <= 65535:
            return int(value)
        print("Inserisci una porta da 1 a 65535.", file=sys.stderr)


def read_masked_password(prompt):
    try:
        import termios
        import tty
    except ImportError as error:
        raise ValueError("Il terminale non consente di mascherare la password.") from error

    try:
        descriptor = sys.stdin.fileno()
        original = termios.tcgetattr(descriptor)
    except (OSError, termios.error) as error:
        raise ValueError("Il terminale non consente di mascherare la password.") from error

    characters = []
    try:
        tty.setcbreak(descriptor, termios.TCSANOW)
        print(prompt, end="", file=sys.stderr, flush=True)
        while True:
            character = sys.stdin.read(1)
            if character in ("", "\x04"):
                raise EOFError
            if character in ("\n", "\r"):
                return "".join(characters)
            if character in ("\x08", "\x7f"):
                if characters:
                    characters.pop()
                    print("\b \b", end="", file=sys.stderr, flush=True)
            elif character == "\x15":
                print("\b \b" * len(characters), end="", file=sys.stderr, flush=True)
                characters.clear()
            elif valid_password(character):
                characters.append(character)
                print("*", end="", file=sys.stderr, flush=True)
    finally:
        termios.tcsetattr(descriptor, termios.TCSANOW, original)
        print(file=sys.stderr, flush=True)


def prompt_username(default):
    while True:
        username = input(f"Nome utente web [{default}]: ").strip() or default
        if valid_username(username):
            return username
        print("Il nome utente non può contenere due punti o caratteri di controllo.", file=sys.stderr)


def prompt_password(saved, *, required, username=DEFAULT_USERNAME):
    if saved:
        hint = "Invio per mantenerla"
    elif required:
        hint = "obbligatoria per un bind non locale"
    else:
        hint = "Invio per accesso senza password"
    while True:
        password = read_masked_password(f"Password web per {username} ({hint}): ")
        if not password:
            if saved:
                if not required and input("Rimuovere la password salvata? [s/N]: ").strip().casefold() == "s":
                    return None
                return saved
            if not required:
                return None
            print("Inserisci una password per un bind non locale.", file=sys.stderr)
        elif read_masked_password("Conferma password: ") == password:
            return hash_password(password)
        else:
            print("Le password non coincidono.", file=sys.stderr)


def prompt_start_mode():
    while True:
        mode = input("Avvio manuale (m) o automatico con systemd (a) [M/a]: ").strip().lower()
        if mode in ("", "m", "a"):
            return mode or "m"
        print("Inserisci m oppure a.", file=sys.stderr)


def setup(config_path, *, explicit_config):
    if not sys.stdin.isatty():
        raise ValueError("--setup richiede un terminale interattivo.")

    packaged = (not explicit_config and Path(sys.argv[0]).resolve() == PACKAGE_COMMAND
                and SERVICE_UNIT.is_file())
    if not packaged or os.geteuid() != 0:
        if not configure_profile(config_path):
            return 1
        print("Avvia RescueTrack dal terminale senza --setup, mantenendo lo stesso --config.")
        if packaged:
            print("Per configurare l’avvio di sistema, esegui sudo rescuetrack --setup.")
        return 0

    result = subprocess.run(["systemctl", "show", "--property=LoadState,ActiveState", SERVICE],
                            check=True, stdout=subprocess.PIPE, text=True)
    status = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if status.get("LoadState") != "loaded":
        raise ValueError(f"Unità systemd non disponibile: {SERVICE}")
    if status.get("ActiveState") not in {"inactive", "failed"}:
        if input(f"{SERVICE} è in esecuzione. Fermarlo per continuare? [s/N]: ").strip().lower() != "s":
            print("Configurazione annullata. Ferma il servizio prima di riprovare.")
            return 1
        subprocess.run(["systemctl", "stop", SERVICE], check=True)

    result = subprocess.run(["runuser", "-u", "_rescuetrack", "--", str(PACKAGE_COMMAND),
                             "--config", str(SERVICE_CONFIG), "--setup"])
    if result.returncode:
        return result.returncode
    mode = prompt_start_mode()
    if mode == "a":
        subprocess.run(["systemctl", "restart", SERVICE], check=True)
        subprocess.run(["systemctl", "enable", SERVICE], check=True)
        print("Servizio avviato e abilitato all’avvio del sistema.")
    else:
        subprocess.run(["systemctl", "disable", "--now", SERVICE], check=True)
        print(f"Avvio manuale con sudo -u _rescuetrack rescuetrack --config {SERVICE_CONFIG}")
    return 0


def configure_profile(config_path):
    directory = data_directory(config_path) / "sessions"
    prepare_session_directory(directory)
    while True:
        with ExitStack() as stack:
            try:
                stack.enter_context(file_lock(directory / ".session.lock", wait=False))
            except BlockingIOError:
                choice = input("RescueTrack è in esecuzione per questo profilo. "
                               "Fermalo e premi Invio per riprovare, oppure digita q per uscire: ")
                if choice.strip().lower() == "q":
                    return False
            else:
                save_settings(config_path)
                return True


def save_settings(config_path):
    current = WebSettings.load(config_path)
    bind = prompt_bind(current.bind)
    port = prompt_port(current.port)
    username = prompt_username(current.username)
    password_hash = prompt_password(current.password_hash, required=not bind.is_loopback, username=username)
    config = Config.load(config_path) if config_path.exists() else Config.defaults(config_path)
    data = data_directory(config_path)
    decoder, reuse = prompt_decoder(current.decoder, config.decoder, data / "decoder")
    active = decoder or config.decoder
    receiver_path = data / "receiver.json"
    selected = None
    configured = WebSettings.path_for(config_path).is_file() or receiver_path.is_file()
    if which(active) and (not reuse or not configured):
        receiver = receiver_preferences(receiver_path, config)
        selected = prompt_receiver(replace(config, decoder=active, **receiver))
    tls_context(config_path, config, bind)
    settings = WebSettings(bind=bind, port=port, password_hash=password_hash, decoder=decoder, username=username)
    path = settings.save(config_path)
    if selected is not None:
        save_preferences(receiver_path, {**receiver, "rtl_device": selected})
    print(f"Impostazioni web salvate in {path}.")


def prompt_receiver(config):
    while True:
        print("Ricerca dispositivi RTL-SDR…", flush=True)
        devices = {}
        try:
            output = BytesIO()
            probe_devices(config, output, timeout=12)
            devices = rtl_devices(output.getvalue())
        except BlockingIOError:
            print("Ferma l’acquisizione di RescueTrack prima della prova.", file=sys.stderr)
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"Ricerca dei dispositivi non riuscita: {error}", file=sys.stderr)
        else:
            if not devices:
                print("Nessun dispositivo RTL-SDR rilevato.", file=sys.stderr)

        if not devices:
            if input("Collega la chiavetta. Ripeti la ricerca (r) o salta la prova [S]: ").strip().lower() == "r":
                continue
            return None

        for index, label in devices.items():
            print(f"  {index}. {label}")
        default = config.rtl_device if config.rtl_device in devices else next(iter(devices))
        value = input(f"Indice RTL-SDR [{default}], r per ripetere la ricerca, s per saltare: ").strip().lower()
        if value == "s":
            return None
        if value == "r":
            continue
        if not value:
            value = str(default)
        indices = {str(index): index for index in devices}
        if value not in indices:
            print("Scegli un indice dall’elenco.", file=sys.stderr)
            continue

        index = indices[value]
        print(f"Prova di apertura del dispositivo RTL-SDR {index}…", flush=True)
        try:
            opened, log = probe_rtl_input(replace(config, rtl_device=index))
            if opened:
                print(f"Dispositivo RTL-SDR {index} aperto e rilasciato correttamente.")
                return index
            details = [line for line in ANSI_COLOR.sub("", log.decode("utf-8", errors="replace")).splitlines()
                       if line.isprintable() and "\ufffd" not in line]
            if details:
                print("\n".join(details[-16:]), file=sys.stderr)
            if any(indicator in log.lower() for indicator in (
                b"please fix the device permissions", b"libusb_error_access",
                b"usb_open error -3", b"permission denied",
            )):
                explain_usb_permissions()
                continue
        except OSError as error:
            print(error, file=sys.stderr)
        print("Apertura non confermata. Verifica che la chiavetta sia libera e riprova.", file=sys.stderr)


def explain_usb_permissions():
    from pwd import getpwuid

    account = getpwuid(os.geteuid()).pw_name
    print(f"Accesso USB negato per l’account {account}. Su Debian e Raspberry Pi OS, esegui da un account amministratore:",
          file=sys.stderr)
    print("  sudo apt install librtlsdr0", file=sys.stderr)
    print(f"  sudo usermod -aG plugdev {quote(account)}", file=sys.stderr)
    print("  sudo udevadm control --reload-rules", file=sys.stderr)
    print("Scollega e ricollega la chiavetta, quindi riavvia il setup. "
          "Per un profilo personale, esci e accedi di nuovo prima di riprovare.", file=sys.stderr)


def prompt_decoder(saved, configured, directory):
    """Return the decoder override and whether to reuse the receiver settings."""
    can_install = release_architecture() is not None
    active = saved or configured
    available = which(active) is not None
    default = "i" if can_install and not available else "m"
    print(f"Decoder attuale: {active}" + ("" if available else " (non disponibile)"))
    if can_install:
        action = "Scarica e reinstalla" if available else "Scarica e installa"
        print(f"  i. {action} DSD-neo {DSD_NEO_VERSION}")
    print("  l. Usa un eseguibile o un’AppImage locale")
    print("  t. Usa il decoder indicato nel TOML")
    print("  m. Mantieni il decoder e la configurazione del ricevitore")

    while True:
        choice = input(f"Configurazione decoder [{default}]: ").strip().lower() or default
        try:
            if can_install and choice == "i":
                print(f"Download di DSD-neo {DSD_NEO_VERSION} in corso…", flush=True)
                path = install_decoder(directory)
                print(f"DSD-neo installato in {path}.")
                return str(path), False
            if choice == "l":
                return str(select_decoder(input("Nome o percorso del decoder: "), directory)), False
            if choice == "t":
                return None, False
            if choice == "m":
                return saved, available
            print("Seleziona una delle opzioni elencate.", file=sys.stderr)
        except (OSError, ValueError) as error:
            print(f"DSD-neo: {error}", file=sys.stderr)
