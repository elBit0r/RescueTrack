"""Read DMR voice link control from DSD-neo diagnostics."""

import re

from .models import Communication


BURST = re.compile(r"\bDMR\b.*\|\s*(VLC|TLC|VC(?:[1-6])?\*?)\b")
SYNC_SLOT = re.compile(r"\[SLOT([12])\]")
LINK = re.compile(
    r"^SLOT ([12])\s+TGT=([0-9]{1,8}) SRC=([0-9]{1,8})"
    r"(?:\s+FLCO=0x([0-9A-Fa-f]{2})\b)?(.*)$"
)
TERMINATOR = re.compile(r"^SLOT ([12])\s+Data Terminator \(TD_LC\)")
BAD_LINK = re.compile(r"(?:CRC|FEC|checksum) ERR|\bRAS\b", re.IGNORECASE)


class VoiceCalls:
    def __init__(self):
        self.active = {}
        self.spoken = set()
        self.burst = None

    def sync(self, line):
        match = BURST.search(line)
        self.burst = match[1] if match and not BAD_LINK.search(line) else None
        if slot := SYNC_SLOT.search(line):
            slot = int(slot[1])
            if self.burst == "TLC":
                self.end(slot)
            elif self.burst and self.burst.startswith("VC") and self.burst != "VLC":
                self.spoken.add(slot)
        elif self.burst and self.burst.startswith("VC") and self.burst != "VLC":
            # Direct/mono diagnostics have no bracketed slot on the sync line.
            if len(self.active) == 1:
                self.spoken.update(self.active)

    def end(self, slot):
        self.active.pop(slot, None)
        self.spoken.discard(slot)

    def feed(self, line, received):
        if line == "Sync: no sync":
            self.active.clear()
            self.spoken.clear()
            self.burst = None
            return None
        if self.burst is None or received is None or BAD_LINK.search(line):
            return None
        line = line.strip()
        match = LINK.fullmatch(line)
        if self.burst == "TLC":
            if terminator := match or TERMINATOR.match(line):
                self.end(int(terminator[1]))
            return None
        if match is None:
            return None
        slot, target, source = map(int, match.groups()[:3])
        opcode, description = match.groups()[3:]
        if opcode is not None:
            kind = {"00": "group", "03": "radio"}.get(opcode)
        elif re.search(r"\bGroup Call\b", description):
            kind = "group"
        elif re.search(r"\b(?:Private|Individual|Indiv) Call\b", description):
            kind = "radio"
        else:
            kind = None
        if kind is None or not (0 <= source <= 0xFFFFFF and 0 <= target <= 0xFFFFFF):
            return None
        identity = (source, target, kind)
        if self.burst == "VLC" and slot in self.spoken:
            self.end(slot)
        if self.active.get(slot) == identity:
            return None
        self.active[slot] = identity
        if self.burst != "VLC":
            self.spoken.add(slot)
        return Communication(source or None, received, "Voce", "", source_log=line,
                             target_id=target or None, target_kind=kind, slot=slot)
