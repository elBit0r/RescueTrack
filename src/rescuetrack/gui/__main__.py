from decimal import InvalidOperation
from pathlib import Path
from sqlite3 import Error as SQLiteError
import sys

from PyQt6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

from ..config import data_directory, initialize_storage
from ..file_lock import file_lock
from ..session import ACTIVE_NAME, TrackingSession, prepare_session_directory
from ..version import __version__

from .offline_maps import register_tile_scheme
from .window import MainWindow


def run(config_path: Path) -> int:
    QLocale.setDefault(QLocale("it_IT"))
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    register_tile_scheme()
    app = QApplication([sys.argv[0]])
    translator = QTranslator(app)
    if translator.load("qtbase_it", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app.setApplicationName("RescueTrack")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("rescuetrack.png"))))
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    directory = data_directory(config_path) / "sessions"
    try:
        initialize_storage(config_path)
        prepare_session_directory(directory)
        with file_lock(directory / ".session.lock", wait=False):
            window = MainWindow(config_path, TrackingSession(directory / ACTIVE_NAME))
            window.show()
            return app.exec()
    except BlockingIOError:
        QMessageBox.warning(None, "Sessione di tracciamento", "La sessione è già aperta in un’altra console.")
    except (OSError, SQLiteError, ValueError, TypeError, InvalidOperation) as error:
        QMessageBox.critical(None, "Sessione di tracciamento", str(error))
    return 1


if __name__ == "__main__":
    from ..__main__ import main

    raise SystemExit(main())
