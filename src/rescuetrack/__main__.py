import argparse
from dataclasses import replace
from ipaddress import ip_address
import logging
from pathlib import Path
from sqlite3 import Error as SQLiteError
import subprocess
import sys
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Config, default_config_path, initialize_storage
from .decoder_adapter import DsdNeoAdapter
from .receiver import import_log, probe_devices
from .version import __version__


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Console operativa RescueTrack. Senza comandi avvia il server web.",
    )
    parser.add_argument("--version", action="version", version=f"RescueTrack {__version__}")
    parser.add_argument("--config", type=Path, help="File TOML alternativo")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--web", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--setup", "--web-setup", dest="setup", action="store_true",
                      help="Configura bind, porta, credenziali web, HTTPS, decoder e modalità di avvio")
    parser.add_argument("--bind", type=ip_address, help="Indirizzo IP del server web (default 127.0.0.1)")
    parser.add_argument("--port", type=int, help="Porta del server web (default 8080)")
    parser.add_argument("--password-file", type=Path, help="File con la password dell’utente web")
    commands = parser.add_subparsers(dest="action", metavar="[COMANDO]")
    commands.add_parser("devices", help="Elenca le chiavette tramite DSD-neo")
    users = commands.add_parser("users", help="Gestisce gli account web del profilo")
    user_commands = users.add_subparsers(dest="user_action", required=True)
    user_commands.add_parser("list", help="Elenca utenti e ruoli")
    for action, help_text in (
        ("add", "Crea un account"),
        ("delete", "Elimina un account"),
        ("passwd", "Cambia la password"),
        ("role", "Cambia il ruolo"),
    ):
        operation = user_commands.add_parser(action, help=help_text)
        operation.add_argument("username")
        if action in ("add", "role"):
            operation.add_argument("--role", choices=("admin", "user"), required=True)
    conversion = commands.add_parser("import-log", help="Importa un log DSD-neo -L")
    conversion.add_argument("log", type=Path)
    conversion.add_argument("--timezone", default="UTC", help="Fuso IANA del log, es. Europe/Rome")
    conversion.add_argument("--output", type=Path, help="Cartella GPX alternativa")
    args = parser.parse_args()
    path = (args.config or default_config_path()).expanduser().absolute()
    web_options = any(option is not None for option in (args.bind, args.port, args.password_file))
    if args.action is not None and (args.web or args.setup or web_options):
        parser.error("Le opzioni web sono disponibili nell’avvio della console.")
    if args.setup:
        if web_options:
            parser.error("--setup richiede i valori durante la configurazione interattiva.")
        from .web_settings import setup

        try:
            return setup(path, explicit_config=args.config is not None)
        except (EOFError, KeyboardInterrupt):
            parser.exit(130, "\nConfigurazione web annullata.\n")
        except (OSError, SQLiteError, ValueError, subprocess.CalledProcessError) as error:
            parser.exit(1, f"RescueTrack Web: {error}\n")
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port deve essere compreso tra 1 e 65535.")

    if args.action is None:
        from .web import run

        try:
            password_file = args.password_file.expanduser() if args.password_file else None
            return run(path, args.bind, args.port, password_file)
        except BlockingIOError:
            parser.exit(1, "La sessione è già aperta in un’altra console.\n")
        except (OSError, SQLiteError, TypeError, ValueError) as error:
            parser.exit(1, f"RescueTrack Web: {error}\n")
        except KeyboardInterrupt:
            return 130

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if args.action == "users":
            from .web_settings import prompt_new_password
            from .web_users import WebUsers

            accounts = WebUsers.for_profile(path)
            if not accounts.path.is_file():
                raise ValueError("Archivio utenti non disponibile. Configura il profilo con --setup.")
            if args.user_action == "list":
                for account in accounts.list():
                    print(f"{account['username']}\t{account['role']}")
            else:
                password = prompt_new_password(args.username) if args.user_action in ("add", "passwd") else None
                accounts.change(args.user_action, args.username, role=getattr(args, "role", None), password=password)
            return 0
        if args.action == "devices":
            from .config import data_directory
            from .web_preferences import receiver_preferences
            from .web_settings import WebSettings

            config = Config.load(path) if path.exists() else Config.defaults(path)
            decoder = WebSettings.load(path).decoder or config.decoder
            receiver = receiver_preferences(data_directory(path) / "receiver.json", config)
            return probe_devices(replace(config, decoder=decoder, **receiver), sys.stdout.buffer, timeout=12)

        output = args.output
        if output is None:
            initialize_storage(path)
            config = Config.load(path) if path.exists() else Config.defaults(path)
            output = config.gpx_dir
        import_log(args.log, DsdNeoAdapter(ZoneInfo(args.timezone)), output)
    except (OSError, SQLiteError, ValueError, TypeError, ZoneInfoNotFoundError, ParseError,
            subprocess.TimeoutExpired) as error:
        logging.error("%s", error)
        return 1
    except (EOFError, KeyboardInterrupt):
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
