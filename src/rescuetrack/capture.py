"""Run an acquisition and persist its tracking events."""
from .decoder_adapter import DsdNeoAdapter
from .receiver import ReceiverEvent, listen
from .session import CaptureJournal


def capture(config, session, *, stop, notify, on_recovered):
    try:
        with session.connect() as database:
            listen(config, DsdNeoAdapter(), stop=stop, notify=notify,
                   journal=CaptureJournal(database), on_recovered=on_recovered)
    except Exception as error:
        notify(ReceiverEvent("error", str(error)))
