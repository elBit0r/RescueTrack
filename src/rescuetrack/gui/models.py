from functools import lru_cache

from PyQt6.QtCore import QByteArray, QAbstractTableModel, QModelIndex, QSize, QSortFilterProxyModel, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer


DISPLAY = Qt.ItemDataRole.DisplayRole
SORT = Qt.ItemDataRole.UserRole
HEADERS = (
    "Icona", "Ricezione", "ID radio", "Operatore", "Coordinate",
    "Ora GPS (UTC)", "Velocità (km/h)", "Direzione (°)", "Quota (m)",
    "Livello (dBFS)", "SNR (dB)", "RSSI (dBm)", "Dati",
)
RSSI_COLUMN = HEADERS.index("RSSI (dBm)")
SYMBOLS = {
    "Radio": '<rect x="7" y="7" width="10" height="14" rx="2"/><path d="M10 7V3m0 8h4m-4 4h4"/>',
    "Squadra": '<circle cx="12" cy="7" r="3"/><path d="M5 21v-2a7 7 0 0 1 14 0v2Z"/>',
    "Veicolo": '<path d="M4 17v-3l3-5h10l3 5v3ZM6 17v3m12-3v3M4 14h16"/>',
    "Base": '<path d="M12 5v15M6 20h12M7 10a6 6 0 0 1 10 0M4 7a10 10 0 0 1 16 0"/>',
    "Ripetitore": '<path d="m8 21 4-13 4 13M9 17h6M7 5a7 7 0 0 0 0 8m10-8a7 7 0 0 1 0 8"/><circle cx="12" cy="7" r="2"/>',
    "Traccia": '<path d="m3 17 5-7 5 4 8-8"/>',
    "Waypoint": '<path d="M12 22c-2-4-7-8-7-13a7 7 0 1 1 14 0c0 5-5 9-7 13Z"/><circle cx="12" cy="9" r="2"/>',
    "SMS": '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="m3 8 9 6 9-6"/>',
    "Menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "Start": '<path d="m8 4 12 8-12 8Z" fill="currentColor"/>',
    "Stop": '<rect x="6" y="6" width="12" height="12" fill="currentColor"/>',
    "Attesa": '<path d="M12 4a8 8 0 1 1-8 8m8-3v4l3 2"/>',
    "Errore": '<path d="M12 3 2 21h20ZM12 9v5m0 3v1"/>',
    "Stato": '<circle cx="12" cy="12" r="7" fill="currentColor"/>',
}


@lru_cache(maxsize=256)
def icon(kind, color):
    shape = SYMBOLS.get(kind, SYMBOLS["Radio"]).replace("currentColor", color)
    svg = QByteArray(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><g '
                     f'fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
                     f'stroke-linejoin="round">{shape}</g></svg>'.encode())
    renderer = QSvgRenderer(svg)
    pixmap = QPixmap(QSize(32, 32))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


def timestamp(value):
    return value.astimezone().strftime("%d/%m/%Y %H:%M:%S") if value else ""


def coordinates(point):
    return f"{point.latitude:.6f}, {point.longitude:.6f}" if point else ""


class CommunicationsModel(QAbstractTableModel):
    def __init__(self, preferences):
        super().__init__()
        self.preferences = preferences
        self.events = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.events)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=DISPLAY):
        if role == DISPLAY and orientation == Qt.Orientation.Horizontal:
            return HEADERS[section]
        return super().headerData(section, orientation, role)

    def append(self, event):
        end = len(self.events)
        self.beginInsertRows(QModelIndex(), end, end)
        self.events.append(event)
        self.endInsertRows()

    def clear(self):
        self.beginResetModel()
        self.events.clear()
        self.endResetModel()

    def values(self, event):
        name = self.preferences.profile(event.radio_id).name if event.radio_id else ""
        point = ", ".join(f"{value:.6f}" for value in event.coordinates) if event.coordinates else ""
        gps_time, *measurements = self.metadata(event)
        return (
            event.kind, timestamp(event.received_at_utc), str(event.radio_id or ""), name, point,
            gps_time.strftime("%d/%m/%Y %H:%M:%S") if gps_time is not None else "",
            *(f"{value:.6f}".rstrip("0").rstrip(".") if value is not None else "" for value in measurements),
            event.data,
        )

    @staticmethod
    def metadata(event):
        gps_time = event.gps_time_utc or (event.position.gps_time_utc if event.position else None)
        return (gps_time, event.speed_kmh, event.heading, event.altitude,
                event.signal_dbfs, event.snr_db, event.rssi)

    def data(self, index, role=DISPLAY):
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        event = self.events[row]
        if role == Qt.ItemDataRole.DecorationRole and col == 0:
            profile = self.preferences.profile(event.radio_id)
            return icon("SMS" if event.kind == "SMS" else profile.icon, profile.color)
        if role == DISPLAY:
            if col == RSSI_COLUMN and event.rssi is None:
                return "N/D"
            return self.values(event)[col] if col else ""
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == RSSI_COLUMN and event.rssi is None:
                return "Misura RSSI in dBm non disponibile per questa riga."
            return self.values(event)[col] if col else event.kind
        if role == SORT:
            gps_time, *measurements = self.metadata(event)
            return (event.kind, event.received_at_utc.timestamp() if event.received_at_utc else float("-inf"),
                    event.radio_id or 0, self.values(event)[3].casefold(),
                    event.coordinates or (),
                    gps_time.timestamp() if gps_time else float("-inf"),
                    *(float(value) if value is not None else float("-inf") for value in measurements),
                    event.data.casefold())[col]
        return None

    def refresh_profiles(self):
        if self.events:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.events) - 1, len(HEADERS) - 1))


class LogFilter(QSortFilterProxyModel):
    def __init__(self, source):
        super().__init__()
        self.setSourceModel(source)
        self.setSortRole(SORT)
        self.filters = ("", "", "", "")

    def apply(self, radio_id, name, kind, query):
        self.filters = tuple(value.strip().casefold() for value in (radio_id, name, kind, query))
        self.invalidate()

    def filterAcceptsRow(self, row, parent):
        radio_id, name, kind, query = self.filters
        if not any(self.filters):
            return True
        event = self.sourceModel().events[row]
        values = self.sourceModel().values(event)
        kind_value, _, id_value, name_value, *_ = values
        return ((not radio_id or radio_id == id_value)
                and name in name_value.casefold()
                and (not kind or kind == kind_value.casefold())
                and query in " ".join(values).casefold())

    def lessThan(self, left, right):
        return left.data(SORT) < right.data(SORT)
