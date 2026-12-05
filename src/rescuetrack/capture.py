"""Run an acquisition and persist its tracking events."""
from .decoder_adapter import DsdNeoAdapter
from .models import Communication
from .receiver import ReceiverEvent, listen
from .session import CaptureJournal


def capture(config, session, *, stop, notify, on_recovered):
    try:
        with session.connect() as database:
            def publish(event):
                # GPS rows from positions.tsv are committed by the journal.
                if isinstance(event, Communication) and event.kind == "SMS" and event.position is not None:
                    session.append(database, event)
                notify(event)

            listen(config, DsdNeoAdapter(), stop=stop, notify=publish,
                   journal=CaptureJournal(database), on_recovered=on_recovered)
    except Exception as error:
        notify(ReceiverEvent("error", str(error)))
