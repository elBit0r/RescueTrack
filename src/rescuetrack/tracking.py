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
    latest: Communication | None = None
    track_keys: set = field(default_factory=set)
    waypoint_keys: set = field(default_factory=set)

    def update(self, event: Communication):
        """Return the index of a new point, and whether the last fix changed."""
        point = event.position
        if point is None:
            return None, False
        key = point_key(point)
        if event.waypoint:
            if key in self.waypoint_keys:
                return None, False
            self.waypoint_keys.add(key)
            self.waypoints.append(point)
            return len(self.waypoints) - 1, False
        if key in self.track_keys:
            return None, False
        self.track_keys.add(key)
        index = bisect_right(self.track, key, key=point_key)
        self.track.insert(index, point)
        latest = index == len(self.track) - 1
        if latest:
            self.latest = event
        return index, latest
