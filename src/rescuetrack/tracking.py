from bisect import bisect_right
from dataclasses import dataclass, field
from decimal import Decimal

from .models import Communication, Position


def point_key(point: Position):
    lon = Decimal(-180) if point.longitude == 180 else point.longitude
    return point.track_time, point.latitude, lon


@dataclass
class Operator:
    track: list[Position] = field(default_factory=list)
    waypoints: list[Position] = field(default_factory=list)
    track_keys: set = field(default_factory=set)
    waypoint_keys: set = field(default_factory=set)

    def update(self, event: Communication):
        point = event.position
        if point is None:
            return
        key = point_key(point)
        if (event.waypoint or point.embedded_gps) and key not in self.waypoint_keys:
            self.waypoint_keys.add(key)
            self.waypoints.append(point)
        if key in self.track_keys:
            return
        self.track_keys.add(key)
        index = bisect_right(self.track, key, key=point_key)
        self.track.insert(index, point)
