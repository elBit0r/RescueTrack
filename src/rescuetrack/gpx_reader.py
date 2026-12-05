import xml.etree.ElementTree as ET

from .gpx_writer import GPX_NS


def parse_coordinates(latitude, longitude):
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Inserire latitudine e longitudine in gradi decimali.") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Latitudine tra −90 e 90 e longitudine tra −180 e 180.")
    return lat, lon


def read_overlay(source):
    root = ET.parse(source).getroot()
    namespace, _, name = root.tag.rpartition("}")
    if name != "gpx" or namespace not in ("", "{" + GPX_NS, "{http://www.topografix.com/GPX/1/0"):
        raise ValueError("Il file selezionato non è un documento GPX.")
    prefix = namespace + "}" if namespace else ""
    segments = []
    for parent_path, point_tag in (
        (f"{prefix}trk/{prefix}trkseg", f"{prefix}trkpt"),
        (f"{prefix}rte", f"{prefix}rtept"),
    ):
        for parent in root.findall(parent_path):
            points = [parse_coordinates(point.get("lat"), point.get("lon"))
                      for point in parent.findall(point_tag)]
            if points:
                segments.append(points)
    waypoints = [parse_coordinates(point.get("lat"), point.get("lon"))
                 for point in root.findall(f"{prefix}wpt")]
    if not segments and not waypoints:
        raise ValueError("Il file GPX non contiene tracce, rotte o waypoint.")
    return segments, waypoints
