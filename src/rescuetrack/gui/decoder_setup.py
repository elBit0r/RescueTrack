from shutil import which
from threading import Event

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from ..decoder_install import (
    DSD_NEO_VERSION, decoder_directory, install_decoder, release_architecture, select_decoder,
)


class InstallWorker(QThread):
    progress = pyqtSignal(int)

    def __init__(self, parent):
        super().__init__(parent)
        self.cancelled = Event()
        self.path = None
        self.error = ""

    def run(self):
        try:
            self.path = install_decoder(decoder_directory(), self.cancelled, self.progress.emit)
        except (OSError, ValueError) as error:
            self.error = str(error)


class DecoderSetupDialog(QDialog):
    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle("Configura DSD-neo")
        self.decoder = None
        self.worker = None
        layout = QVBoxLayout(self)
        if not which(current):
            introduction = QLabel(
                "Per avviare la ricezione con la chiavetta RTL-SDR, installa DSD-neo "
                "oppure scegli un decoder già disponibile."
            )
            introduction.setWordWrap(True)
            layout.addWidget(introduction)
        self.install = QPushButton(f"Installa DSD-neo {DSD_NEO_VERSION} (consigliato)")
        self.install.setEnabled(release_architecture() is not None)
        self.install.clicked.connect(self.download)
        layout.addWidget(self.install)
        supported = self.install.isEnabled()
        text = ("Serve Internet per il download iniziale. Il decoder viene salvato nella cartella personale."
                if supported else "Download automatico disponibile su Linux x86_64 e ARM64.")
        help_label = QLabel(text)
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        layout.addWidget(QLabel("Usa un decoder già installato o un file locale"))
        row = QHBoxLayout()
        self.path = QLineEdit(current)
        self.path.setAccessibleName("Percorso di DSD-neo")
        row.addWidget(self.path)
        self.browse = QPushButton("Sfoglia…")
        self.browse.clicked.connect(self.pick_file)
        row.addWidget(self.browse)
        self.use = QPushButton("Usa questo decoder")
        self.use.clicked.connect(self.use_local)
        row.addWidget(self.use)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.cancel = QPushButton("Annulla")
        self.cancel.clicked.connect(self.reject)
        layout.addWidget(self.cancel)
        self.resize(590, self.sizeHint().height())

    def pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Seleziona l’eseguibile o l’AppImage di DSD-neo")
        if path:
            self.path.setText(path)

    def use_local(self):
        try:
            self.decoder = str(select_decoder(self.path.text(), decoder_directory()))
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return
        self.accept()

    def download(self):
        self.worker = InstallWorker(self)
        self.worker.progress.connect(self.show_progress)
        self.worker.finished.connect(self.download_finished)
        for widget in (self.install, self.path, self.browse, self.use):
            widget.setEnabled(False)
        self.status.setText("Connessione a GitHub…")
        self.worker.start()

    def show_progress(self, size):
        if not self.worker.cancelled.is_set():
            self.status.setText(f"Scaricati {size / 1024**2:.1f} MiB…")

    def download_finished(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if worker.cancelled.is_set():
            super().reject()
        elif worker.path is not None:
            self.decoder = str(worker.path)
            self.accept()
        else:
            self.status.setText(worker.error)
            for widget in (self.install, self.path, self.browse, self.use):
                widget.setEnabled(True)

    def reject(self):
        if self.worker is None:
            super().reject()
        else:
            self.worker.cancelled.set()
            self.status.setText("Annullamento in corso…")
