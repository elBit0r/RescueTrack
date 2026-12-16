"""Consolidation checkpoints and retention for closed decoder captures."""

import json
import logging
import os
from pathlib import Path
import tempfile
import time

from .recordings import WAV_DIRECTORY


CHECKPOINT = "recovered-v1.json"
DECODER_REPORT_VERSION = 2


def capture_files(positions: Path) -> dict:
    files = {}
    for path in (positions, positions.with_name("decoder.log"),
                 positions.with_name("locn-waypoints"), positions.with_name("capture-started-at")):
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        files[path.name] = [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
    return files


def recovered(positions: Path, files: dict, gpx_directory: str) -> bool:
    if positions.name not in files:
        return False
    try:
        checkpoint = json.loads(positions.with_name(CHECKPOINT).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return False
    if not isinstance(checkpoint, dict) or checkpoint.pop("gpx_directory", None) != gpx_directory:
        return False
    version = checkpoint.pop("decoder_report_version", 1)
    if "decoder.log" in files and version != DECODER_REPORT_VERSION:
        return False
    if "decoder.log" not in files:
        # The diagnostic log may already have expired after consolidation.
        checkpoint.pop("decoder.log", None)
    return checkpoint == files


def mark_recovered(positions: Path, files: dict, gpx_directory: str) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=positions.parent,
                                         prefix=".recovered-", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump({**files, "gpx_directory": gpx_directory,
                       "decoder_report_version": DECODER_REPORT_VERSION}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, positions.with_name(CHECKPOINT))
        if hasattr(os, "O_DIRECTORY"):
            fd = os.open(positions.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def prune_captures(captures, config) -> bool:
    """Apply retention while the receiver lock excludes other acquisitions."""
    now = time.time()
    limit = config.capture_retention_mib * 1024**2
    candidates = []
    removed = False
    for capture in captures:
        audio = capture / WAV_DIRECTORY
        files = [(capture / "decoder.log", config.decoder_retention_days)]
        if not audio.is_symlink():
            files.extend((path, config.audio_retention_days) for path in audio.glob("*.wav")
                         if not path.name.startswith("TEMP_"))
        for path, days in files:
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                stat = path.stat()
                if days and stat.st_mtime <= now - days * 86400:
                    path.unlink()
                    removed = True
                elif limit:
                    candidates.append((stat.st_mtime_ns, path, stat.st_size))
            except OSError as error:
                logging.warning("Retention: %s", error)
    total = sum(size for _, _, size in candidates)
    for _, path, size in sorted(candidates):
        if total <= limit:
            break
        try:
            path.unlink()
        except OSError as error:
            logging.warning("Retention: %s", error)
        else:
            total -= size
            removed = True
    return removed
