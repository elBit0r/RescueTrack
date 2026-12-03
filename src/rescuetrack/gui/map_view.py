import json
import logging
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, QThreadPool, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QMessageBox, QProgressDialog

from ..version import __version__

from .offline_maps import (
    MIN_OFFLINE_ZOOM, SCHEME, LocalTiles, TileDownload, view_tiles,
)


class Bridge(QObject):
    initialized = pyqtSignal()
    coordinates = pyqtSignal(str)
    mapZoom = pyqtSignal(int)
    tile_downloads = pyqtSignal(int)

    @pyqtSlot()
    def ready(self):
        self.initialized.emit()

    @pyqtSlot(int)
    def zoomChanged(self, zoom):
        self.mapZoom.emit(zoom)

    @pyqtSlot(int)
    def tileDownloadsChanged(self, count):
        self.tile_downloads.emit(count)

    @pyqtSlot(float, float)
    def pointer(self, lat, lon):
        self.coordinates.emit(f"{lat:.5f}, {lon:.5f}")

    @pyqtSlot()
    def clearPointer(self):
        self.coordinates.emit("")


class MapPage(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == self.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            logging.warning("Mappa (%s:%d): %s", source, line, message)

    def acceptNavigationRequest(self, url, kind, is_main_frame):
        if kind == self.NavigationType.NavigationTypeLinkClicked:
            if url.scheme() == "https":
                QDesktopServices.openUrl(url)
            return False
        return super().acceptNavigationRequest(url, kind, is_main_frame)


class MapView(QWebEngineView):
    offline_download_state = pyqtSignal(bool, str)
    offline_map_saved = pyqtSignal()

    def __init__(self, tile_directory, settings, sources):
        super().__init__()
        self.tile_directory = tile_directory
        self.saved_views = settings
        self.sources = {}
        self.local_only = settings.value("map_local_only", False, type=bool)
        self.download = None
        self.provider = sources[0].key
        self.zoom = 6
        self.next_tile_request_at = {}
        self.download_pool = QThreadPool(self)
        self.download_pool.setMaxThreadCount(1)
        profile = QWebEngineProfile(QCoreApplication.instance())
        self.destroyed.connect(profile.deleteLater)
        self.local_tiles = LocalTiles(tile_directory, profile)
        profile.installUrlSchemeHandler(SCHEME, self.local_tiles)
        self.set_sources(sources)
        page = MapPage(profile, self)
        self.setPage(page)
        agent = profile.httpUserAgent()
        if not agent.startswith("RescueTrack/"):
            profile.setHttpUserAgent(f"RescueTrack/{__version__} {agent}")
        for option in ("LocalContentCanAccessFileUrls", "LocalContentCanAccessRemoteUrls"):
            self.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute, option), True)
        self.bridge = Bridge(self)
        self.channel = QWebChannel(page)
        self.channel.registerObject("bridge", self.bridge)
        page.setWebChannel(self.channel)
        self.directory = Path(__file__).with_name("map")
        self.ready = False
        self.bridge.initialized.connect(self._ready)
        self.bridge.mapZoom.connect(self._zoom_changed)

    def start(self):
        self.ready = False
        self.bridge.tile_downloads.emit(0)
        self._update_download_state()
        self.load(QUrl.fromLocalFile(str(self.directory / "index.html")))

    def _ready(self):
        self.ready = True

    def call(self, method, *args):
        if self.ready:
            encoded = ", ".join(json.dumps(arg, allow_nan=False) for arg in args)
            self.page().runJavaScript(f"window.consoleMap.{method}({encoded})")

    def coordinates_at(self, pos, callback):
        if not self.ready:
            callback(None)
            return
        zoom = self.zoomFactor()
        self.page().runJavaScript(
            f"window.consoleMap?.coordinatesAt({pos.x() / zoom}, {pos.y() / zoom})",
            callback,
        )

    def set_sources(self, sources):
        self.sources = {source.key: source for source in sources}
        self.local_tiles.sources = {source.cache_key for source in sources}

    def set_provider(self, key):
        source = self.sources[key]
        self.provider = source.key
        self.call("provider", source.cache_key, source.online_url, source.max_zoom,
                  source.attribution, source.attribution_url, self.local_only)
        self._update_download_state()

    def set_local_only(self, enabled):
        self.local_only = enabled
        self.set_provider(self.provider)

    def _zoom_changed(self, zoom):
        self.zoom = zoom
        self._update_download_state()

    def _update_download_state(self):
        if not self.ready:
            hint = "La mappa si sta caricando"
        elif self.download:
            hint = "Scaricamento in corso"
        elif self.local_only:
            hint = "Modalità solo locale attiva"
        elif not self.sources[self.provider].authorized:
            hint = "Download da autorizzare in Anagrafica mappe"
        elif self.zoom < MIN_OFFLINE_ZOOM:
            hint = f"Ingrandisci la zona per scaricarla (zoom {MIN_OFFLINE_ZOOM} o superiore)"
        else:
            self.offline_download_state.emit(
                True, "Salva la vista corrente e aggiorna i tasselli vecchi",
            )
            return
        self.offline_download_state.emit(False, hint)

    def restore_downloaded_view(self, provider):
        view = self.saved_views.value(f"offline_map/{self.sources[provider].cache_key}")
        if isinstance(view, dict):
            self.call("restoreView", view["center"], view["zoom"])

    def download_visible_map(self):
        if (self.ready and not self.download and not self.local_only
                and self.sources[self.provider].authorized and self.zoom >= MIN_OFFLINE_ZOOM):
            self.page().runJavaScript("window.consoleMap.view()", self._download_view)

    def _download_view(self, view):
        if not self.ready or self.download or not isinstance(view, dict):
            return
        source = self.sources[self.provider]
        if (self.local_only or not source.authorized
                or view.get("provider") != source.cache_key or view["zoom"] < MIN_OFFLINE_ZOOM):
            return
        zoom = min(view["zoom"], source.max_zoom)
        title = "Scarica mappa offline"
        try:
            tiles = view_tiles(view, zoom, zoom)
            if not tiles:
                raise ValueError("Sposta la mappa su una zona da scaricare.")
        except ValueError as error:
            QMessageBox.warning(self, title, str(error))
            return
        worker = TileDownload(
            self.tile_directory, source, tiles, self.page().profile().httpUserAgent(),
            self.next_tile_request_at,
        )
        progress = QProgressDialog(
            f"Salvataggio della mappa visibile da {source.name}",
            "Annulla", 0, len(tiles), self,
        )
        progress.setWindowTitle(title)
        progress.setAutoClose(False)
        progress.setMinimumDuration(0)
        progress.canceled.connect(worker.cancelled.set)
        worker.signals.progress.connect(progress.setValue)
        worker.signals.finished.connect(self._download_finished)
        self.download = worker, progress, view
        self._update_download_state()
        progress.setValue(0)
        self.download_pool.start(worker)

    def _download_finished(self, error):
        worker, progress, view = self.download
        cancelled = worker.cancelled.is_set()
        self.download = None
        self._update_download_state()
        progress.hide()
        progress.deleteLater()
        self.call("refreshTiles", worker.source.cache_key)
        if cancelled:
            return
        title = "Scarica mappa offline"
        if error:
            QMessageBox.warning(self, title, f"Download interrotto. Puoi riavviarlo dalla stessa vista.\n\n{error}")
            return
        self.saved_views.setValue(f"offline_map/{worker.source.cache_key}", {
            "center": view["center"], "zoom": view["zoom"],
        })
        if self.provider == worker.source.key:
            self.saved_views.setValue("provider", worker.source.key)
        self.saved_views.sync()
        self.offline_map_saved.emit()

    def cancel_download(self):
        if self.download:
            self.download[0].cancelled.set()
