# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


SCRIPT_DIR = Path(__file__).parent
DEFAULT_TRANSLATED_DIR = SCRIPT_DIR / "translated"
CACHE_DIR = SCRIPT_DIR / "cache"
DEFAULT_CANONICAL_CACHE = CACHE_DIR / "translation_cache.json"
DEFAULT_EVE_CACHE = CACHE_DIR / "EVE_cache.json"
DEFAULT_RL_CACHE = CACHE_DIR / "RL_cache.json"


def _collect_json_files(translated_dir: Path) -> List[Path]:
    return sorted(
        path
        for path in translated_dir.glob("*.json")
        if not path.name.startswith("xbe_") and not path.name.endswith("_summary.json")
    )


def _normalize_side(raw_side: object) -> Optional[str]:
    if not isinstance(raw_side, str):
        return None
    side = raw_side.strip().lower()
    if side not in {"common", "script", "scriptf"}:
        return None
    return side


def _load_existing_index(
    path: Path,
) -> Tuple[Dict[Tuple[str, str, int, str], dict], Dict[Tuple[str, str], dict], Dict[str, dict]]:
    if not path.exists():
        return {}, {}, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries")
    if not isinstance(entries, list):
        return {}, {}, {}

    index: Dict[Tuple[str, str, int, str], dict] = {}
    unique_by_side_jp_candidates: Dict[Tuple[str, str], List[dict]] = {}
    unique_by_jp_candidates: Dict[str, List[dict]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        file_name = entry.get("file")
        side = _normalize_side(entry.get("side"))
        offset = entry.get("offset")
        jp = entry.get("jp")
        if not isinstance(file_name, str) or side is None or not isinstance(offset, int) or isinstance(offset, bool):
            continue
        if not isinstance(jp, str):
            continue
        index[(file_name, side, int(offset), jp)] = entry
        unique_by_side_jp_candidates.setdefault((side, jp), []).append(entry)
        unique_by_jp_candidates.setdefault(jp, []).append(entry)

    unique_by_side_jp: Dict[Tuple[str, str], dict] = {}
    for key, records in unique_by_side_jp_candidates.items():
        cn_values = {
            str(record.get("en") or "")
            for record in records
            if isinstance(record, dict) and str(record.get("en") or "")
        }
        if len(cn_values) != 1:
            continue
        unique_by_side_jp[key] = records[0]

    unique_by_jp: Dict[str, dict] = {}
    for jp, records in unique_by_jp_candidates.items():
        cn_values = {
            str(record.get("en") or "")
            for record in records
            if isinstance(record, dict) and str(record.get("en") or "")
        }
        if len(cn_values) != 1:
            continue
        unique_by_jp[jp] = records[0]

    return index, unique_by_side_jp, unique_by_jp


def _entry_target(file_name: str) -> str:
    upper_name = file_name.upper()
    if upper_name == "EVE.MGP.JSON":
        return "eve"
    if upper_name == "RL.MGP.JSON":
        return "rl"
    return "canonical"


def _copy_key(item: dict, key: str, *, side: str, diff: bool) -> object:
    if diff:
        return item.get(f"{side}_{key}", item.get(key))
    if side == "common":
        return item.get(key)
    return item.get(key)


def _copy_cn(item: dict, *, side: str, diff: bool) -> str:
    if diff:
        return str(item.get(f"{side}_english") or "")
    return str(item.get("english") or "")


def _make_entry(item: dict, *, file_name: str, category: str, side: str, diff: bool) -> Optional[dict]:
    text_key = f"{side}_text" if diff else ("text" if category != "different" else f"{side}_text")
    offset_key = f"{side}_offset" if diff else "offset"
    jp = item.get(text_key)
    offset = item.get(offset_key, item.get("offset"))
    if not isinstance(offset, int) or isinstance(offset, bool):
        return None
    if not isinstance(jp, str):
        return None

    entry = {
        "file": file_name,
        "category": category,
        "side": side,
        "offset": int(offset),
        "jp": jp,
        "en": _copy_cn(item, side=side, diff=diff),
        "speaker_en": "",
        "body_en": "",
    }

    for key in (
        "label",
        "length",
        "parts",
        "pages",
        "part_line_map",
        "storage_jp_lines",
        "storage_line_roles",
        "original_offset",
        "bytecode_region_start",
        "bytecode_region_end",
        "scene_idx",
        "scene_entry_index",
        "speaker",
        "speaker_source",
        "body_text",
        "vm_channel",
        "vm_text_family",
        "vm_slot_id",
        "vm_block_label",
        "vm_block_start",
        "vm_block_end",
    ):
        value = _copy_key(item, key, side=side, diff=diff)
        if value is not None:
            entry[key] = value

    return entry


def _iter_cache_entries(json_path: Path) -> Iterable[Tuple[str, dict]]:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return []

    results: List[Tuple[str, dict]] = []

    for category in ("common", "script_only", "scriptf_only"):
        for item in data.get(category, []):
            if not isinstance(item, dict):
                continue
            side = "common" if category == "common" else ("script" if category == "script_only" else "scriptf")
            entry = _make_entry(item, file_name=json_path.name, category=category, side=side, diff=False)
            if isinstance(entry, dict):
                results.append((_entry_target(json_path.name), entry))

    for item in data.get("different", []):
        if not isinstance(item, dict):
            continue
        for side in ("script", "scriptf"):
            entry = _make_entry(item, file_name=json_path.name, category="different", side=side, diff=True)
            if isinstance(entry, dict):
                results.append((_entry_target(json_path.name), entry))

    return results


def _apply_existing_translations(
    entries: List[dict],
    *,
    existing_index: Dict[Tuple[str, str, int, str], dict],
    existing_unique_by_side_jp: Dict[Tuple[str, str], dict],
    existing_unique_by_jp: Dict[str, dict],
) -> int:
    del existing_unique_by_side_jp, existing_unique_by_jp
    carried = 0
    for entry in entries:
        key = (entry["file"], entry["side"], entry["offset"], entry["jp"])
        existing = existing_index.get(key)
        if not isinstance(existing, dict):
            continue
        changed = False
        for field in ("en", "speaker_en", "body_en"):
            value = str(existing.get(field) or "")
            if value:
                entry[field] = value
                changed = True
        if changed:
            carried += 1
    return carried


def _normalize_speaker_fields(entries: List[dict]) -> None:
    def _line_key(value: object) -> str:
        return str(value or "").replace("\u3000", " ").strip()

    def _strip_redundant_explicit_speaker(entry: dict, body_en: str) -> str:
        speaker_source = str(entry.get("speaker_source") or "")
        speaker = str(entry.get("speaker") or "")
        speaker_en = str(entry.get("speaker_en") or "")
        body_text = str(entry.get("body_text") or "")
        if speaker_source == "inherited":
            return body_en
        if not (speaker and speaker_en and body_text and body_en):
            return body_en
        body_lines = body_en.split("\n")
        if not body_lines:
            return body_en
        if _line_key(body_lines[0]) != _line_key(speaker_en):
            return body_en
        jp_body_lines = body_text.split("\n")
        if not jp_body_lines:
            return body_en
        if _line_key(jp_body_lines[0]) == _line_key(speaker):
            return body_en
        return "\n".join(body_lines[1:])

    speaker_candidates: Dict[str, set[str]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        speaker = str(entry.get("speaker") or "").strip()
        en = str(entry.get("en") or "")
        body_text = str(entry.get("body_text") or "")
        jp = str(entry.get("jp") or "")
        if not speaker:
            continue
        if body_text:
            if jp.startswith(speaker + "\n") and "\n" in en:
                speaker_candidates.setdefault(speaker, set()).add(en.split("\n", 1)[0])
        elif jp.strip() == speaker:
            speaker_candidates.setdefault(speaker, set()).add(en.strip())

    speaker_map: Dict[str, str] = {}
    for speaker, values in speaker_candidates.items():
        clean = {value.strip() for value in values if value and value.strip()}
        if len(clean) == 1:
            speaker_map[speaker] = next(iter(clean))

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        speaker = str(entry.get("speaker") or "").strip()
        en = str(entry.get("en") or "")
        body_text = str(entry.get("body_text") or "")
        jp = str(entry.get("jp") or "")
        if not speaker or not en:
            continue

        speaker_en = str(entry.get("speaker_en") or "")
        body_en = str(entry.get("body_en") or "")

        if not speaker_en:
            body_line_count = len(body_text.splitlines()) if body_text else 0
            cn_line_count = len(en.splitlines()) if en else 0
            if (
                body_text
                and jp.startswith(speaker + "\n")
                and "\n" in en
                and cn_line_count == body_line_count + 1
            ):
                speaker_en = en.split("\n", 1)[0]
            else:
                speaker_en = speaker_map.get(speaker, "")

        if body_text:
            if not body_en:
                if speaker_en and en.startswith(speaker_en + "\n"):
                    body_en = en[len(speaker_en) + 1:]
                else:
                    body_en = en
        else:
            body_en = ""

        body_en = _strip_redundant_explicit_speaker(entry, body_en)

        speaker_source = str(entry.get("speaker_source") or "")
        if speaker_source == "inherited":
            en = body_en
        elif speaker_en:
            en = speaker_en + ("\n" + body_en if body_en else "")
        elif body_en:
            en = body_en

        entry["en"] = en
        entry["speaker_en"] = speaker_en
        entry["body_en"] = body_en


def _write_cache(path: Path, entries: List[dict]) -> None:
    payload = {
        "schema": "translation_cache",
        "entries": entries,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="从 fresh 提取结果重建 cache 结构底座")
    parser.add_argument("--translated-dir", type=Path, default=DEFAULT_TRANSLATED_DIR)
    parser.add_argument("--existing-canonical-cache", type=Path, default=DEFAULT_CANONICAL_CACHE)
    parser.add_argument("--existing-eve-cache", type=Path, default=DEFAULT_EVE_CACHE)
    parser.add_argument("--existing-rl-cache", type=Path, default=DEFAULT_RL_CACHE)
    parser.add_argument("--canonical-cache", type=Path, default=DEFAULT_CANONICAL_CACHE)
    parser.add_argument("--eve-cache", type=Path, default=DEFAULT_EVE_CACHE)
    parser.add_argument("--rl-cache", type=Path, default=DEFAULT_RL_CACHE)
    args = parser.parse_args()

    json_files = _collect_json_files(args.translated_dir)
    if not json_files:
        raise SystemExit(f"没有可处理的提取 JSON: {args.translated_dir}")

    existing_indexes = {
        "canonical": _load_existing_index(args.existing_canonical_cache),
        "eve": _load_existing_index(args.existing_eve_cache),
        "rl": _load_existing_index(args.existing_rl_cache),
    }
    grouped_entries: Dict[str, List[dict]] = {
        "canonical": [],
        "eve": [],
        "rl": [],
    }

    for json_path in json_files:
        for target, entry in _iter_cache_entries(json_path):
            grouped_entries[target].append(entry)

    carried_counts = {
        target: _apply_existing_translations(
            entries,
            existing_index=existing_indexes[target][0],
            existing_unique_by_side_jp=existing_indexes[target][1],
            existing_unique_by_jp=existing_indexes[target][2],
        )
        for target, entries in grouped_entries.items()
    }

    for entries in grouped_entries.values():
        _normalize_speaker_fields(entries)

    _write_cache(args.canonical_cache, grouped_entries["canonical"])
    _write_cache(args.eve_cache, grouped_entries["eve"])
    _write_cache(args.rl_cache, grouped_entries["rl"])

    print("从 fresh 提取结果重建 cache")
    for target, path in (
        ("canonical", args.canonical_cache),
        ("eve", args.eve_cache),
        ("rl", args.rl_cache),
    ):
        print(
            f"  {path.name}: 条目 {len(grouped_entries[target])}, "
            f"沿用现有中文 {carried_counts[target]}"
        )


if __name__ == "__main__":
    main()
