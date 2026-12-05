import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from soar_bridge.event_names import parse_event_name


@pytest.mark.parametrize("full_name, expected", [
    # The four known types
    ("chest A", ("chest", "A")),
    ("door Red", ("door", "Red")),
    ("switch Blue", ("switch", "Blue")),
    ("potion 1", ("potion", "1")),
    # Type is case-insensitive and lowercased; id keeps its spelling
    ("DOOR Red", ("door", "Red")),
    ("Chest b", ("chest", "b")),
    # Multi-word ids and extra whitespace
    ("door  Big Red ", ("door", "Big Red")),
    # Chests have no id: the bare type is the whole name
    ("chest", ("chest", "chest")),
    ("CHEST", ("chest", "chest")),
    (" Chest ", ("chest", "chest")),
    # Anything else is unknown, with the full name kept
    ("GOAL A", ("unknown", "GOAL A")),
    ("RED SWITCH", ("unknown", "RED SWITCH")),
    ("HEALING", ("unknown", "HEALING")),
    ("door", ("unknown", "door")),
    ("potion", ("unknown", "potion")),
    ("", ("unknown", "")),
])
def test_parse_event_name(full_name, expected):
    assert parse_event_name(full_name) == expected
