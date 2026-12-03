from decimal import Decimal
from pathlib import Path
import re

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QColorDialog, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QStyle, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from ..gpx_reader import parse_coordinates
from .controls import SelectBox
from .models import icon
from .records_csv import read_records, write_records
from .settings import Channel, Profile, PROFILE_ICONS


class FormDialog(QDialog):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.layout = QVBoxLayout(self)
        self.result_value = None

    def buttons(self, *, icons=False):
        buttons = QDialogButtonBox()
        save = buttons.addButton("Salva", QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = buttons.addButton("Annulla", QDialogButtonBox.ButtonRole.RejectRole)
        if icons:
            save.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
            cancel.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogCancelButton))
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        self.layout.addWidget(buttons)

    def validate(self):
        try:
            self.result_value = self.value()
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Dati non validi", str(error))
            return
        self.accept()


class WaypointDialog(FormDialog):
    def __init__(self, parent, *, base_name=None, coords=None):
        super().__init__(parent, "Imposta posizione" if base_name else "Nuovo waypoint")
        form = QFormLayout()
        self.layout.addLayout(form)
        self.name = QLineEdit(base_name or "")
        self.name.setReadOnly(base_name is not None)
        self.latitude = QLineEdit(f"{coords[0]:.10g}" if coords else "")
        self.longitude = QLineEdit(f"{coords[1]:.10g}" if coords else "")
        form.addRow("Nome", self.name)
        form.addRow("Latitudine", self.latitude)
        form.addRow("Longitudine", self.longitude)
        self.buttons()
        (self.latitude if base_name else self.name).setFocus()

    def value(self):
        name = self.name.text().strip()
        if not name:
            raise ValueError("Inserire il nome del waypoint.")
        return name, parse_coordinates(self.latitude.text().replace(",", "."),
                                       self.longitude.text().replace(",", "."))


class RecordDialog(FormDialog):
    def __init__(self, parent, value, *, profile=False, existing_ids=()):
        super().__init__(parent, "Anagrafica ID" if profile else "Canale radio")
        self.profile = profile
        self.existing_ids = existing_ids
        value = value or (Profile(0, "") if profile else Channel("", 0))
        form = QFormLayout()
        self.layout.addLayout(form)
        self.name = QLineEdit(value.name)
        self.notes = QPlainTextEdit(value.notes)
        self.notes.setMaximumHeight(100)
        if profile:
            self.number = QLineEdit(str(value.radio_id) if value.radio_id else "")
            self.symbol = SelectBox()
            self.color = value.color
            for symbol in PROFILE_ICONS:
                self.symbol.addItem(icon(symbol, self.color), symbol)
            self.symbol.setCurrentText(value.icon)
            self.color_button = QPushButton()
            self.color_button.clicked.connect(self.pick_color)
            self.update_color()
            form.addRow("ID radio DMR", self.number)
            form.addRow("Nome operatore", self.name)
            form.addRow("Icona", self.symbol)
            form.addRow("Colore traccia", self.color_button)
        else:
            self.number = QLineEdit(format(Decimal(value.frequency) / 1_000_000, "f") if value.frequency else "")
            self.number.setPlaceholderText("es. 169,800000")
            form.addRow("Nome canale", self.name)
            form.addRow("Frequenza (MHz)", self.number)
        form.addRow("Note", self.notes)
        self.buttons(icons=True)

    def update_color(self):
        self.color_button.setText(self.color)
        swatch = QPixmap(16, 16)
        swatch.fill(QColor(self.color))
        self.color_button.setIcon(QIcon(swatch))
        for index in range(self.symbol.count()):
            self.symbol.setItemIcon(index, icon(self.symbol.itemText(index), self.color))

    def pick_color(self):
        chosen = QColorDialog.getColor(QColor(self.color), self, "Colore della traccia")
        if chosen.isValid():
            self.color = chosen.name()
            self.update_color()

    def value(self):
        name = self.name.text().strip()
        notes = self.notes.toPlainText().strip()
        raw = self.number.text().strip().replace(",", ".")
        if not name:
            raise ValueError("Inserire un nome.")
        if self.profile:
            if not re.fullmatch(r"[0-9]{1,8}", raw) or not 1 <= int(raw) <= 0xFFFFFF:
                raise ValueError("Inserire un ID da 1 a 16777215.")
            if int(raw) in self.existing_ids:
                raise ValueError("L’ID radio è già presente.")
            return Profile(int(raw), name, notes, self.symbol.currentText(), self.color)
        if not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,6})?", raw):
            raise ValueError("Inserire una frequenza in MHz con al massimo sei decimali.")
        frequency = int(Decimal(raw) * 1_000_000)
        if not 1 <= frequency <= 2**32 - 1:
            raise ValueError("Frequenza fuori intervallo.")
        return Channel(name, frequency, notes)


class RecordsDialog(FormDialog):
    def __init__(self, parent, records, *, profiles=False):
        super().__init__(parent, "Anagrafica ID" if profiles else "Gestione canali")
        self.records = list(records)
        self.profiles = profiles
        columns = (
            ("ID radio DMR", "Nome operatore", "Icona", "Colore traccia", "Note")
            if profiles else ("Nome canale", "Frequenza (MHz)", "Note")
        )
        self.table = QTableWidget(0, len(columns))
        self.table.setHorizontalHeaderLabels(columns)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemDoubleClicked.connect(self.edit)
        self.layout.addWidget(self.table)
        bar = QHBoxLayout()
        standard = QStyle.StandardPixmap
        self.add_button(bar, "Aggiungi", "list-add", standard.SP_FileDialogNewFolder, self.add)
        self.add_button(bar, "Modifica", "document-edit", standard.SP_FileDialogDetailedView, self.edit)
        self.add_button(bar, "Elimina", "edit-delete", standard.SP_TrashIcon, self.remove)
        self.layout.addLayout(bar)
        csv_bar = QHBoxLayout()
        self.add_button(csv_bar, "Importa CSV…", "document-import", standard.SP_DialogOpenButton, self.import_csv)
        self.add_button(csv_bar, "Esporta CSV…", "document-export", standard.SP_DialogSaveButton, self.export_csv)
        self.layout.addLayout(csv_bar)
        self.buttons(icons=True)
        self.refresh(0)
        self.resize(740 if profiles else 560, 360)
        self.table.resizeColumnsToContents()

    def add_button(self, layout, label, theme_icon, fallback, slot):
        button = QPushButton(QIcon.fromTheme(theme_icon, self.style().standardIcon(fallback)), label)
        button.clicked.connect(slot)
        layout.addWidget(button)

    def import_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, "Importa CSV", "", "CSV (*.csv)")
        if not path:
            return
        try:
            records = read_records(path, profiles=self.profiles)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Importazione CSV non riuscita", str(error))
            return
        if self.records:
            choice = QMessageBox.question(
                self, "Sostituisci elenco",
                f"Sostituire le voci correnti ({len(self.records)}) con quelle del CSV ({len(records)})?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
        self.records = records
        self.refresh(0)

    def export_csv(self):
        filename = "anagrafica-id.csv" if self.profiles else "canali.csv"
        dialog = QFileDialog(self, "Esporta CSV", "", "CSV (*.csv)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix("csv")
        dialog.selectFile(filename)
        if not dialog.exec():
            return
        try:
            write_records(dialog.selectedFiles()[0], self.records, profiles=self.profiles)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Esportazione CSV non riuscita", str(error))

    def refresh(self, row):
        self.table.clearContents()
        self.table.setRowCount(len(self.records))
        for index, record in enumerate(self.records):
            notes = QTableWidgetItem(" ".join(record.notes.splitlines()))
            notes.setToolTip(record.notes)
            if self.profiles:
                symbol = QTableWidgetItem(icon(record.icon, record.color), record.icon)
                swatch = QPixmap(16, 16)
                swatch.fill(QColor(record.color))
                color = QTableWidgetItem(QIcon(swatch), record.color)
                cells = (
                    QTableWidgetItem(str(record.radio_id)),
                    QTableWidgetItem(record.name), symbol, color, notes,
                )
            else:
                frequency = format(Decimal(record.frequency) / 1_000_000, "f").replace(".", ",")
                cells = QTableWidgetItem(record.name), QTableWidgetItem(frequency), notes
            for column, cell in enumerate(cells):
                self.table.setItem(index, column, cell)
        if self.records:
            self.table.selectRow(min(row, len(self.records) - 1))

    def add(self):
        self.change(-1)

    def edit(self, *_):
        if self.table.currentRow() >= 0:
            self.change(self.table.currentRow())

    def change(self, row):
        ids = {item.radio_id for index, item in enumerate(self.records) if index != row} if self.profiles else ()
        dialog = RecordDialog(self, self.records[row] if row >= 0 else None,
                              profile=self.profiles, existing_ids=ids)
        if dialog.exec():
            if row < 0:
                row = len(self.records)
                self.records.append(dialog.result_value)
            else:
                self.records[row] = dialog.result_value
            self.refresh(row)

    def remove(self):
        row = self.table.currentRow()
        if row >= 0:
            del self.records[row]
            self.refresh(row)

    def value(self):
        return self.records


class OptionsDialog(FormDialog):
    def __init__(self, parent, preferences):
        super().__init__(parent, "Opzioni")
        self.preferences = preferences
        config = preferences.config()
        tabs = QTabWidget()
        self.layout.addWidget(tabs)
        receiver = self.section(tabs, "Ricevitore")
        self.decoder = self.path_field(receiver, "Eseguibile DSD-neo", config.decoder, executable=True)
        self.device = self.spin(receiver, "Indice dispositivo RTL-SDR", 0, 2**31 - 1, config.rtl_device)
        self.gain = self.spin(receiver, "Guadagno (dB)", 0, 49, config.gain_db)
        self.gain.setSpecialValueText("Automatico")
        self.ppm = self.spin(receiver, "Correzione (ppm)", -(2**31), 2**31 - 1, config.ppm)
        self.auto_ppm = QCheckBox("Correzione automatica della frequenza")
        self.auto_ppm.setChecked(config.auto_ppm)
        self.auto_ppm.setToolTip("DSD-neo regola la correzione durante l’ascolto partendo dai ppm impostati.")
        receiver.addRow(self.auto_ppm)
        general = self.section(tabs, "Generali")
        self.gpx = self.path_field(general, "Archivio GPX", config.gpx_dir)
        self.raw = self.path_field(general, "Log del decoder", config.raw_dir)
        mapping = self.section(tabs, "Mappa")
        self.provider = SelectBox()
        self.provider.addItems([source.name for source in preferences.maps])
        self.provider.setCurrentText(parent.providers.currentText())
        mapping.addRow("Cartografia", self.provider)
        self.stale = self.spin(mapping, "Posizione datata dopo", 1, 86400, preferences.options.get("stale", 900))
        self.stale.setSuffix(" s")
        interface = self.section(tabs, "Interfaccia")
        self.theme = SelectBox()
        self.theme.addItems(["Scuro", "Chiaro"])
        self.theme.setCurrentText(preferences.options.get("theme", "Scuro"))
        interface.addRow("Tema", self.theme)
        self.scroll = QCheckBox("Scorri alle nuove comunicazioni")
        self.scroll.setChecked(parent.auto_scroll.isChecked())
        interface.addRow(self.scroll)
        self.buttons()
        self.resize(530, 290)

    @staticmethod
    def section(tabs, title):
        page = QWidget()
        tabs.addTab(page, title)
        return QFormLayout(page)

    @staticmethod
    def spin(form, label, low, high, value):
        field = QSpinBox()
        field.setRange(low, high)
        field.setValue(value)
        form.addRow(label, field)
        return field

    def path_field(self, form, label, value, *, executable=False):
        field = QLineEdit(str(value))
        browse = QPushButton("Sfoglia…")
        def select():
            path = (QFileDialog.getOpenFileName(self, label)[0] if executable
                    else QFileDialog.getExistingDirectory(self, label, field.text()))
            if path:
                field.setText(path)
        browse.clicked.connect(select)
        row = QHBoxLayout()
        row.addWidget(field)
        row.addWidget(browse)
        form.addRow(label, row)
        return field

    def value(self):
        decoder = self.decoder.text().strip()
        if not all((decoder, self.raw.text().strip(), self.gpx.text().strip())):
            raise ValueError("Specificare il decoder e le due cartelle di salvataggio.")
        directories = {}
        for key, field in (("raw_dir", self.raw), ("gpx_dir", self.gpx)):
            path = Path(field.text().strip()).expanduser().resolve()
            if path.exists() and not path.is_dir():
                raise ValueError(f"Il percorso deve indicare una cartella. {path}")
            directories[key] = str(path)
        receiver = dict(decoder=decoder, rtl_device=self.device.value(),
                        gain_db=self.gain.value(), ppm=self.ppm.value(),
                        auto_ppm=self.auto_ppm.isChecked(), **directories)
        options = dict(theme=self.theme.currentText(), stale=self.stale.value(), auto_scroll=self.scroll.isChecked())
        return receiver, options, self.provider.currentText()


def show_text(parent, title, content):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    text = QPlainTextEdit(content)
    text.setReadOnly(True)
    layout.addWidget(text)
    close = QPushButton("Chiudi")
    close.clicked.connect(dialog.accept)
    layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
    dialog.resize(560, 340)
    dialog.exec()
