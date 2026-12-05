"""Format and filter the communication log."""
HEADERS = (
    "Icona", "Ricezione", "ID radio", "Operatore", "Coordinate",
    "Ora GPS (UTC)", "Velocità (km/h)", "Direzione (°)", "Quota (m)",
    "Livello (dBFS)", "SNR (dB)", "RSSI (dBm)", "Destinatario", "Slot", "Dati",
)


def timestamp(value):
    return value.astimezone().strftime("%d/%m/%Y %H:%M:%S") if value else ""


def metadata(event):
    gps_time = event.gps_time_utc or (event.position.gps_time_utc if event.position else None)
    return (gps_time, event.speed_kmh, event.heading, event.altitude,
            event.signal_dbfs, event.snr_db, event.rssi)


def recipient(event):
    if event.target_id is None:
        return "Sconosciuto" if event.kind == "Voce" else ""
    label = {"group": "Gruppo", "radio": "Radio"}.get(event.target_kind)
    return f"{label} {event.target_id}" if label else str(event.target_id)


def values(event, name):
    point = ", ".join(f"{value:.6f}" for value in event.coordinates) if event.coordinates else ""
    gps_time, *measurements = metadata(event)
    return (
        event.kind, timestamp(event.received_at_utc), str(event.radio_id or ""), name, point,
        gps_time.strftime("%d/%m/%Y %H:%M:%S") if gps_time is not None else "",
        *(f"{value:.6f}".rstrip("0").rstrip(".") if value is not None else "" for value in measurements),
        recipient(event), str(event.slot or ""), event.data,
    )


def matches(fields, filters):
    radio_id, name, kind, query = filters
    kind_value, _, id_value, name_value, *_ = fields
    return ((not radio_id or radio_id == id_value)
            and name in name_value.casefold()
            and (not kind or kind == kind_value.casefold())
            and query in " ".join(fields).casefold())
