from dataclasses import replace
from uuid import uuid4

from PyQt6.QtWidgets import (
    QCheckBox, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTabWidget, QWidget,
)

from ..maps import MapSource, PublicOSMOfflineError
from .dialogs import FormDialog


class MapForm(QWidget):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.public_osm_test_confirmed = source.public_osm_test_confirmed
        form = QFormLayout(self)
        self.name = QLineEdit(source.name)
        self.online = QLineEdit(source.online_url)
        self.offline = QLineEdit(source.offline_url)
        self.offline.setPlaceholderText("Usa l’URL online se lasciato vuoto")
        self.zoom = QSpinBox()
        self.zoom.setRange(1, 20)
        self.zoom.setValue(source.max_zoom)
        self.attribution = QLineEdit(source.attribution)
        self.link = QLineEdit(source.attribution_url)
        self.authorized = QCheckBox("Autorizzato al download dei tasselli")
        self.authorized.setChecked(source.authorized)
        self.authorized.setToolTip("Spunta solo se il gestore consente il download per uso offline.")
        self.online.textChanged.connect(self.reset_authorization)
        self.offline.textChanged.connect(self.reset_authorization)
        form.addRow("Nome", self.name)
        form.addRow("URL tasselli online", self.online)
        form.addRow("URL tasselli offline", self.offline)
        form.addRow("Zoom massimo nativo", self.zoom)
        form.addRow("Attribuzione", self.attribution)
        form.addRow("Link di attribuzione (HTTPS)", self.link)
        form.addRow(self.authorized)

    def reset_authorization(self, _):
        self.public_osm_test_confirmed = False
        self.authorized.setChecked(False)

    def value(self):
        return replace(
            self.source, name=self.name.text().strip(), online_url=self.online.text().strip(),
            offline_url=self.offline.text().strip(), max_zoom=self.zoom.value(),
            attribution=self.attribution.text().strip(), attribution_url=self.link.text().strip(),
            authorized=self.authorized.isChecked(),
            public_osm_test_confirmed=self.authorized.isChecked() and self.public_osm_test_confirmed,
        )


class MapRegistryDialog(FormDialog):
    def __init__(self, parent, sources):
        super().__init__(parent, "Anagrafica mappe")
        self.tabs = QTabWidget()
        self.layout.addWidget(self.tabs)
        for source in sources:
            self.add_source(source)
        actions = QHBoxLayout()
        add = QPushButton("Aggiungi mappa")
        add.clicked.connect(self.add_map)
        actions.addWidget(add)
        self.remove = QPushButton("Rimuovi mappa")
        self.remove.clicked.connect(self.remove_map)
        self.remove.setEnabled(self.tabs.count() > 1)
        actions.addWidget(self.remove)
        actions.addStretch()
        self.layout.addLayout(actions)
        self.buttons()
        self.resize(690, 360)

    def add_source(self, source):
        form = MapForm(source)
        index = self.tabs.addTab(form, source.name)
        form.name.textChanged.connect(lambda name: self.tabs.setTabText(
            self.tabs.indexOf(form), name.strip() or "Nuova mappa",
        ))
        return index

    def add_map(self):
        source = MapSource(uuid4().hex, "Nuova mappa", "", 19, "", "")
        self.tabs.setCurrentIndex(self.add_source(source))
        self.remove.setEnabled(True)

    def remove_map(self):
        if self.tabs.count() > 1:
            form = self.tabs.currentWidget()
            self.tabs.removeTab(self.tabs.currentIndex())
            form.deleteLater()
            self.remove.setEnabled(self.tabs.count() > 1)

    def validate(self):
        sources = []
        names = set()
        public_osm_tabs = []
        for index in range(self.tabs.count()):
            source = self.tabs.widget(index).value()
            try:
                if source.name.casefold() in names:
                    raise ValueError("Il nome della mappa è già in uso.")
                source.validate()
            except PublicOSMOfflineError:
                public_osm_tabs.append(index)
            except ValueError as error:
                self.tabs.setCurrentIndex(index)
                QMessageBox.warning(self, "Dati non validi", str(error))
                return
            sources.append(source)
            names.add(source.name.casefold())

        if public_osm_tabs:
            self.tabs.setCurrentIndex(public_osm_tabs[0])
            choice = QMessageBox.question(
                self, "Download offline di OpenStreetMap",
                "Il server pubblico OpenStreetMap vieta il download offline. "
                "Questa opzione va usata solo a scopo di test.\n\n"
                "Sì abilita comunque il download dal server pubblico. "
                "No torna alla scheda della mappa per inserire l’URL di una fonte autorizzata.\n\n"
                "Vuoi abilitare il download per i test?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                self.tabs.currentWidget().offline.setFocus()
                return
            for index in public_osm_tabs:
                sources[index] = replace(sources[index], public_osm_test_confirmed=True)

        self.result_value = sources
        self.accept()
