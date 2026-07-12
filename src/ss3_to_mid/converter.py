from __future__ import annotations

from pathlib import Path

from .midi import write_midi_file
from .ss3 import events_from_ss3


def convert_ss3_to_midi(
    input_file: str | Path,
    output_file: str | Path,
    *,
    include_muted: bool = False,
    division: int = 480,
) -> None:
    events = events_from_ss3(input_file, include_muted=include_muted)
    write_midi_file(events, output_file, division=division)
