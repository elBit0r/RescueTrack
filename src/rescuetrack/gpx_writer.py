from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
import os
from pathlib import Path
import tempfile
from typing import Iterable
import xml.etree.ElementTree as ET

from .file_lock import file_lock
from .models import Position
from .tracking import point_key
from .xml_text import xml_text


GPX_NS = "http://www.topografix.com/GPX/1/1"
EXT_NS = "urn:rescuetrack:gpx:1"
EMBEDDED_GPS = f"{{{EXT_NS}}}embedded-gps"
ET.register_namespace("", GPX_NS)
ET.register_namespace("rt", EXT_NS)


def tag(name: str) -> str:
    return f"{{{GPX_NS}}}{name}"


def _load_archive(directory: Path, radio_id: int) -> tuple[Path, ET.Element, ET.Element, bool]:
    path = directory / str(radio_id) / f"{radio_id}.gpx"
    legacy = directory / f"radio_{radio_id}.gpx"
    copy_legacy = not path.exists() and legacy.is_file()
    root, segment = _load(legacy if copy_legacy else path, radio_id)
    return path, root, segment, copy_legacy


def archive(directory: Path, positions: Iterable[Position]) -> tuple[int, int]:
    grouped = defaultdict(list)
    for position in positions:
        grouped[position.radio_id].append(position)
    if not grouped:
        return 0, 0

    directory.mkdir(parents=True, exist_ok=True)
    added = duplicates = 0
    with file_lock(directory / ".archive.lock"):
        for radio_id, group in grouped.items():
            path, root, segment, copy_legacy = _load_archive(directory, radio_id)
            seen = {_point_key(point): point for point in segment}
            waypoint_keys = {_waypoint_key(point) for point in root.findall(tag("wpt"))}
            changed = False
            for position in group:
                # GPX 1.1 uses -180 for the antimeridian and excludes +180.
                longitude = Decimal(-180) if position.longitude == 180 else position.longitude
                key = (position.track_time, position.latitude, longitude)
                point = seen.get(key)
                if point is not None:
                    duplicates += 1
                else:
                    point = ET.SubElement(segment, tag("trkpt"), {
                        "lat": format(position.latitude, "f"),
                        "lon": format(longitude, "f"),
                    })
                    ET.SubElement(point, tag("time")).text = position.track_time.astimezone(UTC).isoformat().replace("+00:00", "Z")
                    seen[key] = point
                    changed = True
                    added += 1
                if position.embedded_gps and not _is_embedded_gps(point):
                    extensions = point.find(tag("extensions"))
                    if extensions is None:
                        extensions = ET.SubElement(point, tag("extensions"))
                    ET.SubElement(extensions, EMBEDDED_GPS)
                    changed = True
                if position.embedded_gps and _insert_waypoint(root, waypoint_keys, _waypoint(position)):
                    changed = True
            if changed:
                segment[:] = sorted(segment, key=_point_key)
            if changed or copy_legacy:
                path.parent.mkdir(exist_ok=True)
                _save(path, root)
    return added, duplicates


def _load(path: Path, radio_id: int) -> tuple[ET.Element, ET.Element]:
    try:
        root = ET.parse(path).getroot()
    except FileNotFoundError:
        root = ET.Element(tag("gpx"), version="1.1", creator="RescueTrack")
        track = ET.SubElement(root, tag("trk"))
        ET.SubElement(track, tag("name")).text = f"Radio {radio_id}"
        return root, ET.SubElement(track, tag("trkseg"))
    except ET.ParseError as error:
        raise ET.ParseError(f"{path}: {error}") from error

    segments = root.findall(f"{tag('trk')}/{tag('trkseg')}")
    if root.tag != tag("gpx") or root.get("version") != "1.1" or len(segments) != 1:
        raise ValueError(f"Archivio GPX inatteso: {path}")
    return root, segments[0]


def _point_key(point: ET.Element) -> tuple[datetime, Decimal, Decimal]:
    stamp = datetime.fromisoformat(point.findtext(tag("time"), ""))
    if point.tag != tag("trkpt") or stamp.tzinfo is None:
        raise ValueError("Punto GPX privo di un orario con fuso")
    return stamp, Decimal(point.attrib["lat"]), Decimal(point.attrib["lon"])


def _is_embedded_gps(point: ET.Element) -> bool:
    return point.find(f"{tag('extensions')}/{EMBEDDED_GPS}") is not None


def _save(path: Path, root: ET.Element) -> None:
    ET.indent(root, space="  ")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp_path = Path(stream.name)
            ET.ElementTree(root).write(stream, encoding="utf-8", xml_declaration=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
        if hasattr(os, "O_DIRECTORY"):
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _waypoint(position: Position) -> ET.Element:
    longitude = -180 if position.longitude == 180 else position.longitude
    point = ET.Element(tag("wpt"), lat=format(position.latitude, "f"),
                       lon=format(longitude, "f"))
    ET.SubElement(point, tag("time")).text = position.track_time.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if position.sms_text:
        ET.SubElement(point, tag("desc")).text = xml_text(position.sms_text)
        ET.SubElement(point, tag("sym")).text = "Letter"
    return point


def _waypoint_key(point: ET.Element):
    return Decimal(point.attrib["lat"]), Decimal(point.attrib["lon"]), point.findtext(tag("time"))


def _insert_waypoint(root: ET.Element, keys: set, point: ET.Element) -> bool:
    key = _waypoint_key(point)
    if key in keys:
        return False
    root.insert(list(root).index(root.find(tag("trk"))), point)
    keys.add(key)
    return True


def archive_waypoints(directory: Path, positions: Iterable[Position], *,
                      replace_tracks: Iterable[Position] = ()) -> None:
    grouped = defaultdict(list)
    for position in positions:
        grouped[position.radio_id].append(_waypoint(position))
    obsolete = defaultdict(set)
    for position in replace_tracks:
        _, latitude, longitude = point_key(position)
        obsolete[position.radio_id].add((position.received_at_utc, latitude, longitude))
    if not grouped:
        return
    directory.mkdir(parents=True, exist_ok=True)
    with file_lock(directory / ".archive.lock"):
        for radio_id, waypoints in grouped.items():
            path, root, segment, copy_legacy = _load_archive(directory, radio_id)
            keys = {_waypoint_key(point) for point in root.findall(tag("wpt"))}
            changed = False
            for point in waypoints:
                if _insert_waypoint(root, keys, point):
                    changed = True
            if obsolete[radio_id]:
                retained = [point for point in segment
                            if _is_embedded_gps(point) or _point_key(point) not in obsolete[radio_id]]
                if len(retained) != len(segment):
                    segment[:] = retained
                    changed = True
            if changed or copy_legacy:
                path.parent.mkdir(exist_ok=True)
                _save(path, root)


def export_operator(path: Path, name: str, track: Iterable[Position],
                    waypoints: Iterable[Position]) -> None:
    export_session(path, [(name, track, waypoints)])


def export_session(path: Path, operators) -> None:
    root = ET.Element(tag("gpx"), version="1.1", creator="RescueTrack")
    for _, _, waypoints in operators:
        root.extend(map(_waypoint, waypoints))
    for name, track, _ in operators:
        if track:
            route = ET.SubElement(root, tag("trk"))
            ET.SubElement(route, tag("name")).text = xml_text(name)
            segment = ET.SubElement(route, tag("trkseg"))
            for position in sorted(track, key=lambda point: point.track_time):
                point = _waypoint(position)
                point.tag = tag("trkpt")
                segment.append(point)
    _save(path, root)
