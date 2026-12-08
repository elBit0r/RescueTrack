from contextlib import nullcontext
from io import BytesIO
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from rescuetrack.capture import capture
from rescuetrack.decoder_diagnostics import DsdNeoDiagnostics
from rescuetrack.receiver import ReceiverEvent


class CaptureRecoveryTests(TestCase):
    def test_backoff_is_capped_and_stop_cancels_pending_restart(self):
        stop = Event()
        delays = []
        events = []
        session = Mock()
        session.connect.return_value = nullcontext()

        def wait(delay):
            delays.append(delay)
            if len(delays) == 8:
                stop.set()
            return stop.is_set()

        with patch.object(stop, "wait", side_effect=wait), patch(
            "rescuetrack.capture.listen", side_effect=ValueError("decoder terminato")
        ) as listen, self.assertLogs(level="WARNING"):
            capture(None, session, stop=stop, notify=events.append, on_recovered=None)

        self.assertEqual(delays, [1, 2, 4, 8, 16, 32, 60, 60])
        self.assertEqual(listen.call_count, len(delays))
        self.assertEqual(events[-1], ReceiverEvent("retrying", "decoder terminato Nuovo tentativo tra 60 s."))

    def test_sync_activity_counts_repeated_timestamps_and_ignores_no_sync(self):
        stream = BytesIO(
            b"20:10:02 Sync: +DMR MS/DM MODE/MONO\n"
            b"20:10:02 Sync: +DMR MS/DM MODE/MONO\n"
            b"20:10:02 Sync: no sync\n"
            b"Sync: no sync\n"
        )
        diagnostics = DsdNeoDiagnostics(stream)
        with patch("rescuetrack.decoder_diagnostics.monotonic", side_effect=[10, 11]) as clock:
            diagnostics.poll(Mock())
        self.assertEqual(clock.call_count, 2)
        self.assertEqual(diagnostics.last_sync_at, 11)
