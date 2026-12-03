import re


_INVALID_XML_CHAR = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def xml_text(value: str) -> str:
    """Replace characters outside the XML 1.0 Char production."""
    return _INVALID_XML_CHAR.sub("\ufffd", value)
