from __future__ import annotations

from pathlib import Path

from .types import MidiEvent


def write_midi_file(events: list[MidiEvent], output_file: str | Path, *, division: int = 480) -> None:
    default_events = default_meta_events(
        include_tempo=not has_tempo_event(events),
        include_time_signature=not has_time_signature_event(events),
    )
    sorted_events = sorted(
        [*default_events, *events],
        key=lambda event: (event.time, event.order, event_sort_value(event)),
    )
    max_time = max((event.time for event in sorted_events), default=0)
    track_bytes = bytearray()
    last_time = 0

    for event in sorted_events:
        write_vlq(track_bytes, event.time - last_time)
        last_time = event.time

        if event.type == "meta":
            assert event.meta_type is not None
            assert event.data is not None
            track_bytes.extend([0xFF, event.meta_type])
            write_vlq(track_bytes, len(event.data))
            track_bytes.extend(event.data)
            continue

        if event.type == "sysex":
            assert event.data is not None
            track_bytes.append(0xF0)
            write_vlq(track_bytes, len(event.data))
            track_bytes.extend(event.data)
            continue

        assert event.command is not None
        assert event.channel is not None
        assert event.a is not None
        track_bytes.append(event.command | event.channel)
        track_bytes.append(event.a & 0x7F)
        if event.b is not None:
            track_bytes.append(event.b & 0x7F)

    write_vlq(track_bytes, max_time - last_time)
    track_bytes.extend([0xFF, 0x2F, 0x00])

    output = bytearray()
    output.extend(b"MThd")
    write_u32be(output, 6)
    write_u16be(output, 0)
    write_u16be(output, 1)
    write_u16be(output, division)
    output.extend(b"MTrk")
    write_u32be(output, len(track_bytes))
    output.extend(track_bytes)

    Path(output_file).write_bytes(output)


def default_meta_events(*, include_tempo: bool, include_time_signature: bool) -> list[MidiEvent]:
    events: list[MidiEvent] = []
    if include_time_signature:
        events.append(MidiEvent(type="meta", time=0, order=0, meta_type=0x58, data=bytes([4, 2, 24, 8])))
    if include_tempo:
        events.append(MidiEvent(type="meta", time=0, order=1, meta_type=0x51, data=bytes([0x07, 0xA1, 0x20])))
    return events


def has_tempo_event(events: list[MidiEvent]) -> bool:
    return any(event.type == "meta" and event.meta_type == 0x51 for event in events)


def has_time_signature_event(events: list[MidiEvent]) -> bool:
    return any(event.type == "meta" and event.meta_type == 0x58 for event in events)


def event_sort_value(event: MidiEvent) -> int:
    if event.type == "meta":
        assert event.meta_type is not None
        return event.meta_type
    if event.type == "sysex":
        return 0xF0
    assert event.command is not None
    assert event.channel is not None
    return event.command * 256 + event.channel


def write_u16be(buf: bytearray, value: int) -> None:
    buf.extend([(value >> 8) & 0xFF, value & 0xFF])


def write_u32be(buf: bytearray, value: int) -> None:
    buf.extend([(value >> 24) & 0xFF, (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF])


def write_vlq(buf: bytearray, value: int) -> None:
    buffer = value & 0x7F
    value >>= 7
    while value > 0:
        buffer <<= 8
        buffer |= (value & 0x7F) | 0x80
        value >>= 7

    while True:
        buf.append(buffer & 0xFF)
        if buffer & 0x80:
            buffer >>= 8
        else:
            break
