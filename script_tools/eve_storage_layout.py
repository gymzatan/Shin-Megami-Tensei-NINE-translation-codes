from __future__ import annotations

from typing import Mapping, Optional, Sequence


_SPEAKER_PREFIX_TRIM_CHARS = " 　，、：:！？!?.。…「」『』《》【】（）()[]＜＞<>"
_CP932_LEAD_BYTE_RANGES = (
    (0x81, 0x9F),
    (0xE0, 0xFC),
)


def split_storage_text_lines(text: str) -> list[str]:
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return normalized.split("\n")


def _is_cp932_lead_byte(value: int) -> bool:
    for start, end in _CP932_LEAD_BYTE_RANGES:
        if start <= value <= end:
            return True
    return False


def decode_cp932_part_text(raw_hex: object) -> str:
    if not raw_hex:
        return ""
    try:
        raw = bytes.fromhex(str(raw_hex))
    except ValueError:
        return ""
    if not raw:
        return ""
    decoded: list[str] = []
    cursor = 0
    while cursor < len(raw):
        value = raw[cursor]
        if value == 0x00:
            break
        if value == 0xFF or value < 0x20 or value == 0x7F:
            decoded.append(f"<{value:02X}>")
            cursor += 1
            continue
        if _is_cp932_lead_byte(value) and cursor + 1 < len(raw):
            pair = raw[cursor:cursor + 2]
            try:
                decoded.append(pair.decode("cp932"))
                cursor += 2
                continue
            except UnicodeDecodeError:
                pass
        try:
            decoded.append(bytes([value]).decode("cp932"))
        except UnicodeDecodeError:
            decoded.append(f"<{value:02X}>")
        cursor += 1
    return "".join(decoded)


def derive_eve_storage_part_lines(
    english: str,
    parts: Sequence[object],
    speaker_name_table: Mapping[str, str],
) -> Optional[list[str]]:
    if not english or len(parts) < 2:
        return None

    part_texts: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            return None
        part_texts.append(decode_cp932_part_text(part.get("raw_hex")))

    if not any(part_text in speaker_name_table for part_text in part_texts if part_text):
        return None

    original_lines = split_storage_text_lines(english)
    working_lines = list(original_lines)
    storage_lines: list[str] = []
    line_idx = 0
    changed = False

    for part_text in part_texts:
        speaker_en = speaker_name_table.get(part_text)
        if speaker_en:
            storage_lines.append(speaker_en)
            changed = True
            if line_idx < len(working_lines):
                current_line = working_lines[line_idx]
                if current_line == speaker_en:
                    line_idx += 1
                elif current_line.startswith(speaker_en):
                    remainder = current_line[len(speaker_en):].lstrip(_SPEAKER_PREFIX_TRIM_CHARS)
                    if remainder:
                        working_lines[line_idx] = remainder
                    else:
                        line_idx += 1
            continue

        if line_idx < len(working_lines):
            storage_lines.append(working_lines[line_idx])
            line_idx += 1
        else:
            storage_lines.append("")

    if not changed:
        return None

    if any(line for line in working_lines[line_idx:]):
        return None

    # EVE entries may legitimately use fewer trailing text slots than the
    # original Japanese. Keep only the exact used prefix so writeback can
    # repaginate the bytecode window instead of emitting visible blank lines.
    trim_len = len(storage_lines)
    while trim_len > 0:
        if storage_lines[trim_len - 1]:
            break
        if part_texts[trim_len - 1] in speaker_name_table:
            break
        trim_len -= 1
    if trim_len != len(storage_lines):
        storage_lines = storage_lines[:trim_len]

    if storage_lines == original_lines:
        return None

    return storage_lines
