import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import InvalidOperation
import io
from pathlib import Path
from shutil import which
from sqlite3 import Error as SQLiteError
from xml.etree.ElementTree import ParseError

from PyQt6.QtCore import QByteArray, QSignalBlocker, Qt, QTimer
from PyQt6.QtGui import QAction, QColor, QFontDatabase, QKeySequence, QPalette, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
    QSizePolicy, QSplitter, QStyle, QTableView, QToolBar, QToolButton, QTreeView, QVBoxLayout, QWidget,
)

from ..config import data_directory
from ..gpx_reader import read_tracks
from ..gpx_writer import export_operator
from ..models import Communication
from ..tracking import Operator
from .controls import SelectBox
from .decoder_log import DecoderLogDialog
from .decoder_setup import DecoderSetupDialog
from .dialogs import OptionsDialog, RecordDialog, RecordsDialog, WaypointDialog, show_text
from .map_dialog import MapRegistryDialog
from .map_view import MapView
from .models import HEADERS, RSSI_COLUMN, CommunicationsModel, LogFilter, coordinates, icon, timestamp
from .settings import Preferences
from .worker import ReceiverWorker


ROLE = Qt.ItemDataRole.UserRole
CHECKED = Qt.CheckState.Checked
FIXED_WAYPOINTS = {
    "c2": ("C2 · Centro di Comando e Controllo", "Base", "#a65bd1"),
    "repeater": ("Ripetitore DMR", "Ripetitore", "#d97706"),
}
STATE = {
    "stopped": ("Ricevitore fermo", "#8592a0", "START", "Start"),
    "starting": ("Avvio in corso", "#e0a42a", "Avvio…", "Attesa"),
    "active": ("Ricevitore attivo", "#39b988", "STOP", "Stop"),
    "stopping": ("Arresto in corso", "#e0a42a", "Arresto…", "Attesa"),
    "error": ("Errore ricevitore", "#e46b67", "RIPROVA", "Errore"),
}


@dataclass
class OperatorItems:
    root: QStandardItem
    track: QStandardItem
    waypoints: QStandardItem


def panel(*widgets):
    result = QWidget()
    layout = QVBoxLayout(result)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    for widget in widgets:
        layout.addWidget(widget)
    return result


def section():
    bar = QWidget()
    bar.setObjectName("section")
    layout = QHBoxLayout(bar)
    layout.setContentsMargins(9, 4, 9, 4)
    layout.setSpacing(7)
    return bar, layout


class MainWindow(QMainWindow):
    def __init__(self, config_path, session):
        super().__init__()
        self.session = session
        saved_events = session.events()
        self.preferences = Preferences(config_path)
        self.tile_directory = data_directory(config_path) / "maps"
        self.worker = None
        self.decoder_log = DecoderLogDialog(self)
        self.receiver_state = "stopped"
        self.closing = False
        self.operators = {}
        self.items = {}
        self.map_layers = {}
        self.next_layer = 0
        self.rows = self.errors = 0
        self.kinds = set()
        self.setWindowTitle("RescueTrack · Console operativa DMR")
        self.resize(1250, 800)
        self.setMinimumSize(720, 470)
        self.build_toolbar()
        tree_panel = self.build_tree()
        log_panel = self.build_log()
        map_panel = self.build_map()
        self.horizontal = QSplitter(Qt.Orientation.Horizontal)
        self.horizontal.addWidget(tree_panel)
        self.horizontal.addWidget(map_panel)
        self.horizontal.setStretchFactor(1, 1)
        self.horizontal.setSizes([280, 970])
        self.vertical = QSplitter(Qt.Orientation.Vertical)
        self.vertical.addWidget(self.horizontal)
        self.vertical.addWidget(log_panel)
        self.vertical.setStretchFactor(0, 1)
        self.vertical.setSizes([540, 220])
        self.setCentralWidget(self.vertical)
        self.build_status()
        self.load_channels()
        settings = self.preferences.qt
        for key, restore in (("geometry", self.restoreGeometry), ("horizontal", self.horizontal.restoreState),
                             ("vertical", self.vertical.restoreState), ("columns", self.table.horizontalHeader().restoreState)):
            value = settings.value(key, type=QByteArray)
            if value:
                restore(value)
        columns = self.table.horizontalHeader()
        if not settings.value("columns_reordered", False, type=bool) and not columns.sectionsMoved():
            columns.moveSection(columns.visualIndex(RSSI_COLUMN), columns.visualIndex(HEADERS.index("ID radio")) + 1)
        columns.sectionMoved.connect(self.save_log_column_order)
        self.apply_theme()
        self.show_receiver_state()
        if self.preferences.warning:
            self.diagnostic(self.preferences.warning)
        for event in saved_events:
            self.add_tracking_point(event)
        self.update_counters()
        if saved_events:
            self.diagnostic(f"Sessione ripristinata · {len(saved_events)} punti salvati")
        self.start_map()
        if not which(self.preferences.config().decoder):
            QTimer.singleShot(0, self.setup_decoder)

    def createPopupMenu(self):
        # Keep the receiver controls visible by disabling Qt's toolbar toggle menu.
        return None

    def build_toolbar(self):
        toolbar = QToolBar("Comandi")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        self.addToolBar(toolbar)
        self.menu_button = QToolButton()
        self.menu_button.setText("Menu")
        self.menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.menu_button)
        standard_icon = self.style().standardIcon
        pixmap = QStyle.StandardPixmap
        session_menu = menu.addMenu(standard_icon(pixmap.SP_DirIcon), "Sessione di tracciamento")
        self.new_session_action = session_menu.addAction(
            standard_icon(pixmap.SP_FileIcon), "Nuova sessione", self.new_session,
        )
        self.open_session_action = session_menu.addAction(
            standard_icon(pixmap.SP_DirOpenIcon), "Apri sessione…", self.open_session,
        )
        session_menu.addAction(standard_icon(pixmap.SP_DialogSaveButton), "Salva sessione come…", self.save_session)
        self.options_action = menu.addAction(standard_icon(pixmap.SP_FileDialogDetailedView), "Opzioni", self.options)
        self.channels_action = menu.addAction(
            standard_icon(pixmap.SP_DriveNetIcon), "Gestione canali", self.edit_channels,
        )
        menu.addAction(
            standard_icon(pixmap.SP_FileDialogInfoView), "Anagrafica ID", self.edit_profiles,
        )
        self.decoder_action = menu.addAction("Configura DSD-neo…", self.setup_decoder)
        menu.addAction("Anagrafica mappe…", self.edit_maps)
        menu.addAction(standard_icon(pixmap.SP_FileDialogListView), "Log decoder in tempo reale…", self.open_decoder_log)
        menu.addSeparator()
        menu.addAction(standard_icon(pixmap.SP_DialogCloseButton), "Esci", self.close)
        for action in menu.actions() + session_menu.actions():
            action.setIconVisibleInMenu(True)
        self.menu_button.setMenu(menu)
        toolbar.addWidget(self.menu_button)
        toolbar.addSeparator()
        self.channels = SelectBox()
        self.channels.setMinimumContentsLength(21)
        self.channels.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.channels.setAccessibleName("Canale di ricezione")
        self.channels.setToolTip("Canale di ricezione")
        self.channels.currentIndexChanged.connect(self.channel_changed)
        toolbar.addWidget(self.channels)
        self.start = QPushButton()
        self.start.setObjectName("start")
        self.start.clicked.connect(self.toggle_receiver)
        toolbar.addWidget(self.start)
        self.receiver_dot = QLabel()
        toolbar.addWidget(self.receiver_dot)
        self.receiver_label = QLabel()
        toolbar.addWidget(self.receiver_label)
        stretch = QWidget()
        stretch.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(stretch)
        self.clock = QLabel()
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(15)
        font.setBold(True)
        self.clock.setFont(font)
        toolbar.addWidget(self.clock)
        timer = QTimer(self)
        timer.timeout.connect(self.tick)
        timer.start(1000)
        self.tick()

    def save_session(self):
        default = self.session.path.parent / f"sessione-{datetime.now():%Y%m%d-%H%M%S}.rtsession"
        path, _ = QFileDialog.getSaveFileName(
            self, "Salva sessione di tracciamento", str(default), "Sessioni RescueTrack (*.rtsession)"
        )
        if path:
            destination = Path(path)
            if not destination.suffix:
                destination = destination.with_suffix(".rtsession")
                if destination.exists() and QMessageBox.question(
                    self, "Salva sessione di tracciamento", f"Sostituire {destination.name}?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                ) != QMessageBox.StandardButton.Yes:
                    return
            try:
                self.session.save(destination)
            except (OSError, SQLiteError, ValueError) as error:
                QMessageBox.warning(self, "Salvataggio sessione", str(error))
            else:
                self.diagnostic(f"Sessione salvata in {destination}")

    def new_session(self):
        self.change_session(None)

    def open_session(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Apri sessione di tracciamento", str(self.session.path.parent),
            "Sessioni RescueTrack (*.rtsession)"
        )
        if path:
            self.change_session(Path(path))

    def change_session(self, source):
        if self.worker is not None:
            return
        try:
            events = self.session.read(source) if source else []
            self.session.preserve()
            self.session.replace(events)
        except (OSError, SQLiteError, ValueError, TypeError, InvalidOperation) as error:
            QMessageBox.warning(self, "Cambio sessione", str(error))
            return
        self.rows = self.errors = 0
        self.log.clear()
        self.kinds.clear()
        while self.kind_filter.count() > 1:
            self.kind_filter.removeItem(self.kind_filter.count() - 1)
        self.reload_tracking(events)
        self.diagnostic(f"Sessione aperta · {source.name}" if source else "Nuova sessione")

    def reload_tracking(self, events):
        self.map.call("clearSession")
        self.operators.clear()
        self.items.clear()
        self.radio_root.removeRows(0, self.radio_root.rowCount())
        for event in events:
            self.add_tracking_point(event, refresh_map=False)
        for radio_id in self.operators:
            self.update_map(radio_id, full=True)
        self.update_counters()

    def tick(self):
        self.clock.setText(datetime.now().strftime("%H:%M:%S"))

    def build_tree(self):
        bar, layout = section()
        layout.addWidget(QLabel("Livelli"))
        layout.addStretch()
        actions = QToolButton()
        actions.setText("Aggiungi")
        actions.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(actions)
        self.add_map_actions(menu)
        actions.setMenu(menu)
        layout.addWidget(actions)
        self.tree = QTreeView()
        self.tree.setMinimumWidth(185)
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree_model = QStandardItemModel(self.tree)
        self.tree.setModel(self.tree_model)
        self.radio_root = QStandardItem("Radio e ID catturati")
        self.map_root = QStandardItem("Tracce GPX e waypoint")
        self.track_group = QStandardItem("Tracce GPX")
        self.waypoint_group = QStandardItem("Waypoint")
        self.radio_root.setIcon(icon("Radio", "#247cb6"))
        self.track_group.setIcon(icon("Traccia", "#168987"))
        self.waypoint_group.setIcon(icon("Waypoint", "#168987"))
        self.map_root.appendRows([self.track_group, self.waypoint_group])
        self.tree_model.invisibleRootItem().appendRows([self.radio_root, self.map_root])
        for key, (name, symbol, color) in FIXED_WAYPOINTS.items():
            item = self.node(None, "map_layer", name, key)
            item.setIcon(icon(symbol, color))
            self.waypoint_group.appendRow(item)
            self.map_layers[key] = dict(name=name, icon=symbol, color=color)
            self.set_fixed_position(item, self.preferences.read(f"{key}_position", None))
        for item in (self.radio_root, self.map_root, self.track_group, self.waypoint_group):
            self.tree.expand(item.index())
        self.tree_model.dataChanged.connect(self.tree_changed)
        self.tree.selectionModel().currentChanged.connect(self.follow_selection)
        self.tree.doubleClicked.connect(lambda index: self.focus_item(self.tree_model.itemFromIndex(index)))
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        return panel(bar, self.tree)

    def add_map_actions(self, menu):
        menu.addAction("Carica traccia GPX…", self.import_track)
        menu.addAction("Nuovo waypoint…", self.add_waypoint)

    def import_track(self):
        path, _ = QFileDialog.getOpenFileName(self, "Carica traccia GPX", "", "GPX (*.gpx)")
        if not path:
            return
        path = Path(path)
        try:
            segments = read_tracks(path)
        except (OSError, ParseError, LookupError, ValueError) as error:
            QMessageBox.warning(self, "Caricamento GPX", str(error))
            return
        self.add_map_layer(self.track_group, path.stem, "Traccia", "#168987", segments=segments)

    def add_waypoint(self, *, coords=None):
        dialog = WaypointDialog(self, coords=coords)
        if dialog.exec():
            name, coords = dialog.result_value
            self.add_map_layer(self.waypoint_group, name, "Waypoint", "#247cb6", coords=coords)

    def edit_fixed_waypoint(self, item):
        _, _, key = item.data(ROLE)
        layer = self.map_layers[key]
        dialog = WaypointDialog(self, base_name=layer["name"], coords=layer["coords"])
        if dialog.exec():
            _, coords = dialog.result_value
            if self.save_setting(f"{key}_position", coords):
                self.set_fixed_position(item, coords)
                self.update_map_layer(item)
                self.map.call("fitLayer", key)

    def set_fixed_position(self, item, coords):
        _, _, key = item.data(ROLE)
        self.map_layers[key]["coords"] = coords
        item.setToolTip(f"{coords[0]:.6f}, {coords[1]:.6f}" if coords else
                        "Fai doppio clic per impostare la posizione")
        item.setCheckable(coords is not None)
        item.setData(CHECKED if coords is not None else None, Qt.ItemDataRole.CheckStateRole)

    def add_map_layer(self, parent, name, symbol, color, **geometry):
        key = str(self.next_layer)
        self.next_layer += 1
        self.map_layers[key] = dict(name=name, icon=symbol, color=color, **geometry)
        item = self.node(None, "map_layer", name, key)
        item.setIcon(icon(symbol, color))
        parent.appendRow(item)
        self.tree.expand(self.map_root.index())
        self.tree.expand(parent.index())
        self.tree.setCurrentIndex(item.index())
        self.update_map_layer(item)
        self.map.call("fitLayer", key)

    def update_map_layer(self, item):
        _, _, key = item.data(ROLE)
        self.map.call("setLayer", key, self.map_layers[key], item.checkState() == CHECKED)

    def remove_map_layer(self, item):
        _, _, key = item.data(ROLE)
        self.map.call("removeLayer", key)
        del self.map_layers[key]
        item.parent().removeRow(item.row())

    def build_log(self):
        title, header = section()
        header.addWidget(QLabel("Log delle comunicazioni"))
        header.addStretch()
        self.auto_scroll = QCheckBox("Scorrimento automatico")
        self.auto_scroll.setChecked(self.preferences.options.get("auto_scroll", True))
        header.addWidget(self.auto_scroll)
        columns = QToolButton()
        columns.setText("Colonne")
        columns.setToolTip("Trascina le intestazioni per cambiare l’ordine delle colonne.")
        columns.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        header.addWidget(columns)
        export = QPushButton("Esporta CSV")
        export.clicked.connect(self.export_log)
        header.addWidget(export)
        filters, row = section()
        self.id_filter = QLineEdit(placeholderText="ID radio")
        self.id_filter.setMaximumWidth(110)
        self.name_filter = QLineEdit(placeholderText="Operatore")
        self.kind_filter = SelectBox()
        self.kind_filter.setAccessibleName("Tipo di comunicazione")
        self.kind_filter.addItem("Tutti i tipi", "")
        self.query = QLineEdit(placeholderText="Cerca nel log…", clearButtonEnabled=True)
        for widget in (self.id_filter, self.name_filter, self.kind_filter, self.query):
            row.addWidget(widget)
        for field in (self.id_filter, self.name_filter, self.query):
            field.textChanged.connect(self.apply_filters)
        self.kind_filter.currentIndexChanged.connect(self.apply_filters)
        self.log = CommunicationsModel(self.preferences)
        self.filtered = LogFilter(self.log)
        self.table = QTableView()
        self.table.setModel(self.filtered)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(26)
        divider = self.table.horizontalHeader()
        divider.setStretchLastSection(True)
        divider.setSectionsMovable(True)
        for column, width in enumerate((55, 150, 75, 120, 157, 150, 106, 92, 75, 98, 76, 91, 145)):
            self.table.setColumnWidth(column, width)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self.activate_log)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.log_menu)
        copy = QAction("Copia dati selezionati", self.table)
        copy.setShortcut(QKeySequence.StandardKey.Copy)
        copy.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        copy.triggered.connect(self.copy_log)
        self.table.addAction(copy)
        columns.setMenu(self.build_column_menu(columns))
        return panel(title, filters, self.table)

    def build_column_menu(self, parent):
        menu = QMenu(parent)
        actions = []
        for column, label in enumerate(HEADERS):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.triggered.connect(lambda visible, column=column: self.set_log_column_visible(column, visible))
            actions.append(action)
        menu.addSeparator()
        show_all = menu.addAction("Mostra tutte")
        show_all.triggered.connect(self.show_all_log_columns)

        def refresh():
            visible_count = self.table.horizontalHeader().count() - self.table.horizontalHeader().hiddenSectionCount()
            for column, action in enumerate(actions):
                visible = not self.table.isColumnHidden(column)
                action.setChecked(visible)
                action.setEnabled(not visible or visible_count > 1)
            show_all.setEnabled(visible_count < len(actions))

        menu.aboutToShow.connect(refresh)
        return menu

    def set_log_column_visible(self, column, visible):
        self.table.setColumnHidden(column, not visible)
        self.save_log_columns()

    def show_all_log_columns(self):
        for column in range(self.table.horizontalHeader().count()):
            self.table.showColumn(column)
        self.save_log_columns()

    def save_log_columns(self):
        self.preferences.qt.setValue("columns", self.table.horizontalHeader().saveState())

    def save_log_column_order(self):
        self.preferences.qt.setValue("columns_reordered", True)
        self.save_log_columns()

    def build_map(self):
        bar, layout = section()
        bar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        label = QLabel("Cartografia")
        self.providers = SelectBox()
        saved = self.preferences.qt.value("provider", "openstreetmap", type=str)
        for source in self.preferences.maps:
            self.providers.addItem(source.name, source.key)
        index = self.providers.findData(saved)
        if index < 0:
            index = self.providers.findData(saved.lower())
        self.providers.setCurrentIndex(max(0, index))
        self.providers.setAccessibleName(label.text())
        layout.addWidget(label)
        layout.addWidget(self.providers)
        download = QPushButton("Scarica mappa offline")
        download.setEnabled(False)
        layout.addWidget(download)
        download_hint = QLabel()
        layout.addWidget(download_hint)
        layout.addStretch()
        self.follow = QAction("Insegui selezione", self)
        self.follow.setCheckable(True)
        self.follow.toggled.connect(self.follow_selection)
        self.pointer = QLabel()
        self.pointer.setToolTip("Coordinate del puntatore sulla mappa")
        self.map = MapView(self.tile_directory, self.preferences.qt, self.preferences.maps)
        self.map.offline_download_state.connect(
            lambda enabled, hint: self.update_map_download_button(download, download_hint, enabled, hint),
        )
        self.map.offline_map_saved.connect(lambda: self.statusBar().showMessage("Mappa pronta offline.", 6000))
        download.clicked.connect(self.map.download_visible_map)
        self.map.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.map.customContextMenuRequested.connect(self.map_menu)
        self.map.bridge.initialized.connect(self.map_initialized)
        self.map.bridge.coordinates.connect(self.pointer.setText)
        self.map.loadFinished.connect(self.map_loaded)
        self.map.renderProcessTerminated.connect(self.map_terminated)
        local = QCheckBox("Solo mappe locali")
        local.setChecked(self.map.local_only)
        local.setToolTip("Usa solo i tasselli già salvati senza contattare i provider.")
        local.toggled.connect(self.set_map_local_only)
        layout.insertWidget(3, local)
        self.providers.currentIndexChanged.connect(lambda _: self.map.set_provider(self.providers.currentData()))
        return panel(bar, self.map)

    def update_map_download_button(self, button, label, enabled, hint):
        button.setEnabled(enabled)
        button.setToolTip(hint)
        label.setText(hint if not enabled else "")

    def map_menu(self, pos):
        global_pos = self.map.mapToGlobal(pos)
        self.map.coordinates_at(pos, lambda coords: self.show_map_menu(global_pos, coords))

    def show_map_menu(self, global_pos, coords):
        menu = QMenu(self.map)
        if coords is not None:
            menu.addAction("Nuovo waypoint…", lambda: self.add_waypoint(coords=coords))
        menu.addAction("Adatta agli operatori", lambda: self.map.call("fitAll"))
        menu.addAction(self.follow)
        if coords is not None:
            latitude, longitude = coords
            menu.addAction(
                "Copia coordinate",
                lambda: QApplication.clipboard().setText(f"{latitude:.6f}, {longitude:.6f}"),
            )
        menu.exec(global_pos)

    def start_map(self):
        self.map.start()
        QTimer.singleShot(10000, self.check_map)

    def check_map(self):
        if not self.map.ready:
            self.diagnostic("Mappa non inizializzata")

    def map_loaded(self, loaded):
        if not loaded:
            self.diagnostic("Impossibile caricare la mappa")

    def map_terminated(self, *_):
        self.map.ready = False
        self.diagnostic("Il processo cartografico si è interrotto")
        self.start_map()

    def map_initialized(self):
        self.map.call("theme", self.preferences.options.get("theme") == "Scuro")
        self.map.call("stale", self.preferences.options.get("stale", 900))
        for radio_id in self.operators:
            self.update_map(radio_id, full=True)
        for group in (self.track_group, self.waypoint_group):
            for row in range(group.rowCount()):
                self.update_map_layer(group.child(row))
        if not self.operators:
            self.map.call("fitLayers")
        self.map.restore_downloaded_view(self.providers.currentData())
        self.map.set_provider(self.providers.currentData())
        self.follow_selection()

    def build_status(self):
        self.tile_download_status = QLabel()
        self.statusBar().addWidget(self.tile_download_status)
        self.map.bridge.tile_downloads.connect(self.update_tile_download_status)
        self.connection = QLabel()
        self.device = QLabel()
        self.frequency = QLabel()
        self.rssi = QLabel()
        self.rssi.hide()
        self.counters = QLabel()
        self.gpx = QLabel("GPX · In attesa")
        for field in (self.connection, self.device, self.frequency, self.rssi, self.counters, self.gpx, self.pointer):
            self.statusBar().addPermanentWidget(field)
        self.update_counters()

    def update_tile_download_status(self, count):
        self.tile_download_status.setText(f"Tile mappa · {count} in caricamento" if count else "")

    def diagnostic(self, message):
        self.statusBar().setToolTip(message)
        self.statusBar().showMessage(message, 15000)

    def update_counters(self):
        count = len(self.operators)
        self.counters.setText(f"Operatori {count}  ·  Rapporti {self.rows}  ·  Scarti {self.errors}")
        self.counters.setToolTip("Rapporti letti e righe scartate dal log posizioni DSD-neo")
        self.radio_root.setText(f"Radio e ID catturati ({count})")

    def load_channels(self):
        preferred = self.channels.currentData()
        if preferred is None:
            preferred = self.preferences.qt.value("channel", 0, type=int)
        with QSignalBlocker(self.channels):
            self.channels.clear()
            for item in self.preferences.channels:
                self.channels.addItem(item.label, item.frequency)
                self.channels.setItemData(self.channels.count() - 1, item.label, Qt.ItemDataRole.ToolTipRole)
            index = self.channels.findData(preferred)
            self.channels.setCurrentIndex(max(0, index) if self.channels.count() else -1)
            self.channels.setPlaceholderText("Nessun canale")
        self.channel_changed()

    def channel_changed(self, *_):
        frequency = self.channels.currentData()
        self.channels.setToolTip(self.channels.currentText() or "Canale di ricezione")
        self.frequency.setText(f"{frequency / 1e6:.6f}".rstrip("0").rstrip(".") + " MHz" if frequency else "")
        if hasattr(self, "device"):
            self.show_receiver_state()

    def show_receiver_state(self):
        label, color, text, symbol = STATE[self.receiver_state]
        self.receiver_dot.setPixmap(icon("Stato", color).pixmap(15, 15))
        self.receiver_label.setText(label)
        self.connection.setText(label)
        self.start.setText(text)
        self.start.setIcon(icon(symbol, color))
        self.start.setStyleSheet(f"QPushButton {{ border-bottom: 2px solid {color}; }}")
        busy = self.worker is not None
        self.start.setEnabled(self.receiver_state == "active" or (not busy and self.channels.count() > 0))
        self.channels.setEnabled(not busy)
        self.options_action.setEnabled(not busy)
        self.channels_action.setEnabled(not busy)
        self.decoder_action.setEnabled(not busy)
        self.new_session_action.setEnabled(not busy)
        self.open_session_action.setEnabled(not busy)
        index = (self.worker.config if self.worker else self.preferences.config()).rtl_device
        self.device.setText(f"RTL-SDR #{index}")
        self.device.setToolTip("Indice RTL-SDR configurato")
        self.rssi.setVisible(self.receiver_state == "active" and bool(self.rssi.text()))

    def toggle_receiver(self):
        if self.worker is not None:
            self.receiver_state = "stopping"
            self.worker.stop()
            self.show_receiver_state()
            return
        try:
            frequency = self.channels.currentData()
            if frequency is None or not 1 <= frequency <= 2**32 - 1:
                raise ValueError("Configurare e selezionare un canale valido.")
            config = self.preferences.config(frequency)
            if not which(config.decoder):
                if not self.setup_decoder():
                    return
                config = self.preferences.config(frequency)
            for path in (config.raw_dir, config.gpx_dir):
                if path.exists() and not path.is_dir():
                    raise ValueError(f"Il percorso deve indicare una cartella. {path}")
        except (OSError, ValueError) as error:
            self.receiver_state = "error"
            self.show_receiver_state()
            self.diagnostic(str(error))
            QMessageBox.warning(self, "Configurazione ricevitore", str(error))
            return
        self.worker = ReceiverWorker(config, self.session, self)
        self.worker.notification.connect(self.on_receive)
        self.worker.position_recovered.connect(self.on_position_recovered)
        self.worker.finished.connect(self.receiver_finished)
        self.rssi.clear()
        self.decoder_log.begin_capture()
        self.receiver_state = "starting"
        self.show_receiver_state()
        self.worker.start()

    def receiver_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.decoder_log.finish_capture()
        if self.receiver_state != "error":
            self.receiver_state = "stopped"
        self.show_receiver_state()
        if self.closing:
            self.close()

    def on_position_recovered(self, event):
        self.add_tracking_point(event)
        self.update_counters()

    def on_receive(self, event):
        if isinstance(event, Communication):
            self.add_communication(event)
            return
        if event.state == "decoder_log":
            self.decoder_log.set_source(Path(event.message))
            return
        if event.state == "tracking_reconciled":
            self.reload_tracking(self.session.events())
            return
        if event.state == "decode_error":
            self.errors += 1
            self.update_counters()
        elif event.state == "gpx_error":
            self.gpx.setText("GPX · Errore")
            self.gpx.setToolTip(event.message)
        elif event.state == "gpx_partial":
            self.gpx.setText("GPX · Salvataggio parziale")
            self.gpx.setToolTip(event.message)
        elif event.state == "gpx_saved":
            self.gpx.setText("GPX · Salvato")
            self.gpx.setToolTip("")
        elif event.state == "error" or (event.state == "active" and self.receiver_state == "starting"):
            self.receiver_state = event.state
            self.show_receiver_state()
        if event.message:
            self.diagnostic(event.message)

    def open_decoder_log(self):
        self.decoder_log.show()
        self.decoder_log.raise_()
        self.decoder_log.activateWindow()

    def add_communication(self, event):
        self.rows += 1
        self.log.append(event)
        if event.kind not in self.kinds:
            self.kinds.add(event.kind)
            self.kind_filter.addItem(event.kind, event.kind)
        if self.auto_scroll.isChecked():
            displayed = self.filtered.mapFromSource(self.log.index(len(self.log.events) - 1, 0))
            if displayed.isValid():
                self.table.scrollTo(displayed.siblingAtColumn(self.table.columnAt(0)))
        if event.rssi is not None:
            self.rssi.setText(f"RSSI {event.rssi:g} dBm")
            self.show_receiver_state()
        self.add_tracking_point(event)
        self.update_counters()

    def add_tracking_point(self, event, *, refresh_map=True):
        radio_id = event.radio_id
        if radio_id is not None:
            new_operator = radio_id not in self.operators
            if new_operator:
                self.operators[radio_id] = Operator()
                self.add_operator(radio_id)
            operator = self.operators[radio_id]
            index, latest = operator.update(event)
            if index is not None:
                nodes = self.items[radio_id]
                if event.waypoint:
                    kind = "SMS" if event.position.sms_text else "Waypoint"
                    text = f"{kind} {index + 1:03d} — {timestamp(event.position.track_time)}"
                    node = self.node(radio_id, "waypoint", text, index)
                    if event.position.sms_text:
                        node.setIcon(icon("SMS", self.preferences.profile(radio_id).color))
                        node.setToolTip(event.position.sms_text)
                    nodes.waypoints.appendRow(node)
                    nodes.waypoints.setText(f"Waypoint ({len(operator.waypoints)})")
                else:
                    size = len(operator.track)
                    nodes.track.setText(f"Traccia GPS ({size} {'punto' if size == 1 else 'punti'})")
                if refresh_map:
                    self.update_map(radio_id, track_index=None if event.waypoint else index,
                                    waypoint_index=index if event.waypoint else None, latest=latest)
            elif new_operator and refresh_map:
                self.update_map(radio_id)

    @staticmethod
    def node(radio_id, kind, label, index=None):
        node = QStandardItem(label)
        node.setEditable(False)
        node.setData((radio_id, kind, index), ROLE)
        node.setCheckable(True)
        node.setCheckState(CHECKED)
        return node

    def add_operator(self, radio_id):
        root = self.node(radio_id, "operator", "")
        track = self.node(radio_id, "track", "Traccia GPS (0 punti)")
        waypoints = self.node(radio_id, "waypoints", "Waypoint (0)")
        root.appendRows([track, waypoints])
        self.items[radio_id] = OperatorItems(root, track, waypoints)
        self.refresh_operator_profile(radio_id)
        self.radio_root.appendRow(root)

    def refresh_operator_profile(self, radio_id):
        profile = self.preferences.profile(radio_id)
        node = self.items[radio_id]
        node.root.setText(f"{profile.name} ({radio_id})")
        node.root.setIcon(icon(profile.icon, profile.color))
        node.track.setIcon(icon("Traccia", profile.color))
        node.waypoints.setIcon(icon("Waypoint", profile.color))
        self.update_map(radio_id, full_waypoints=True)

    def tree_changed(self, first, last, roles):
        if roles and Qt.ItemDataRole.CheckStateRole not in roles:
            return
        data = first.data(ROLE)
        if data and data[1] == "map_layer":
            item = self.tree_model.itemFromIndex(first)
            self.map.call("showLayer", data[2], item.checkState() == CHECKED)
        elif data and data[0] in self.operators:
            radio_id, kind, index = data
            self.update_map(radio_id, full_waypoints=kind != "waypoint",
                            waypoint_index=index if kind == "waypoint" else None)

    @staticmethod
    def xy(position):
        return [float(position.latitude), float(position.longitude)]

    def update_map(self, radio_id, *, full=False, track_index=None, waypoint_index=None,
                   full_waypoints=False, latest=False):
        if not self.map.ready:
            return
        operator = self.operators[radio_id]
        nodes = self.items[radio_id]
        profile = self.preferences.profile(radio_id)
        last = operator.latest
        point = None
        if last:
            extra = [f"{name}: {value}{unit}" for name, value, unit in
                     (("Altitudine", last.altitude, " m"), ("Velocità", last.speed_kmh, " km/h"),
                      ("Direzione", last.heading, "°")) if value is not None]
            position = last.position
            point = dict(lat=float(position.latitude), lon=float(position.longitude),
                         time=position.track_time.timestamp(), label=timestamp(position.track_time), extra=extra)
        redraw_track = full or (track_index is not None and track_index != len(operator.track) - 1)
        points = [self.xy(p) for p in operator.track] if redraw_track else None
        append = self.xy(operator.track[track_index]) if track_index is not None and not redraw_track else None
        indexes = range(len(operator.waypoints)) if full or full_waypoints else (
            (waypoint_index,) if waypoint_index is not None else ())
        waypoints = [dict(key=index, coords=self.xy(operator.waypoints[index]),
                          label=nodes.waypoints.child(index).text(),
                          sms=operator.waypoints[index].sms_text,
                          visible=nodes.waypoints.child(index).checkState() == CHECKED)
                     for index in indexes]
        self.map.call("update", dict(id=radio_id, name=profile.name, icon=profile.icon, color=profile.color,
                                     latest=point, positionChanged=latest, track=points, append=append,
                                     waypoints=waypoints, visible=nodes.root.checkState() == CHECKED,
                                     showTrack=nodes.track.checkState() == CHECKED,
                                     showWaypoints=nodes.waypoints.checkState() == CHECKED))

    def focus_item(self, item):
        data = item.data(ROLE)
        if not data:
            return
        radio_id, kind, index = data
        if kind == "map_layer":
            if index in FIXED_WAYPOINTS and self.map_layers[index]["coords"] is None:
                self.edit_fixed_waypoint(item)
            else:
                self.map.call("fitLayer", index)
            return
        operator = self.operators[radio_id]
        if kind == "track":
            self.map.call("fitTrack", radio_id)
        elif kind == "waypoint":
            self.map.call("center", *self.xy(operator.waypoints[index]))
        elif operator.latest:
            self.map.call("center", *self.xy(operator.latest.position))
        else:
            self.diagnostic("Nessuna posizione GPS per questo operatore")

    def follow_selection(self, *_):
        index = self.tree.currentIndex()
        data = index.data(ROLE) if index.isValid() and self.follow.isChecked() else None
        if data and data[0] is None:
            data = None
        self.map.call("follow", data[0] if data else None)
        if data and self.operators[data[0]].latest and self.items[data[0]].root.checkState() == CHECKED:
            self.focus_item(self.items[data[0]].root)

    def tree_menu(self, pos):
        index = self.tree.indexAt(pos)
        if not index.isValid():
            return
        item = self.tree_model.itemFromIndex(index)
        data = item.data(ROLE)
        menu = QMenu(self)
        if not data:
            if item in (self.map_root, self.track_group, self.waypoint_group):
                self.add_map_actions(menu)
                menu.exec(self.tree.viewport().mapToGlobal(pos))
            return
        radio_id, kind, key = data
        if kind == "map_layer":
            fixed = key in FIXED_WAYPOINTS
            if not fixed or self.map_layers[key]["coords"] is not None:
                menu.addAction("Centra sulla mappa", lambda: self.focus_item(item))
            if fixed:
                menu.addAction("Imposta posizione…", lambda: self.edit_fixed_waypoint(item))
            else:
                menu.addAction("Rimuovi dalla mappa", lambda: self.remove_map_layer(item))
            menu.exec(self.tree.viewport().mapToGlobal(pos))
            return
        nodes = self.items[radio_id]
        menu.addAction("Centra sulla mappa", lambda: self.focus_item(nodes.root))
        for label, item in (("traccia", nodes.track), ("waypoint", nodes.waypoints)):
            checked = item.checkState() == CHECKED
            word = "Nascondi" if checked else "Mostra"
            menu.addAction(f"{word} {label}", lambda _=False, node=item, state=checked:
                           node.setCheckState(Qt.CheckState.Unchecked if state else CHECKED))
        menu.addSeparator()
        menu.addAction("Esporta GPX…", lambda: self.export_gpx(radio_id))
        menu.addAction("Modifica anagrafica…", lambda: self.edit_profile(radio_id))
        menu.addAction("Visualizza informazioni…", lambda: self.operator_info(radio_id))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def operator_info(self, radio_id):
        profile = self.preferences.profile(radio_id)
        operator = self.operators[radio_id]
        lines = [profile.name, f"ID radio: {radio_id}", f"Punti traccia: {len(operator.track)}",
                 f"Waypoint: {len(operator.waypoints)}"]
        if operator.latest:
            point = operator.latest.position
            lines.append(f"Ultima posizione: {coordinates(point)} · {timestamp(point.track_time)}")
        if profile.notes:
            lines.extend(("", profile.notes))
        show_text(self, "Informazioni operatore", "\n".join(lines))

    def export_gpx(self, radio_id):
        operator = self.operators[radio_id]
        if not operator.track and not operator.waypoints:
            self.diagnostic("Nessun punto da esportare per questo operatore")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Esporta GPX", f"operatore_{radio_id}.gpx", "GPX (*.gpx)")
        if path:
            destination = Path(path)
            archive_dir = self.preferences.config().gpx_dir.resolve()
            target = destination.resolve()
            legacy = target.parent == archive_dir and target.name.lower().startswith("radio_")
            archived = (target.parent.parent == archive_dir and target.parent.name.isdecimal()
                        and target.name.lower() == f"{target.parent.name}.gpx")
            if legacy or archived:
                QMessageBox.warning(self, "Esportazione GPX", "Scegliere un nome diverso dai file di archivio radio.")
                return
            try:
                export_operator(destination, self.preferences.profile(radio_id).name,
                                operator.track, operator.waypoints)
            except OSError as error:
                QMessageBox.warning(self, "Esportazione GPX", str(error))
            else:
                self.diagnostic(f"GPX esportato in {path}")

    def apply_filters(self, *_):
        self.filtered.apply(self.id_filter.text(), self.name_filter.text(),
                            self.kind_filter.currentData() or "", self.query.text())

    def log_event(self, index):
        return self.log.events[self.filtered.mapToSource(index).row()]

    def activate_log(self, index):
        event = self.log_event(index)
        if event.coordinates:
            self.map.call("center", *(float(value) for value in event.coordinates))
        else:
            self.message_detail(event)

    def message_detail(self, event):
        fields = self.log.values(event)
        lines = [f"{label}: {value}" for label, value in zip(("Tipo", *HEADERS[1:]), fields) if value]
        if event.source_log:
            lines.extend(("", "Riga del decoder", event.source_log.rstrip()))
        if event.packet is not None:
            lines.extend(("", "Pacchetto originale (hex)", event.packet.hex(" ")))
        show_text(self, "Dettaglio comunicazione", "\n".join(lines))

    def log_menu(self, pos):
        index = self.table.indexAt(pos)
        menu = QMenu(self)
        menu.addAction("Copia dati selezionati", self.copy_log)
        if index.isValid():
            menu.addAction("Visualizza dettaglio…", lambda: self.message_detail(self.log_event(index)))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def copy_log(self):
        indexes = self.table.selectedIndexes()
        if not indexes:
            return
        rows = {}
        columns = sorted({index.column() for index in indexes}, key=self.table.horizontalHeader().visualIndex)
        for index in indexes:
            rows.setdefault(index.row(), {})[index.column()] = self.log.values(self.log_event(index))[index.column()]
        stream = io.StringIO()
        csv.writer(stream, dialect="excel-tab").writerows(
            [rows[row].get(column, "") for column in columns] for row in sorted(rows))
        QApplication.clipboard().setText(stream.getvalue())

    def export_log(self):
        path, _ = QFileDialog.getSaveFileName(self, "Esporta log filtrato", "comunicazioni.csv", "CSV (*.csv)")
        if path:
            try:
                with open(path, "w", encoding="utf-8-sig", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(("Tipo", *HEADERS[1:]))
                    writer.writerows(self.log.values(self.log_event(self.filtered.index(i, 0)))
                                     for i in range(self.filtered.rowCount()))
            except OSError as error:
                QMessageBox.warning(self, "Esportazione CSV", str(error))
            else:
                self.diagnostic(f"CSV esportato in {path}")

    def save_setting(self, key, value):
        try:
            self.preferences.store(key, value)
        except OSError as error:
            self.diagnostic(str(error))
            QMessageBox.warning(self, "Preferenze", str(error))
            return False
        return True

    def setup_decoder(self):
        if self.worker is not None or self.closing:
            return False
        dialog = DecoderSetupDialog(self, self.preferences.config().decoder)
        if not dialog.exec():
            return False
        receiver = {**self.preferences.receiver, "decoder": dialog.decoder}
        if not self.save_setting("receiver", receiver):
            return False
        self.preferences.receiver = receiver
        self.statusBar().showMessage("Decoder DSD-neo configurato.", 6000)
        return True

    def options(self):
        dialog = OptionsDialog(self, self.preferences)
        if dialog.exec():
            receiver, options, provider = dialog.result_value
            if self.save_setting("receiver", receiver):
                self.preferences.receiver = receiver
            if self.save_setting("options", options):
                self.preferences.options = options
                self.providers.setCurrentText(provider)
                self.auto_scroll.setChecked(options["auto_scroll"])
                self.map.call("stale", options["stale"])
                self.apply_theme()
            self.show_receiver_state()

    def set_map_local_only(self, enabled):
        if enabled:
            self.map.cancel_download()
        self.map.set_local_only(enabled)
        self.preferences.qt.setValue("map_local_only", enabled)

    def edit_maps(self):
        if self.map.download:
            QMessageBox.information(self, "Anagrafica mappe", "Attendi la fine del download o annullalo.")
            return
        dialog = MapRegistryDialog(self, self.preferences.maps)
        if not dialog.exec():
            return
        sources = dialog.result_value
        if not self.save_setting("maps", [asdict(source) for source in sources]):
            return
        self.preferences.maps = sources
        self.map.set_sources(sources)
        current = self.providers.currentData()
        with QSignalBlocker(self.providers):
            self.providers.clear()
            for source in sources:
                self.providers.addItem(source.name, source.key)
            self.providers.setCurrentIndex(max(0, self.providers.findData(current)))
        self.map.set_provider(self.providers.currentData())

    def edit_channels(self):
        dialog = RecordsDialog(self, self.preferences.channels)
        if dialog.exec() and self.save_setting("channels", [asdict(item) for item in dialog.result_value]):
            self.preferences.channels = dialog.result_value
            self.load_channels()

    def edit_profiles(self):
        dialog = RecordsDialog(self, self.preferences.profiles.values(), profiles=True)
        if dialog.exec():
            self.save_profiles(dialog.result_value)

    def edit_profile(self, radio_id):
        profile = self.preferences.profiles.get(radio_id)
        dialog = RecordDialog(self, profile or self.preferences.profile(radio_id), profile=True,
                              existing_ids=self.preferences.profiles.keys() - {radio_id})
        dialog.number.setReadOnly(True)
        if not profile:
            dialog.name.clear()
        if dialog.exec():
            values = {**self.preferences.profiles, radio_id: dialog.result_value}
            self.save_profiles(values.values())

    def save_profiles(self, profiles):
        if not self.save_setting("profiles", [asdict(profile) for profile in profiles]):
            return
        self.preferences.profiles = {profile.radio_id: profile for profile in profiles}
        for radio_id in self.items:
            self.refresh_operator_profile(radio_id)
        self.log.refresh_profiles()
        self.apply_filters()

    def apply_theme(self):
        dark = self.preferences.options.get("theme") == "Scuro"
        surface, base, alternate, header, border, ink, muted, selection = (
            ("#19232f", "#131d28", "#172331", "#243344", "#34465b", "#e6eef7", "#a9bacd", "#275579") if dark else
            ("#edf2f7", "#ffffff", "#f4f7fb", "#e0e8f1", "#c5d0dc", "#1a293a", "#44576a", "#c6e0f5"))
        focus = "#7ec2f4" if dark else "#24669e"
        palette = QPalette()
        for role, value in (
            ("Window", surface), ("Base", base), ("AlternateBase", alternate),
            ("Button", header), ("Text", ink), ("WindowText", ink), ("ButtonText", ink),
            ("Highlight", selection), ("HighlightedText", ink), ("PlaceholderText", muted),
            ("ToolTipBase", base), ("ToolTipText", ink),
        ):
            palette.setColor(getattr(QPalette.ColorRole, role), QColor(value))
        QApplication.instance().setPalette(palette)
        self.setStyleSheet(f"""
            QToolBar {{ background: {surface}; spacing: 8px; padding: 5px 8px; border-bottom: 1px solid {border}; }}
            QWidget#section, QHeaderView::section {{ background: {header}; }}
            QHeaderView::section {{ padding: 4px 7px; border: 0; border-right: 1px solid {border}; }}
            QSplitter::handle {{ background: {border}; }}
            QSplitter::handle:horizontal {{ width: 5px; }}
            QSplitter::handle:vertical {{ height: 5px; }}
            QTreeView {{ border: 0; background: {base}; }}
            QTreeView::item {{ min-height: 23px; }}
            QTableView {{ border: 0; gridline-color: {border}; }}
            QPushButton, QLineEdit {{ min-height: 22px; padding: 1px 5px; }}
            QPushButton#start {{ font-weight: 700; min-width: 77px; min-height: 28px; }}
            QComboBox {{
                min-height: 30px; padding: 0 4px 0 9px;
                color: {ink}; background: {base}; border: 1px solid {border}; border-radius: 6px;
            }}
            QComboBox:hover, QComboBox:focus, QComboBox:on {{ border-color: {focus}; }}
            QComboBox:disabled {{ color: {muted}; background: {surface}; border-color: {border}; }}
            QComboBox::drop-down {{ subcontrol-origin: border; width: 25px; border: 0; }}
            QComboBox::down-arrow {{ image: none; }}
            QComboBox QAbstractItemView {{
                color: {ink}; background: {base}; border: 1px solid {border};
                selection-color: {ink}; selection-background-color: {selection}; outline: 0;
            }}
            QComboBox QAbstractItemView::item {{ min-height: 24px; padding: 3px 28px 3px 9px; }}
            QMenu {{ background: {base}; color: {ink}; padding: 4px; border: 1px solid {border}; }}
            QMenu::item {{ padding: 7px 22px 7px 10px; border-radius: 4px; }}
            QMenu::item:selected {{ background: {selection}; }}
            QMenu::item:disabled {{ color: {muted}; }}
            QStatusBar {{ background: {base}; }}
            QStatusBar QLabel {{ padding: 1px 5px; color: {muted}; }}
        """)
        self.menu_button.setIcon(icon("Menu", ink))
        self.map.call("theme", dark)

    def closeEvent(self, event):
        if not self.closing:
            buttons = QMessageBox.StandardButton
            message = "Vuoi chiudere RescueTrack?"
            if self.worker is not None:
                message += "\nL’ascolto verrà interrotto."
            if QMessageBox.question(self, "Uscire da RescueTrack", message, buttons.Yes | buttons.No,
                                    buttons.No) != buttons.Yes:
                event.ignore()
                return
            self.closing = True
        if self.worker is not None:
            if self.receiver_state != "stopping":
                self.toggle_receiver()
            event.ignore()
            return
        settings = self.preferences.qt
        for key, value in (
            ("geometry", self.saveGeometry()), ("horizontal", self.horizontal.saveState()),
            ("vertical", self.vertical.saveState()), ("columns", self.table.horizontalHeader().saveState()),
            ("channel", self.channels.currentData() or 0), ("provider", self.providers.currentData()),
        ):
            settings.setValue(key, value)
        self.preferences.options["auto_scroll"] = self.auto_scroll.isChecked()
        self.save_setting("options", self.preferences.options)
        self.decoder_log.close()
        self.map.cancel_download()
        event.accept()
