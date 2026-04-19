from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple


SCRIPT_DIR = Path(__file__).parent
CACHE_DIR = SCRIPT_DIR / "cache"
CANONICAL_TRANSLATION_CACHE = CACHE_DIR / "translation_cache.json"
TRANSLATED_DIR = SCRIPT_DIR / "translated"
_EXACT_TRANSLATED_BLOCK_TEXTS: Optional[Dict[str, Dict[int, Set[str]]]] = None
JP_HARD_BLOCK_END = tuple("。！？?!…」』】）》")
JP_SHORT_PARTICLE_ENDINGS = ("は", "が", "を", "に", "へ", "と", "で", "の")
JP_CONTINUATION_SUFFIXES = (
    "から", "ので", "けど", "けれど", "し", "て",
    "たり", "とか", "だけど", "だが", "なら", "より",
    "なんて",
)
JP_BLOCK_BREAK_EXACT = {
    "ことわる",
    "はい",
    "いいえ",
    "行く",
    "行かない",
    "肯定",
    "否定",
    "了解",
    "質問",
}
JP_NON_CONTINUATION_EXACT = {
    "これはこれは",
}

JP_SPEAKER_SENTENCE_ENDINGS = set("よねなわさぞぜかなぁっ！？…。、")
JP_SPEAKER_PARTICLES = (
    "から", "まで", "より", "って", "には", "では", "とも",
    "を", "の", "に", "は", "が", "で", "と", "も", "へ",
)
CN_CACHE_BREAK_PUNCT = "，。！？；：、…"
CN_CACHE_LINE_LIMIT = 10
CACHE_RECORD_STR_FIELDS = (
    "route",
    "speaker_en",
)
CACHE_RECORD_PART_LINE_FIELDS = (
    "part_lines",
    "script_part_lines",
    "scriptf_part_lines",
)


def _normalize_ref(raw_ref: object) -> Optional[dict]:
    if not isinstance(raw_ref, dict):
        return None

    file_name = raw_ref.get("file")
    offset = raw_ref.get("offset")
    if not isinstance(file_name, str) or not file_name.strip():
        return None
    if not isinstance(offset, int) or isinstance(offset, bool):
        return None

    return {
        "file": file_name.strip(),
        "offset": offset,
    }


def normalize_cache_refs(raw_refs: object) -> List[dict]:
    refs: List[dict] = []
    seen: set[tuple[str, int]] = set()

    if not isinstance(raw_refs, list):
        return refs

    for raw_ref in raw_refs:
        ref = _normalize_ref(raw_ref)
        if ref is None:
            continue
        key = (str(ref["file"]), int(ref["offset"]))
        if key in seen:
            continue
        seen.add(key)
        refs.append(ref)

    refs.sort(key=lambda item: (str(item["file"]).lower(), int(item["offset"])))
    return refs


def normalize_cache_part_lines(raw_part_lines: object) -> Optional[List[str]]:
    if not isinstance(raw_part_lines, list):
        return None

    normalized: List[str] = []
    for raw_line in raw_part_lines:
        if raw_line is None:
            normalized.append("")
            continue
        line = str(raw_line)
        if "\n" in line:
            return None
        normalized.append(line)
    return normalized


def _copy_cache_record_extras(raw_entry: dict) -> dict:
    extras: dict = {}

    for key in CACHE_RECORD_STR_FIELDS:
        value = raw_entry.get(key)
        if isinstance(value, str):
            extras[key] = value

    for key in CACHE_RECORD_PART_LINE_FIELDS:
        value = normalize_cache_part_lines(raw_entry.get(key))
        if value is not None:
            extras[key] = value

    return extras


def _merge_cache_record_extras(target: dict, source: dict) -> None:
    extras = _copy_cache_record_extras(source)
    for key, value in extras.items():
        if key not in target:
            target[key] = value


def make_cache_ref(file_name: str | Path, offset: object) -> Optional[dict]:
    if isinstance(file_name, Path):
        file_name = file_name.name
    if not isinstance(file_name, str) or not file_name.strip():
        return None
    if not isinstance(offset, int) or isinstance(offset, bool):
        return None
    return {"file": file_name.strip(), "offset": offset}


def uses_generic_script_cache_file(file_name: str | Path) -> bool:
    name = file_name.name if isinstance(file_name, Path) else str(file_name)
    lower_name = name.lower()
    if not (lower_name.endswith(".mgs.json") or lower_name.endswith(".mgp.json")):
        return False
    return name.upper() not in ("RL.MGP.JSON", "EVE.MGP.JSON")


def iter_script_block_pairs(data: dict) -> Iterable[tuple[int, str, str]]:
    for cat in ("common", "script_only", "scriptf_only"):
        for entry in data.get(cat, []):
            offset = entry.get("offset")
            jp = entry.get("text")
            en = entry.get("english")
            if not isinstance(offset, int) or isinstance(offset, bool):
                continue
            if not isinstance(jp, str) or not jp:
                continue
            yield offset, jp, str(en or "")

    for entry in data.get("different", []):
        offset = entry.get("offset")
        if not isinstance(offset, int) or isinstance(offset, bool):
            continue

        for jp_key, cn_key in (
            ("script_text", "script_english"),
            ("scriptf_text", "scriptf_english"),
        ):
            jp = entry.get(jp_key)
            en = entry.get(cn_key)
            if not isinstance(jp, str) or not jp:
                continue
            yield offset, jp, str(en or "")


def _is_jp_name_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x3040 <= cp <= 0x309F or
        0x30A0 <= cp <= 0x30FF or
        0x4E00 <= cp <= 0x9FFF or
        0xFF00 <= cp <= 0xFFEF
    )


def is_speaker_marker_line(text: str) -> bool:
    original = str(text or "").strip()
    stripped = original.replace("　", "").replace(" ", "")
    if not stripped:
        return False
    if len(stripped) < 2 or len(stripped) > 10:
        return False
    if " " in original or "　" in original:
        return False
    if any(ch in stripped for ch in "「」『』（）()[]【】<>〈〉《》"):
        return False
    if stripped[-1] in JP_SPEAKER_SENTENCE_ENDINGS:
        return False
    if any(particle in stripped for particle in JP_SPEAKER_PARTICLES):
        return False
    if stripped.endswith(("さま", "ちゃん", "くん", "さん")):
        return False
    hira_count = sum(1 for ch in stripped if 0x3040 <= ord(ch) <= 0x309F)
    kata_count = sum(1 for ch in stripped if 0x30A0 <= ord(ch) <= 0x30FF)
    kanji_count = sum(1 for ch in stripped if 0x4E00 <= ord(ch) <= 0x9FFF)
    if hira_count and not (kata_count or kanji_count):
        return False
    if hira_count >= 2 and (kata_count or kanji_count):
        return False
    return all(_is_jp_name_char(ch) for ch in stripped)


def _split_entry_units(
    offset: int,
    jp: str,
    en: str,
    parts: object,
) -> List[Tuple[int, str, str, bool]]:
    lines = jp.splitlines()
    if len(lines) <= 1:
        return [(offset, jp, en, is_speaker_marker_line(jp))]

    if not isinstance(parts, list) or len(parts) != len(lines):
        return [(offset, jp, en, False)]

    part_offsets: List[int] = []
    for part in parts:
        if not isinstance(part, dict):
            return [(offset, jp, en, False)]
        part_offset = part.get("offset")
        if not isinstance(part_offset, int) or isinstance(part_offset, bool):
            return [(offset, jp, en, False)]
        part_offsets.append(part_offset)

    last_line = lines[-1].strip()
    if not is_speaker_marker_line(last_line):
        return [(offset, jp, en, False)]

    body_jp = "\n".join(lines[:-1]).strip()
    speaker_jp = last_line
    if not body_jp:
        return [(part_offsets[-1], speaker_jp, en.strip(), True)]

    cn_lines = en.splitlines()
    if len(cn_lines) == len(lines):
        body_en = "\n".join(cn_lines[:-1]).strip()
        speaker_en = cn_lines[-1].strip()
    else:
        body_en = en
        speaker_en = ""

    return [
        (part_offsets[0], body_jp, body_en, False),
        (part_offsets[-1], speaker_jp, speaker_en, True),
    ]


def iter_structured_script_units(data: dict) -> Iterable[tuple[int, str, str, bool]]:
    for cat in ("common", "script_only", "scriptf_only"):
        for entry in data.get(cat, []):
            offset = entry.get("offset")
            jp = entry.get("text")
            en = entry.get("english")
            if not isinstance(offset, int) or isinstance(offset, bool):
                continue
            if not isinstance(jp, str) or not jp:
                continue
            yield from _split_entry_units(offset, jp, str(en or ""), entry.get("parts"))

    for entry in data.get("different", []):
        offset = entry.get("offset")
        if not isinstance(offset, int) or isinstance(offset, bool):
            continue

        parts = entry.get("parts")
        for jp_key, cn_key in (
            ("script_text", "script_english"),
            ("scriptf_text", "scriptf_english"),
        ):
            jp = entry.get(jp_key)
            en = entry.get(cn_key)
            if not isinstance(jp, str) or not jp:
                continue
            yield from _split_entry_units(offset, jp, str(en or ""), parts)


def _last_nonempty_line(text: str) -> str:
    for line in reversed(text.splitlines()):
        stripped = line.strip().replace("　", "")
        if stripped:
            return stripped
    return ""


def _first_nonempty_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip().replace("　", "")
        if stripped:
            return stripped
    return ""


def _jp_visible_len(text: str) -> int:
    return len(text.replace(" ", "").replace("　", ""))


def _cn_visible_len(text: str) -> int:
    return len(text.replace(" ", "").replace("　", ""))


def _prev_nonspace_char(line: str, idx: int) -> str:
    pos = idx - 1
    while pos >= 0:
        ch = line[pos]
        if ch not in (" ", "　"):
            return ch
        pos -= 1
    return ""


def _advance_past_closing_marks(line: str, idx: int) -> int:
    while idx < len(line) and line[idx] in ("」", "』", "】", "）", "》", "”", "\""):
        idx += 1
    return idx


def _find_cache_break_after_punct(line: str, limit: int = CN_CACHE_LINE_LIMIT) -> Optional[int]:
    split_positions: List[int] = []
    for idx, ch in enumerate(line):
        if ch not in CN_CACHE_BREAK_PUNCT:
            continue
        split_at = idx + 1
        if ch == "…":
            prev_ch = _prev_nonspace_char(line, idx)
            if prev_ch and prev_ch in CN_CACHE_BREAK_PUNCT and prev_ch != "…":
                split_at = idx
        split_at = _advance_past_closing_marks(line, split_at)
        if split_at > 0:
            split_positions.append(split_at)

    if not split_positions:
        return None

    before_or_at_limit = [
        split_at for split_at in split_positions
        if _cn_visible_len(line[:split_at]) <= limit
    ]
    if before_or_at_limit:
        return before_or_at_limit[-1]

    return split_positions[0]


def normalize_cache_cn_linebreaks(jp: str, en: str) -> str:
    if not isinstance(jp, str) or not isinstance(en, str) or not en:
        return en

    while "……" in en:
        en = en.replace("……", "…")

    jp_breaks = jp.count("\n")
    cn_breaks = en.count("\n")
    if jp_breaks <= cn_breaks:
        return en

    lines = en.splitlines()
    target_line_count = jp_breaks + 1

    while len(lines) < target_line_count:
        changed = False
        next_lines: List[str] = []
        for line in lines:
            if changed:
                next_lines.append(line)
                continue
            if _cn_visible_len(line) <= CN_CACHE_LINE_LIMIT:
                next_lines.append(line)
                continue
            split_at = _find_cache_break_after_punct(line)
            if split_at is None or split_at >= len(line):
                next_lines.append(line)
                continue
            head = line[:split_at].rstrip()
            tail = line[split_at:].lstrip()
            if not head or not tail:
                next_lines.append(line)
                continue
            next_lines.extend([head, tail])
            changed = True
        lines = next_lines
        if not changed:
            break

    return "\n".join(lines)


def is_forced_group_break_text(text: str) -> bool:
    stripped = str(text or "").strip()
    if not stripped:
        return True
    if stripped in JP_BLOCK_BREAK_EXACT:
        return True
    if "⊂" in stripped or "⊇" in stripped:
        return True
    return False


def should_merge_grouped_block(prev_jp: str, next_jp: str) -> bool:
    prev_last = _last_nonempty_line(prev_jp)
    next_first = _first_nonempty_line(next_jp)
    if not prev_last or not next_first:
        return False

    if prev_last in JP_BLOCK_BREAK_EXACT or next_first in JP_BLOCK_BREAK_EXACT:
        return False
    if prev_last in JP_NON_CONTINUATION_EXACT:
        return False

    if prev_last.endswith(JP_HARD_BLOCK_END):
        return False

    if _jp_visible_len(prev_last) <= 16 and prev_last.endswith(JP_SHORT_PARTICLE_ENDINGS):
        return True

    if any(prev_last.endswith(suffix) for suffix in JP_CONTINUATION_SUFFIXES):
        return True
    return False


def join_group_block_text(prev_text: str, next_text: str) -> str:
    prev_text = str(prev_text or "").strip()
    next_text = str(next_text or "").strip()
    if not prev_text:
        return next_text
    if not next_text:
        return prev_text
    return prev_text + "\n" + next_text


def iter_grouped_script_block_pairs(data: dict) -> Iterable[tuple[int, str, str]]:
    yield from iter_script_block_pairs(data)


def load_exact_translated_block_texts() -> Dict[str, Dict[int, Set[str]]]:
    global _EXACT_TRANSLATED_BLOCK_TEXTS
    if _EXACT_TRANSLATED_BLOCK_TEXTS is not None:
        return _EXACT_TRANSLATED_BLOCK_TEXTS

    index: Dict[str, Dict[int, Set[str]]] = {}
    if not TRANSLATED_DIR.exists():
        _EXACT_TRANSLATED_BLOCK_TEXTS = index
        return index

    for path in sorted(TRANSLATED_DIR.glob("*.json")):
        if not uses_generic_script_cache_file(path):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue

        file_index: Dict[int, Set[str]] = {}
        for offset, jp, _ in iter_grouped_script_block_pairs(data):
            file_index.setdefault(offset, set()).add(jp)

        index[path.name] = file_index

    _EXACT_TRANSLATED_BLOCK_TEXTS = index
    return index


def filter_exact_translated_block_refs(jp: str, refs: List[dict]) -> List[dict]:
    exact_texts = load_exact_translated_block_texts()
    kept: List[dict] = []
    for ref in refs:
        file_name = ref["file"]
        offset = int(ref["offset"])
        texts = exact_texts.get(file_name, {}).get(offset, set())
        if jp in texts:
            kept.append(ref)
    return kept


def _entry_sort_key(entry: dict) -> tuple[tuple[int, str, int], str]:
    refs = entry.get("refs") or []
    if refs:
        first = refs[0]
        return ((0, str(first["file"]).lower(), int(first["offset"])), str(entry["jp"]))
    return ((1, "", 0), str(entry["jp"]))


def sort_cache_entries(entries: Iterable[dict]) -> List[dict]:
    normalized: List[dict] = []
    for raw_entry in entries:
        if not isinstance(raw_entry, dict):
            continue
        jp = raw_entry.get("jp")
        en = raw_entry.get("en")
        if not isinstance(jp, str) or not isinstance(en, str):
            continue
        en = normalize_cache_cn_linebreaks(jp, en)
        refs = filter_exact_translated_block_refs(jp, normalize_cache_refs(raw_entry.get("refs")))
        if not refs:
            continue
        normalized.append(
            {
                "jp": jp,
                "en": en,
                "refs": refs,
                **_copy_cache_record_extras(raw_entry),
            }
        )

    normalized.sort(key=_entry_sort_key)
    return normalized


def load_canonical_cache_records() -> Dict[str, dict]:
    if not CANONICAL_TRANSLATION_CACHE.exists():
        return {}

    data = json.loads(CANONICAL_TRANSLATION_CACHE.read_text(encoding="utf-8"))
    records: Dict[str, dict] = {}

    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        raw_entries = data["entries"]
    elif isinstance(data, dict):
        raw_entries = [{"jp": jp, "en": en, "refs": []} for jp, en in data.items()]
    else:
        raw_entries = []

    for raw_entry in raw_entries:
        if not isinstance(raw_entry, dict):
            continue
        jp = raw_entry.get("jp")
        en = raw_entry.get("en")
        if not isinstance(jp, str) or not isinstance(en, str):
            continue

        refs = normalize_cache_refs(raw_entry.get("refs"))
        existing = records.get(jp)
        if existing is None:
            records[jp] = {
                "jp": jp,
                "en": en,
                "refs": refs,
                **_copy_cache_record_extras(raw_entry),
            }
            continue

        existing["refs"] = normalize_cache_refs([*existing.get("refs", []), *refs])
        if not existing.get("en"):
            existing["en"] = en
        _merge_cache_record_extras(existing, raw_entry)

    return records


def load_canonical_cache() -> Dict[str, str]:
    return {
        jp: str(record.get("en") or "")
        for jp, record in load_canonical_cache_records().items()
        if isinstance(jp, str)
    }


def build_canonical_cache_records_from_translated() -> Dict[str, dict]:
    records: Dict[str, dict] = {}
    if not TRANSLATED_DIR.exists():
        return records

    for path in sorted(TRANSLATED_DIR.glob("*.json")):
        if not uses_generic_script_cache_file(path):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue

        for offset, jp, en in iter_grouped_script_block_pairs(data):
            if not jp or not en:
                continue
            ref = make_cache_ref(path.name, offset)
            if ref is None:
                continue

            record = records.get(jp)
            if record is None:
                records[jp] = {
                    "jp": jp,
                    "en": en,
                    "refs": [ref],
                }
                continue

            refs = list(record.get("refs") or [])
            refs.append(ref)
            record["refs"] = normalize_cache_refs(refs)
            if not record.get("en"):
                record["en"] = en

    for record in records.values():
        record["refs"] = normalize_cache_refs(record.get("refs"))

    return records


def ensure_canonical_cache_exists() -> bool:
    if CANONICAL_TRANSLATION_CACHE.exists():
        return False

    save_canonical_cache_records({})
    return True


def save_canonical_cache_records(records: Dict[str, dict]) -> None:
    ordered = sort_cache_entries(records.values())
    payload = {
        "entries": ordered,
    }
    CANONICAL_TRANSLATION_CACHE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def save_canonical_cache(
    cache: Dict[str, str],
    *,
    refs_by_jp: Optional[Dict[str, List[dict]]] = None,
) -> None:
    current = load_canonical_cache_records()
    next_records: Dict[str, dict] = {}

    for jp, en in cache.items():
        if not isinstance(jp, str) or not isinstance(en, str):
            continue

        refs = refs_by_jp.get(jp) if refs_by_jp is not None else current.get(jp, {}).get("refs", [])
        refs = normalize_cache_refs(refs)
        if not refs:
            continue
        next_records[jp] = {
            "jp": jp,
            "en": en,
            "refs": refs,
            **_copy_cache_record_extras(current.get(jp, {})),
        }

    save_canonical_cache_records(next_records)
