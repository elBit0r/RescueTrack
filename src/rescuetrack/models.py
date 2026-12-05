from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Position:
    radio_id: int
    latitude: Decimal
    longitude: Decimal
    received_at_utc: datetime
    gps_time_utc: datetime | None = None
    sms_text: str | None = None
    embedded_gps: bool = False

    @property
    def track_time(self) -> datetime:
        return self.gps_time_utc or self.received_at_utc


@dataclass(frozen=True)
class Communication:
    radio_id: int | None
    received_at_utc: datetime | None
    kind: str
    data: str
    position: Position | None = None
    source_log: str | None = None
    speed_kmh: Decimal | None = None
    heading: Decimal | None = None
    altitude: Decimal | None = None
    waypoint: bool = False
    rssi: float | None = None
    anonymous_coordinates: tuple[Decimal, Decimal] | None = None
    gps_time_utc: datetime | None = None
    signal_dbfs: float | None = None
    snr_db: float | None = None
    target_id: int | None = None
    target_kind: str | None = None
    slot: int | None = None
    communication_id: int | None = field(default=None, compare=False)
    capture: str | None = field(default=None, compare=False)

    @property
    def coordinates(self) -> tuple[Decimal, Decimal] | None:
        if self.position:
            return self.position.latitude, self.position.longitude
        return self.anonymous_coordinates
