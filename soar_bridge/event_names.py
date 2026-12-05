from typing import Tuple

from soar_bridge.config import EVENT_CLASSES, UNNAMED_EVENT_CLASSES

UNKNOWN_CLASS = "unknown"


def parse_event_name(full_name: str) -> Tuple[str, str]:
    """
    Splits an RPG Maker event name of the form "<type> <id>" into (class, name).

    The type is matched case-insensitively against EVENT_CLASSES and returned lowercased;
    the id keeps its original spelling:
        "door Red"  -> ("door", "Red")
        "DOOR Red"  -> ("door", "Red")
    Types in UNNAMED_EVENT_CLASSES have no id, so their name is the type itself:
        "chest"     -> ("chest", "chest")
    Anything that doesn't fit the pattern is ("unknown", <full name>):
        "HEALING"   -> ("unknown", "HEALING")
        "door"      -> ("unknown", "door")
    """
    full_name = str(full_name).strip()
    parts = full_name.split(maxsplit=1)
    if len(parts) == 1 and parts[0].lower() in UNNAMED_EVENT_CLASSES:
        cls = parts[0].lower()
        return cls, cls
    if len(parts) == 2 and parts[0].lower() in EVENT_CLASSES:
        return parts[0].lower(), parts[1].strip()
    return UNKNOWN_CLASS, full_name
