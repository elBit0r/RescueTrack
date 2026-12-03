import argparse
import logging
from pathlib import Path
import subprocess
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Config, default_config_path, initialize_storage
from .decoder_adapter import DsdNeoAdapter, decoder_command
from .receiver import import_log
from .version import __version__


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Console operativa RescueTrack. Senza comandi apre l’interfaccia grafica.",
    )
    parser.add_argument("--version", action="version", version=f"RescueTrack {__version__}")
    parser.add_argument("--config", type=Path, default=default_config_path(), help="File TOML alternativo")
    commands = parser.add_subparsers(dest="action", metavar="[COMANDO]")
    commands.add_parser("devices", help="Elenca le chiavette tramite DSD-neo")
    conversion = commands.add_parser("import-log", help="Importa un log DSD-neo -L")
    conversion.add_argument("log", type=Path)
    conversion.add_argument("--timezone", default="UTC", help="Fuso IANA del log, es. Europe/Rome")
    conversion.add_argument("--output", type=Path, help="Cartella GPX alternativa")
    args = parser.parse_args()
    path = args.config.expanduser().absolute()
    if args.action is None:
        from .gui.__main__ import run

        return run(path)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if args.action == "devices":
            from .gui.settings import Preferences

            decoder = Preferences(path).config().decoder
            return subprocess.run(decoder_command(decoder, "--rtl-list"), check=False).returncode

        output = args.output
        if output is None:
            initialize_storage(path)
            output = Config.load(path).gpx_dir
        import_log(args.log, DsdNeoAdapter(ZoneInfo(args.timezone)), output)
    except (OSError, ValueError, TypeError, ZoneInfoNotFoundError, ParseError) as error:
        logging.error("%s", error)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
