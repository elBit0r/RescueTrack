from codecs import getincrementaldecoder
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFontDatabase, QTextCursor
from PyQt6.QtWidgets import QDialog, QLabel, QPlainTextEdit, QVBoxLayout

from ..decoder_diagnostics import ANSI_COLOR


class DecoderLogDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Log DSD-neo in tempo reale")
        self.resize(820, 450)
        self.status = QLabel("Premi START per avviare il ricevitore.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.output.setMaximumBlockCount(5000)
        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addWidget(self.output)
        self.path = None
        self.capturing = False
        self.offset = 0
        self.decoder = getincrementaldecoder("utf-8")(errors="replace")
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.read_log)

    def begin_capture(self):
        self.capturing = True
        self.set_source(None)

    def set_source(self, path: Path | None):
        self.timer.stop()
        self.path = path
        self.offset = 0
        self.decoder.reset()
        self.output.clear()
        self.status.setText(str(path) if path else "In attesa del log del decoder…")
        if path is not None and self.isVisible():
            self.timer.start()
            self.read_log()

    def finish_capture(self):
        self.capturing = False
        if self.path is None:
            self.status.setText("Nessun log del decoder per questo avvio.")
        elif self.isVisible():
            self.read_log()

    def showEvent(self, event):
        super().showEvent(event)
        if self.path is not None:
            self.timer.start()
            self.read_log()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def read_log(self):
        try:
            with self.path.open("rb") as stream:
                stream.seek(self.offset)
                data = stream.read(64 * 1024)
        except OSError as error:
            self.status.setText(f"Impossibile leggere il log del decoder. {error}")
            if not self.capturing:
                self.timer.stop()
            return
        self.offset += len(data)
        finished = not self.capturing and not data
        if finished:
            self.timer.stop()
        self.status.setText(str(self.path))
        text = ANSI_COLOR.sub("", self.decoder.decode(data, final=finished))
        if text:
            scrollbar = self.output.verticalScrollBar()
            follow = scrollbar.value() == scrollbar.maximum() and not self.output.textCursor().hasSelection()
            cursor = QTextCursor(self.output.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(text)
            if follow:
                scrollbar.setValue(scrollbar.maximum())
