"""Supervise acquisition and persist its tracking events."""
import logging
from time import monotonic

from .decoder_adapter import DsdNeoAdapter
from .receiver import ReceiverEvent, listen
from .session import CaptureJournal


def capture(config, session, *, stop, notify, on_recovered, recording=False):
    delay = 1
    active_since = None

    def publish(event):
        nonlocal active_since
        if isinstance(event, ReceiverEvent) and event.state == "active":
            active_since = monotonic()
        notify(event)

    while not stop.is_set():
        active_since = None
        try:
            with session.connect() as database:
                listen(config, DsdNeoAdapter(), stop=stop, notify=publish,
                       journal=CaptureJournal(database), on_recovered=on_recovered, recording=recording)
            return
        except Exception as error:
            if stop.is_set():
                return
            if active_since is not None and monotonic() - active_since >= 600:
                delay = 1
            message = f"{error} Nuovo tentativo tra {delay} s."
            logging.warning("%s", message)
            notify(ReceiverEvent("retrying", message))
        if stop.wait(delay):
            return
        delay = min(delay * 2, 60)
        notify(ReceiverEvent("starting"))
