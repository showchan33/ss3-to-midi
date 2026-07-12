from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .types import ClassifiedRecord, MidiEvent, RawRecord, Ss3Field, Ss3File, Ss3HeaderSection, Ss3Note, Ss3Track

CHUNK_HEADER_SIZE = 9


def parse_ss3(file: str | Path) -> Ss3File:
    path = Path(file)
    data = path.read_bytes()
    header_fields = parse_header_fields(data)
    header_sections = parse_header_sections(data)
    tracks: list[Ss3Track] = []

    for index, offset in enumerate(find_all(data, b"SSWTr")):
        payload_length = u32le(data, offset + 5)
        data_start = offset + CHUNK_HEADER_SIZE
        data_end = data_start + payload_length
        payload = data[data_start:data_end]
        track_id = u16le(payload, 0) if len(payload) >= 2 else -1
        fields, remainder_offset = parse_track_tlvs(payload)
        absolute_remainder_offset = None if remainder_offset is None else data_start + remainder_offset

        tracks.append(
            Ss3Track(
                index=index,
                track_id=track_id,
                offset=offset,
                data_start=data_start,
                data_end=data_end,
                fields=fields,
                remainder_offset=absolute_remainder_offset,
                remainder_length=0 if remainder_offset is None else len(payload) - remainder_offset,
                payload=payload,
            )
        )

    return Ss3File(file=str(path), header_fields=header_fields, header_sections=header_sections, tracks=tracks)


def events_from_ss3(file: str | Path, *, include_muted: bool = False) -> list[MidiEvent]:
    ss3 = parse_ss3(file)
    events: list[MidiEvent] = [
        track_name_event_from_ss3(ss3),
        *sysex_events_from_ss3(ss3),
        *marker_events_from_ss3(ss3),
        *tempo_events_from_ss3(ss3),
        *time_signature_events_from_ss3(ss3),
    ]

    for track in ss3.tracks:
        if not include_muted and is_output_muted_track(track):
            continue

        channel = track_channel(track)
        if channel is None or channel < 0 or channel > 15:
            continue

        records = classify_section(track_remainder(track))
        if records is None:
            continue

        time = 0
        raw_notes: list[Ss3Note] = []
        source_track_name = track_name(track)

        for record in records:
            if record.kind == "control_change":
                assert record.controller is not None
                assert record.value is not None
                events.append(
                    MidiEvent(
                        type="midi",
                        time=time,
                        order=5 if record.controller in (0, 32) else 20,
                        command=0xB0,
                        channel=channel,
                        a=record.controller,
                        b=record.value,
                    )
                )
            elif record.kind == "program_change":
                events.append(
                    MidiEvent(
                        type="midi",
                        time=time,
                        order=10,
                        command=0xC0,
                        channel=channel,
                        a=record.program,
                    )
                )
            elif record.kind == "pitch_bend":
                assert record.bend_value is not None
                events.append(
                    MidiEvent(
                        type="midi",
                        time=time,
                        order=30,
                        command=0xE0,
                        channel=channel,
                        a=record.bend_value & 0x7F,
                        b=(record.bend_value >> 7) & 0x7F,
                    )
                )
            elif record.kind == "note_candidate":
                assert record.pitch is not None
                assert record.duration is not None
                assert record.velocity is not None
                raw_notes.append(
                    Ss3Note(
                        start=time + record.note_start_offset,
                        duration=record.duration,
                        channel=channel,
                        pitch=record.pitch,
                        velocity=record.velocity,
                        source_track_id=track.track_id,
                        source_track_name=source_track_name,
                    )
                )

            time += record.delta

        for note in merge_adjacent_notes(raw_notes):
            events.append(
                MidiEvent(
                    type="midi",
                    time=note.start,
                    order=100,
                    command=0x90,
                    channel=note.channel,
                    a=note.pitch,
                    b=note.velocity,
                )
            )
            events.append(
                MidiEvent(
                    type="midi",
                    time=note.start + note.duration,
                    order=90,
                    command=0x80,
                    channel=note.channel,
                    a=note.pitch,
                    b=0,
                )
            )

    return expand_repeat_sections(events, ss3)


def track_name_event_from_ss3(ss3: Ss3File) -> MidiEvent:
    title = ascii_text_meta_bytes(header_raw_text_field(ss3, 0x10))
    return MidiEvent(type="meta", time=0, order=-10, meta_type=0x03, data=title)


def marker_events_from_ss3(ss3: Ss3File) -> list[MidiEvent]:
    events: list[MidiEvent] = []
    time_signatures = time_signature_changes_from_ss3(ss3)

    for field in ss3.header_fields:
        if field.tag != 0x40 or field.length < 9:
            continue

        marker_index = u16le(field.value, 0)
        marker_kind = u16le(field.value, 2)
        label = text_meta_bytes(field.value[8:])
        if marker_index == 0 or marker_kind != 2 or not label:
            continue

        events.append(
            MidiEvent(
                type="meta",
                time=measure_index_to_tick(marker_index, time_signatures),
                order=5,
                meta_type=0x06,
                data=label,
            )
        )

    return events


def sysex_events_from_ss3(ss3: Ss3File) -> list[MidiEvent]:
    events: list[MidiEvent] = []

    for field in ss3.header_fields:
        if field.tag != 0x50 or field.length < 3:
            continue

        body = field.value[2:]
        if len(body) < 2 or body[0] != 0xF0 or body[-1] != 0xF7:
            continue

        events.append(
            MidiEvent(
                type="sysex",
                time=u16le(field.value, 0) * 960,
                order=2,
                data=body[1:],
            )
        )

    return events


def tempo_events_from_ss3(ss3: Ss3File) -> list[MidiEvent]:
    events: list[MidiEvent] = []

    for track in ss3.tracks:
        records = classify_section(track_remainder(track))
        if records is None:
            continue

        time = 0
        for record in records:
            if record.kind == "tempo" and record.tempo_centi_bpm is not None:
                events.append(tempo_event(time, record.tempo_centi_bpm))
            time += record.delta

    return events


def time_signature_events_from_ss3(ss3: Ss3File) -> list[MidiEvent]:
    return [
        MidiEvent(
            type="meta",
            time=time,
            order=0,
            meta_type=0x58,
            data=time_signature_data(numerator, denominator),
        )
        for time, numerator, denominator in time_signature_changes_from_ss3(ss3)
    ]


def time_signature_changes_from_ss3(ss3: Ss3File) -> list[tuple[int, int, int]]:
    last_data: bytes | None = None
    changes: list[tuple[int, int, int]] = []

    for track in ss3.tracks:
        records = classify_section(track_remainder(track))
        if records is None:
            continue

        time = 0
        for record in records:
            if (
                record.kind == "time_signature"
                and record.time_signature_numerator is not None
                and record.time_signature_denominator is not None
            ):
                data = time_signature_data(record.time_signature_numerator, record.time_signature_denominator)
                if data != last_data:
                    changes.append((time, record.time_signature_numerator, record.time_signature_denominator))
                    last_data = data
            time += record.delta

    return changes


def measure_index_to_tick(measure_index: int, time_signatures: list[tuple[int, int, int]]) -> int:
    current_measure_index = 1
    current_time = 0
    current_measure_ticks = 1920

    for change_time, numerator, denominator in sorted(time_signatures, key=lambda item: item[0]):
        if change_time > current_time:
            measures_until_change = (change_time - current_time) // current_measure_ticks
            if measure_index < current_measure_index + measures_until_change:
                return current_time + (measure_index - current_measure_index) * current_measure_ticks

            current_measure_index += measures_until_change
            current_time = change_time

        current_measure_ticks = measure_length_ticks(numerator, denominator)

    return current_time + (measure_index - current_measure_index) * current_measure_ticks


def measure_length_ticks(numerator: int, denominator: int) -> int:
    return 480 * 4 * numerator // denominator


def expand_repeat_sections(events: list[MidiEvent], ss3: Ss3File) -> list[MidiEvent]:
    repeats = repeat_ranges_from_ss3(ss3)
    if not repeats:
        return events

    expanded = events
    time_signatures = time_signature_changes_from_ss3(ss3)
    for start_measure, end_measure in repeats:
        start_time = measure_index_to_tick(start_measure, time_signatures)
        end_time = measure_index_to_tick(end_measure + 1, time_signatures)
        if end_time <= start_time:
            continue

        repeat_length = end_time - start_time
        next_events: list[MidiEvent] = []
        for event in expanded:
            if event.time >= end_time:
                next_events.append(replace(event, time=event.time + repeat_length))
            else:
                next_events.append(event)

            if start_time <= event.time < end_time:
                next_events.append(replace(event, time=event.time + repeat_length))

        expanded = next_events

    return expanded


def repeat_ranges_from_ss3(ss3: Ss3File) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    repeat_start: int | None = None

    for section in sorted(ss3.header_sections, key=lambda item: (item.measure_index, item.offset)):
        if section.kind == 5:
            repeat_start = section.measure_index
        elif section.kind == 6 and repeat_start is not None and section.measure_index >= repeat_start:
            ranges.append((repeat_start, section.measure_index))
            repeat_start = None

    return ranges


def parse_header_fields(data: bytes) -> list[Ss3Field]:
    offset = data.find(b"SSWhd")
    if offset < 0:
        return []

    payload_length = u32le(data, offset + 5)
    payload_start = offset + CHUNK_HEADER_SIZE
    payload = data[payload_start : payload_start + payload_length]
    fields: list[Ss3Field] = []
    pos = 4 if payload.startswith(b"\x10\x00") else 40

    while pos + 5 <= len(payload):
        tag = payload[pos]
        length = u32le(payload, pos + 1)
        value_start = pos + 5
        value_end = value_start + length
        if value_end > len(payload):
            break

        fields.append(Ss3Field(tag=tag, length=length, value=payload[value_start:value_end]))
        pos = value_end

    return fields


def parse_header_sections(data: bytes) -> list[Ss3HeaderSection]:
    offset = data.find(b"SSWhd")
    if offset < 0:
        return []

    payload_length = u32le(data, offset + 5)
    payload_start = offset + CHUNK_HEADER_SIZE
    payload = data[payload_start : payload_start + payload_length]
    sections: list[Ss3HeaderSection] = []
    seen_offsets: set[int] = set()

    for label_start in range(24, len(payload)):
        section_offset = label_start - 24
        if section_offset in seen_offsets or section_offset + 24 >= len(payload):
            continue

        measure_index = u16le(payload, section_offset + 16)
        kind = u16le(payload, section_offset + 18)
        flag = u16le(payload, section_offset + 20)
        if kind not in (2, 5, 6) or measure_index < 1 or measure_index > 999:
            continue
        if payload[label_start] < 0x20 or payload[label_start] > 0x7E:
            continue

        label_end = payload.find(b"\x00", label_start)
        if label_end < 0:
            continue

        label = payload[label_start:label_end].decode("cp932", errors="replace").strip()
        if not label:
            continue

        sections.append(
            Ss3HeaderSection(
                offset=section_offset,
                measure_index=measure_index,
                kind=kind,
                flag=flag,
                label=label,
            )
        )
        seen_offsets.add(section_offset)

    return sections


def header_text_field(ss3: Ss3File, tag: int) -> bytes:
    return text_meta_bytes(header_raw_text_field(ss3, tag))


def header_raw_text_field(ss3: Ss3File, tag: int) -> bytes:
    field = next((item for item in ss3.header_fields if item.tag == tag), None)
    if field is None:
        return b""
    return field.value


def null_terminated(value: bytes) -> bytes:
    return value.split(b"\x00", 1)[0]


def text_meta_bytes(value: bytes) -> bytes:
    raw = null_terminated(value)
    if not raw:
        return b""
    return raw.decode("cp932", errors="replace").encode("utf-8")


def ascii_text_meta_bytes(value: bytes) -> bytes:
    text = text_meta_bytes(value)
    if not text.isascii():
        return b""
    return text


def parse_track_tlvs(data: bytes) -> tuple[list[Ss3Field], int | None]:
    fields: list[Ss3Field] = []
    pos = 2

    while pos + 5 <= len(data):
        tag = data[pos]
        if tag < 0x10 or tag > 0x1D:
            break

        length = u32le(data, pos + 1)
        value_start = pos + 5
        value_end = value_start + length
        if value_end > len(data):
            break

        fields.append(Ss3Field(tag=tag, length=length, value=data[value_start:value_end]))
        pos = value_end

    return fields, pos if pos < len(data) else None


def classify_section(remainder: bytes) -> list[ClassifiedRecord] | None:
    if len(remainder) < 5 or remainder[0] != 0x80:
        return None

    declared_length = u16le(remainder, 1)
    start = 5
    end = min(len(remainder), start + declared_length)
    records: list[ClassifiedRecord] = []

    for offset in range(start, end - 11, 12):
        records.append(classify_record(read_record(remainder, offset)))

    return records


def read_record(buf: bytes, offset: int) -> RawRecord:
    return RawRecord(
        offset=offset,
        delta=u16le(buf, offset),
        field1=u16le(buf, offset + 2),
        field2=u16le(buf, offset + 4),
        field3=u16le(buf, offset + 6),
        field4=u16le(buf, offset + 8),
        field5=u16le(buf, offset + 10),
    )


def classify_record(record: RawRecord) -> ClassifiedRecord:
    base = dict(
        offset=record.offset,
        delta=record.delta,
        field1=record.field1,
        field2=record.field2,
        field3=record.field3,
        field4=record.field4,
        field5=record.field5,
    )

    if record.field1 == 0xB0:
        return ClassifiedRecord(
            **base,
            kind="control_change",
            controller=record.field2 & 0xFF,
            value=record.field2 >> 8,
        )

    if record.field1 == 0xC0:
        return ClassifiedRecord(**base, kind="program_change", program=record.field2)

    if record.field1 == 0xE0:
        return ClassifiedRecord(**base, kind="pitch_bend", bend_value=clamp(record.field2 // 2, 0, 0x3FFF))

    if record.field1 == 0xF8:
        return ClassifiedRecord(**base, kind="rest_or_gap")

    if record.field1 == 0xFC:
        return ClassifiedRecord(**base, kind="end")

    if record.field1 == 0xFB:
        high = record.field2 >> 8
        numerator = (high >> 4) + 1
        denominator = (high & 0x0F) + 1
        if denominator > 0 and denominator & (denominator - 1) == 0:
            return ClassifiedRecord(
                **base,
                kind="time_signature",
                time_signature_numerator=numerator,
                time_signature_denominator=denominator,
            )

    if record.field1 == 0xF6 and record.field2 > 0:
        return ClassifiedRecord(**base, kind="tempo", tempo_centi_bpm=record.field2)

    pitch = record.field1 & 0xFF
    note_start_offset = record.field1 >> 8
    if is_note_record(record, pitch=pitch):
        return ClassifiedRecord(
            **base,
            kind="note_candidate",
            pitch=pitch,
            duration=record.field2,
            velocity=record.field3,
            note_start_offset=note_start_offset,
        )

    return ClassifiedRecord(**base, kind="unknown")


def is_note_record(record: RawRecord, *, pitch: int) -> bool:
    return (
        0 <= pitch <= 127
        and record.field2 > 0
        and record.field3 > 0
        and record.field3 <= 127
        and record.field5 <= 16
    )


def tempo_event(time: int, centi_bpm: int) -> MidiEvent:
    microseconds_per_quarter = 6_000_000_000 // centi_bpm
    return MidiEvent(
        type="meta",
        time=time,
        order=1,
        meta_type=0x51,
        data=microseconds_per_quarter.to_bytes(3, "big"),
    )


def time_signature_data(numerator: int, denominator: int) -> bytes:
    denominator_power = denominator.bit_length() - 1
    clocks_per_metronome = 24 * 4 // denominator
    return bytes([numerator, denominator_power, clocks_per_metronome, 8])


def clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, value))


def merge_adjacent_notes(notes: list[Ss3Note]) -> list[Ss3Note]:
    merged: list[Ss3Note] = []
    sorted_notes = sorted(notes, key=lambda note: (note.start, note.pitch, note.velocity))

    for note in sorted_notes:
        last = merged[-1] if merged else None
        if (
            last is not None
            and last.channel == note.channel
            and last.pitch == note.pitch
            and last.velocity == note.velocity
            and note.start <= last.start + last.duration + 1
        ):
            end = max(last.start + last.duration, note.start + note.duration)
            last.duration = end - last.start
        else:
            merged.append(
                Ss3Note(
                    start=note.start,
                    duration=note.duration,
                    channel=note.channel,
                    pitch=note.pitch,
                    velocity=note.velocity,
                    source_track_id=note.source_track_id,
                    source_track_name=note.source_track_name,
                )
            )

    return merged


def track_name(track: Ss3Track) -> str:
    field = next((item for item in track.fields if item.tag == 0x12), None)
    if field is None:
        return ""
    value = field.value.split(b"\x00", 1)[0]
    return value.decode("utf-8", errors="replace")


def track_channel(track: Ss3Track) -> int | None:
    field = next((item for item in track.fields if item.tag == 0x13), None)
    if field is None or not field.value:
        return None
    return field.value[0]


def track_flag_byte(track: Ss3Track, tag: int) -> int | None:
    field = next((item for item in track.fields if item.tag == tag), None)
    if field is None or not field.value:
        return None
    return field.value[0]


def is_output_muted_track(track: Ss3Track) -> bool:
    return track_flag_byte(track, 0x17) == 1


def track_remainder(track: Ss3Track) -> bytes:
    if track.remainder_offset is None:
        return b""
    relative_offset = track.remainder_offset - track.data_start
    return track.payload[relative_offset:]


def find_all(data: bytes, signature: bytes) -> list[int]:
    offsets: list[int] = []
    pos = 0
    while True:
        found = data.find(signature, pos)
        if found < 0:
            return offsets
        offsets.append(found)
        pos = found + 1


def u16le(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 2], "little")


def u32le(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "little")
