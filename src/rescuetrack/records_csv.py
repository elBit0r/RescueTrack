import csv
import re
from dataclasses import asdict

from .catalog import Channel, Profile, PROFILE_ICONS


PROFILE_COLUMNS = ("radio_id", "name", "notes", "icon", "color")
CHANNEL_COLUMNS = ("name", "frequency_hz", "notes")


def parse_records(stream, *, profiles):
    columns = PROFILE_COLUMNS if profiles else CHANNEL_COLUMNS
    header_line = stream.readline()
    stream.seek(0)
    delimiter = ";" if ";" in header_line else ","
    reader = csv.reader(stream, delimiter=delimiter, strict=True)
    records = []
    seen_numbers = set()
    try:
        header = [field.strip() for field in next(reader, [])]
        if len(header) != len(columns) or set(header) != set(columns):
            raise ValueError(f"Colonne richieste: {', '.join(columns)}.")
        for fields in reader:
            if not fields:
                continue
            if len(fields) != len(header):
                raise ValueError(f"Sono attese {len(header)} colonne.")
            values = dict(zip(header, fields))
            if not values["name"].strip() or len(values["name"]) > 200:
                raise ValueError("Nome: inserire da 1 a 200 caratteri.")
            if len(values["notes"]) > 2000:
                raise ValueError("Note: sono ammessi fino a 2000 caratteri.")
            if profiles:
                radio_id = read_integer(values["radio_id"], 0xFFFFFF, "ID radio")
                if radio_id in seen_numbers:
                    raise ValueError(f"L’ID radio {radio_id} è duplicato.")
                if values["icon"] not in PROFILE_ICONS:
                    raise ValueError(f"Icona non valida. Valori ammessi: {', '.join(PROFILE_ICONS)}.")
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", values["color"]):
                    raise ValueError("Il colore deve avere il formato #RRGGBB.")
                seen_numbers.add(radio_id)
                values["radio_id"] = radio_id
                records.append(Profile(**values))
            else:
                frequency = read_integer(values.pop("frequency_hz"), 2**32 - 1, "Frequenza in Hz")
                if frequency in seen_numbers:
                    raise ValueError(f"Frequenza in Hz: {frequency} è già presente.")
                seen_numbers.add(frequency)
                records.append(Channel(frequency=frequency, **values))
    except (csv.Error, ValueError) as error:
        raise ValueError(f"Riga {max(1, reader.line_num)}: {error}") from error
    return records


def read_integer(value, maximum, label):
    raw = value.strip()
    if not re.fullmatch(r"[0-9]{1,10}", raw) or not 1 <= int(raw) <= maximum:
        raise ValueError(f"{label}: inserire un intero da 1 a {maximum}.")
    return int(raw)


def render_records(stream, records, *, profiles):
    columns = PROFILE_COLUMNS if profiles else CHANNEL_COLUMNS
    writer = csv.DictWriter(stream, fieldnames=columns, delimiter=";")
    writer.writeheader()
    for record in records:
        values = asdict(record)
        if not profiles:
            values["frequency_hz"] = values.pop("frequency")
        writer.writerow(values)
