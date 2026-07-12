from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Ss3Field:
    tag: int
    length: int
    value: bytes


@dataclass(frozen=True)
class Ss3Track:
    index: int
    track_id: int
    offset: int
    data_start: int
    data_end: int
    fields: list[Ss3Field]
    remainder_offset: int | None
    remainder_length: int
    payload: bytes


@dataclass(frozen=True)
class Ss3File:
    file: str
    header_fields: list[Ss3Field]
    header_sections: list["Ss3HeaderSection"]
    tracks: list[Ss3Track]


@dataclass(frozen=True)
class Ss3HeaderSection:
    offset: int
    measure_index: int
    kind: int
    flag: int
    label: str


@dataclass(frozen=True)
class RawRecord:
    offset: int
    delta: int
    field1: int
    field2: int
    field3: int
    field4: int
    field5: int


@dataclass(frozen=True)
class ClassifiedRecord:
    offset: int
    delta: int
    field1: int
    field2: int
    field3: int
    field4: int
    field5: int
    kind: Literal[
        "control_change",
        "program_change",
        "pitch_bend",
        "note_candidate",
        "rest_or_gap",
        "end",
        "tempo",
        "time_signature",
        "unknown",
    ]
    controller: int | None = None
    value: int | None = None
    program: int | None = None
    bend_value: int | None = None
    pitch: int | None = None
    duration: int | None = None
    velocity: int | None = None
    note_start_offset: int = 0
    tempo_centi_bpm: int | None = None
    time_signature_numerator: int | None = None
    time_signature_denominator: int | None = None


@dataclass
class Ss3Note:
    start: int
    duration: int
    channel: int
    pitch: int
    velocity: int
    source_track_id: int
    source_track_name: str


@dataclass(frozen=True)
class MidiEvent:
    type: Literal["midi", "meta", "sysex"]
    time: int
    order: int
    command: int | None = None
    channel: int | None = None
    a: int | None = None
    b: int | None = None
    meta_type: int | None = None
    data: bytes | None = None
