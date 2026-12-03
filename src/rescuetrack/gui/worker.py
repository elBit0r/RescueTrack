from threading import Event

from PyQt6.QtCore import QThread, pyqtSignal

from ..decoder_adapter import DsdNeoAdapter
from ..models import Communication
from ..receiver import ReceiverEvent, listen
from ..session import CaptureJournal


class ReceiverWorker(QThread):
    notification = pyqtSignal(object)
    position_recovered = pyqtSignal(object)

    def __init__(self, config, session, parent):
        super().__init__(parent)
        self.config = config
        self.session = session
        self.stop_requested = Event()

    def run(self):
        try:
            with self.session.connect() as database:
                def publish(event):
                    # GPS rows from positions.tsv are committed by the journal.
                    if isinstance(event, Communication) and event.kind == "SMS" and event.position is not None:
                        self.session.append(database, event)
                    self.notification.emit(event)

                listen(self.config, DsdNeoAdapter(), stop=self.stop_requested, notify=publish,
                       journal=CaptureJournal(database), on_recovered=self.position_recovered.emit)
        except Exception as error:
            self.notification.emit(ReceiverEvent("error", str(error)))

    def stop(self):
        self.stop_requested.set()
