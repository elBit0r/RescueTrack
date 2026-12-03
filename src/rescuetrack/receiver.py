from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from decimal import InvalidOperation
from functools import partial
import logging
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
from threading import Event
from typing import BinaryIO, Callable
from xml.etree.ElementTree import ParseError

from .config import Config
from .decoder_adapter import DecoderAdapter
from .decoder_diagnostics import DsdNeoDiagnostics
from .file_lock import file_lock
from .gpx_writer import archive, archive_waypoints
from .models import Communication, Position
from .session import CaptureJournal
from .tracking import point_key


@dataclass(frozen=True)
class ReceiverEvent:
    state: str
    message: str = ""


ReceiverSink = Callable[[ReceiverEvent | Communication], None]
PositionSink = Callable[[Communication, int], bool | None]
GPX_RADIO_ERRORS = (OSError, ValueError, ParseError, KeyError, TypeError, InvalidOperation)


class ArchiveBatchError(ValueError):
    """Some or all radio archives in an import could not be updated."""

    def __init__(self, message: str, *, partial: bool):
        super().__init__(f"Salvataggio GPX parziale: {message}" if partial else message)
        self.partial = partial


def _drain(stream: BinaryIO, adapter: DecoderAdapter, output: Path, *,
           final: bool, notify: ReceiverSink | None = None,
           classify: Callable[[Communication], Communication] | None = None,
           record: PositionSink | None = None,
           pending: dict[int, tuple[int, Communication]] | None = None,
           reconcile: Callable[[Communication], None] | None = None,
           repair_tracks: bool = False,
           live: bool = False) -> None:
    tracks: dict[int, list[Position]] = defaultdict(list)
    waypoints: dict[int, list[Position]] = defaultdict(list)
    rejected = 0
    ready = {}
    if pending and classify:
        for offset, (end, event) in list(pending.items()):
            event = classify(event)
            if event.waypoint or final:
                ready[offset] = end, event
                del pending[offset]
    decode = getattr(adapter, "decode", None)
    while True:
        offset = stream.tell()
        line = stream.readline()
        if not line:
            break
        if not line.endswith(b"\n") and not final:
            stream.seek(offset)
            break
        if line.split(b"\t", 1)[0].strip().lower() == b"date":
            continue
        event = None
        try:
            if not line.endswith(b"\n"):
                raise ValueError("ultima riga incompleta")
            source = line.decode("ascii")
            if decode and (notify or classify or record):
                event = decode(source)
                if classify:
                    event = classify(event)
            else:
                position = adapter.parse(source)
                event = Communication(position.radio_id, position.received_at_utc,
                                      "GPS", "GPS", position, source)
        except (ValueError, OverflowError) as error:
            rejected += 1
            logging.warning("%s (byte %d): %s", stream.name, offset, error)
            if notify:
                notify(event if event is not None else Communication(
                    None, None, "Riga scartata", str(error), source_log=line.decode("ascii", errors="replace"),
                ))
                notify(ReceiverEvent("decode_error", str(error)))
            continue
        if (pending is not None and not final and not event.waypoint
                and DsdNeoDiagnostics.is_locn_candidate(event)):
            pending[offset] = stream.tell(), event
            continue
        ready[offset] = stream.tell(), event

    locn_events: dict[int, list[Communication]] = defaultdict(list)
    for offset, (end, event) in sorted(ready.items()):
        if event.position is not None:
            if record:
                record(event, end)
            (waypoints if event.waypoint else tracks)[event.position.radio_id].append(event.position)
            if repair_tracks and event.waypoint:
                locn_events[event.position.radio_id].append(event)
        if notify:
            notify(event)
        if event.position is None and (event.kind == "GPS non valido" or notify is None):
            rejected += 1
            logging.warning("%s (byte %d): %s", stream.name, offset, event.data)
            if notify:
                notify(ReceiverEvent("decode_error", event.data))
    added = duplicates = saved = 0
    errors = []
    for radio_id in dict.fromkeys((*tracks, *waypoints)):
        track_keys = {point_key(point) for point in tracks.get(radio_id, ())}
        reclassified = []
        for event in locn_events[radio_id]:
            point = event.position
            _, latitude, longitude = point_key(point)
            if (point.received_at_utc, latitude, longitude) not in track_keys:
                reclassified.append(event)
                if reconcile:
                    reconcile(event)
        try:
            count, repeated = archive(output, tracks.get(radio_id, ()))
            added += count
            duplicates += repeated
            archive_waypoints(output, waypoints.get(radio_id, ()),
                              replace_tracks=(event.position for event in reclassified))
            saved += 1
        except GPX_RADIO_ERRORS as error:
            errors.append(f"Radio {radio_id}: {error}")
    if added or duplicates or rejected:
        logging.info("Punti aggiunti %d, duplicati %d, righe scartate %d", added, duplicates, rejected)
    if errors:
        message = "\n".join(errors)
        partial = bool(saved or added)
        if notify:
            notify(ReceiverEvent("gpx_partial" if partial else "gpx_error", message))
        elif live:
            logging.error("%s", ArchiveBatchError(message, partial=partial))
        else:
            raise ArchiveBatchError(message, partial=partial)
    elif notify and saved:
        notify(ReceiverEvent("gpx_saved"))


def import_log(path: Path, adapter: DecoderAdapter, output: Path, *,
               classify_locn: bool = True, record: PositionSink | None = None,
               reconcile: Callable[[Communication], None] | None = None) -> None:
    with ExitStack() as stack:
        stream = stack.enter_context(path.open("rb"))
        classify = None
        diagnostic = path.with_name("decoder.log")
        if classify_locn and path.name == "positions.tsv" and diagnostic.is_file():
            reader = DsdNeoDiagnostics(stack.enter_context(diagnostic.open("rb")), report_limit=None)
            reader.poll(lambda event: None)
            classify = reader.enrich
        _drain(stream, adapter, output, final=True, classify=classify, record=record,
               repair_tracks=classify is not None, reconcile=reconcile)


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(process.pid, signal.SIGINT)
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        try:
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def listen(config: Config, adapter: DecoderAdapter, *,
           stop: Event | None = None, notify: ReceiverSink | None = None,
           journal: CaptureJournal | None = None,
           on_recovered: Callable[[Communication], None] | None = None) -> None:
    raw_dir = config.raw_dir.resolve()
    raw_dir.mkdir(parents=True, exist_ok=True)
    env = {key: value for key, value in os.environ.items() if not key.startswith("DSD_NEO_")}
    env.update(TZ="UTC", LC_ALL="C")
    stop = stop or Event()
    with ExitStack() as stack:
        try:
            stack.enter_context(file_lock(raw_dir / ".receiver.lock", wait=False))
        except BlockingIOError as error:
            raise ValueError("Acquisizione già attiva per questa cartella raw") from error
        offsets = journal.offsets() if journal is not None else {}
        tracking_reconciled = False

        def reconcile(event: Communication) -> None:
            nonlocal tracking_reconciled
            if journal.reconcile_locn(event):
                tracking_reconciled = True

        def recover(path: Path, event: Communication, offset: int) -> None:
            if journal is not None and offset > offsets[path]:
                if journal.record(path, event, offset) and on_recovered:
                    on_recovered(event)

        for old_log in sorted(set(raw_dir.glob("capture-*/positions.tsv")) | offsets.keys()):
            if stop.is_set():
                return
            try:
                import_log(old_log, adapter, config.gpx_dir,
                           classify_locn=old_log.with_name("locn-waypoints").is_file(),
                           record=partial(recover, old_log) if old_log in offsets else None,
                           reconcile=reconcile if old_log in offsets else None)
            except ArchiveBatchError as error:
                if notify:
                    notify(ReceiverEvent("gpx_partial" if error.partial else "gpx_error", str(error)))
                else:
                    logging.error("%s", error)
            except (OSError, ValueError, ParseError) as error:
                if notify is None:
                    raise
                notify(ReceiverEvent("gpx_error", str(error)))
        if tracking_reconciled and notify:
            notify(ReceiverEvent("tracking_reconciled"))
        if stop.is_set():
            return
        session = Path(tempfile.mkdtemp(prefix="capture-", dir=raw_dir))
        (session / "locn-waypoints").touch()
        positions = session / "positions.tsv"
        positions.touch(mode=0o600)
        diagnostic = session / "decoder.log"
        command = adapter.command(config, positions)
        stream = stack.enter_context(positions.open("rb"))
        decoder_log = stack.enter_context(diagnostic.open("wb"))
        diagnostics = stack.enter_context(diagnostic.open("rb"))
        if journal is not None:
            journal.register(positions)
        if notify is not None:
            notify(ReceiverEvent("decoder_log", str(diagnostic)))
        process_options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                           if os.name == "nt" else {"start_new_session": True})
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=decoder_log, stderr=subprocess.STDOUT,
                env=env, **process_options,
            )
        except FileNotFoundError as error:
            raise ValueError(f"Eseguibile decoder non trovato: {command[0]}") from error
        logging.info("Ascolto di %s Hz. Log del decoder in %s", config.frequency_hz, diagnostic)
        started_at = time.monotonic()
        ready = False
        diagnostic_reader = DsdNeoDiagnostics(diagnostics, report_limit=None)
        pending = {}

        def publish_diagnostic(event: Communication) -> None:
            if event.kind == "SMS":
                logging.info("SMS DMR %s [%s]: %s", event.radio_id,
                             event.received_at_utc.isoformat(), event.data)
                if event.position:
                    try:
                        archive_waypoints(config.gpx_dir, [event.position])
                    except GPX_RADIO_ERRORS as error:
                        message = f"Radio {event.radio_id}: {error}"
                        if notify:
                            notify(ReceiverEvent("gpx_error", message))
                        else:
                            logging.error("%s", message)
                    else:
                        if notify:
                            notify(ReceiverEvent("gpx_saved"))
            if notify:
                notify(event)

        def drain(final: bool) -> None:
            def record(event: Communication, offset: int) -> bool:
                # Later voice fixes can be saved without skipping a pending LOCN on restart.
                checkpoint = min(offset, min(pending, default=offset))
                return journal.record(positions, event, offset, checkpoint=checkpoint)

            _drain(stream, adapter, config.gpx_dir, final=final, notify=notify,
                   classify=diagnostic_reader.enrich, record=record if journal is not None else None,
                   pending=pending, live=True)
            if journal is not None:
                journal.advance(positions, min(pending, default=stream.tell()))

        try:
            while process.poll() is None and not stop.is_set():
                diagnostic_reader.poll(publish_diagnostic)
                if notify:
                    if diagnostic_reader.ready and not ready:
                        ready = True
                        notify(ReceiverEvent("active", str(diagnostic)))
                    elif not ready and time.monotonic() - started_at > 20:
                        raise ValueError(f"Avvio RTL-SDR non confermato. Consultare {diagnostic}")
                drain(final=False)
                stop.wait(0.25)
        except KeyboardInterrupt:
            stop.set()
        finally:
            _stop(process)
            diagnostic_reader.poll(publish_diagnostic)
            drain(final=True)
        if not stop.is_set():
            raise ValueError(f"Decoder terminato (codice {process.returncode}). Consultare {diagnostic}")
