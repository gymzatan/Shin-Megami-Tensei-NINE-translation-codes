# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from rebuild_cache_from_extracted import _collect_json_files, _iter_cache_entries


SCRIPT_DIR = Path(__file__).parent
CACHE_DIR = SCRIPT_DIR / "cache"
DEFAULT_TRANSLATED_DIR = SCRIPT_DIR / "translated"
DEFAULT_REVIEW_DIR = SCRIPT_DIR / "review"
DEFAULT_CACHE_PATH = CACHE_DIR / "translation_cache.json"
KANA_RE = re.compile(r"[ぁ-ゟァ-ヶヷ-ヺ]")


def _normalize_side(raw_side: object) -> Optional[str]:
    if not isinstance(raw_side, str):
        return None
    side = raw_side.strip().lower()
    if side not in {"common", "script", "scriptf"}:
        return None
    return side


def _normalize_int(value: object) -> Optional[int]:
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    return int(value)


def _normalize_part_lines(raw_part_lines: object) -> Optional[List[str]]:
    if not isinstance(raw_part_lines, list):
        return None
    normalized: List[str] = []
    for raw_line in raw_part_lines:
        if not isinstance(raw_line, str):
            return None
        normalized.append(raw_line)
    return normalized


def _copy_review_record(
    *,
    file_name: str,
    side: str,
    offset: Optional[int],
    jp: object,
    cn: object,
    speaker_en: object = "",
    body_en: object = "",
    part_lines: object = None,
) -> Optional[dict]:
    if not isinstance(jp, str) or not isinstance(cn, str):
        return None
    record = {
        "file": file_name,
        "side": side,
        "offset": offset,
        "jp": jp,
        "en": cn,
        "speaker_en": str(speaker_en or ""),
        "body_en": str(body_en or ""),
    }
    normalized_part_lines = _normalize_part_lines(part_lines)
    if normalized_part_lines is not None:
        record["part_lines"] = normalized_part_lines
    return record


def _iter_review_entries(review_path: Path) -> Iterable[dict]:
    if not review_path.exists():
        return []
    data = json.loads(review_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        return []

    file_name = review_path.name.replace(".review.json", ".json")
    results: List[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        side = _normalize_side(item.get("side"))
        offset = _normalize_int(item.get("offset"))
        if side is None:
            entry = _copy_review_record(
                file_name=file_name,
                side="common",
                offset=offset,
                jp=item.get("jp"),
                cn=item.get("en"),
                speaker_en=item.get("speaker_en"),
                body_en=item.get("body_en"),
                part_lines=item.get("part_lines"),
            )
            if entry is not None:
                results.append(entry)
        else:
            entry = _copy_review_record(
                file_name=file_name,
                side=side,
                offset=offset,
                jp=item.get("jp"),
                cn=item.get("en"),
                speaker_en=item.get("speaker_en"),
                body_en=item.get("body_en"),
                part_lines=item.get("part_lines"),
            )
            if entry is not None:
                results.append(entry)

        for side_name in ("script", "scriptf"):
            entry = _copy_review_record(
                file_name=file_name,
                side=side_name,
                offset=offset,
                jp=item.get(f"{side_name}_jp", item.get(f"{side_name}_text")),
                cn=item.get(f"{side_name}_en", item.get(f"{side_name}_english")),
                speaker_en=item.get(f"{side_name}_speaker_en"),
                body_en=item.get(f"{side_name}_body_en"),
                part_lines=item.get(f"{side_name}_part_lines", item.get("part_lines")),
            )
            if entry is not None:
                results.append(entry)
    return results


def _load_cache(cache_path: Path) -> Tuple[dict, List[dict]]:
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise RuntimeError(f"cache 结构非法: {cache_path}")
    return data, data["entries"]


def _build_cache_index(entries: List[dict]) -> Dict[Tuple[str, str, int, str], dict]:
    index: Dict[Tuple[str, str, int, str], dict] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        file_name = entry.get("file")
        side = _normalize_side(entry.get("side"))
        offset = _normalize_int(entry.get("offset"))
        jp = entry.get("jp")
        if not isinstance(file_name, str) or side is None or offset is None or not isinstance(jp, str):
            continue
        index[(file_name, side, offset, jp)] = entry
    return index


def _apply_review_to_cache_entry(cache_entry: dict, review_entry: dict) -> bool:
    changed = False
    for key in ("en", "speaker_en", "body_en"):
        review_value = str(review_entry.get(key) or "")
        if str(cache_entry.get(key) or "") != review_value:
            cache_entry[key] = review_value
            changed = True
    review_part_lines = _normalize_part_lines(review_entry.get("part_lines"))
    cache_part_lines = _normalize_part_lines(cache_entry.get("part_lines"))
    if review_part_lines is None:
        if cache_part_lines is not None:
            cache_entry.pop("part_lines", None)
            changed = True
    elif cache_part_lines != review_part_lines:
        cache_entry["part_lines"] = review_part_lines
        changed = True
    return changed


def _apply_review_to_cache_entry_fill_only(cache_entry: dict, review_entry: dict) -> bool:
    changed = False
    for key in ("en", "speaker_en", "body_en"):
        if str(cache_entry.get(key) or ""):
            continue
        review_value = str(review_entry.get(key) or "")
        if not review_value:
            continue
        cache_entry[key] = review_value
        changed = True
    review_part_lines = _normalize_part_lines(review_entry.get("part_lines"))
    if review_part_lines is not None and _normalize_part_lines(cache_entry.get("part_lines")) is None:
        cache_entry["part_lines"] = review_part_lines
        changed = True
    return changed


def _sequence_align_indices(current_entries: Sequence[dict], review_entries: Sequence[dict]) -> List[Tuple[int, int]]:
    current_tokens = [str(entry.get("jp") or "") for entry in current_entries]
    review_tokens = [str(entry.get("jp") or "") for entry in review_entries]
    matcher = SequenceMatcher(None, current_tokens, review_tokens, autojunk=False)
    pairs: List[Tuple[int, int]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            continue
        for current_idx, review_idx in zip(range(i1, i2), range(j1, j2)):
            pairs.append((current_idx, review_idx))
    return pairs


def _current_entries_by_file_side(
    translated_dir: Path,
    *,
    patterns: Sequence[str],
    target_cache: str,
) -> Dict[Tuple[str, str], List[dict]]:
    grouped: Dict[Tuple[str, str], List[dict]] = {}
    for pattern in patterns:
        for json_path in _collect_json_files(translated_dir):
            if not json_path.match(pattern):
                continue
            for target, entry in _iter_cache_entries(json_path):
                if target != target_cache:
                    continue
                key = (str(entry["file"]), str(entry["side"]))
                grouped.setdefault(key, []).append(entry)
    for entries in grouped.values():
        entries.sort(key=lambda item: (int(item["offset"]), str(item["jp"])))
    return grouped


def _review_entries_by_file_side(
    review_dir: Path,
    *,
    patterns: Sequence[str],
) -> Dict[Tuple[str, str], List[dict]]:
    grouped: Dict[Tuple[str, str], List[dict]] = {}
    for pattern in patterns:
        review_pattern = pattern.replace(".json", ".review.json")
        for review_path in sorted(review_dir.glob(review_pattern)):
            for entry in _iter_review_entries(review_path):
                key = (str(entry["file"]), str(entry["side"]))
                grouped.setdefault(key, []).append(entry)
    return grouped


def _translated_entries_by_file_side(
    translated_dir: Path,
    *,
    patterns: Sequence[str],
    target_cache: str,
) -> Dict[Tuple[str, str], List[dict]]:
    grouped: Dict[Tuple[str, str], List[dict]] = {}
    for pattern in patterns:
        for json_path in _collect_json_files(translated_dir):
            if not json_path.match(pattern):
                continue
            for target, entry in _iter_cache_entries(json_path):
                if target != target_cache:
                    continue
                cn = str(entry.get("en") or "")
                speaker_en = str(entry.get("speaker_en") or "")
                body_en = str(entry.get("body_en") or "")
                if not (cn or speaker_en or body_en):
                    continue
                key = (str(entry["file"]), str(entry["side"]))
                grouped.setdefault(key, []).append(entry)
    for entries in grouped.values():
        entries.sort(key=lambda item: (int(item["offset"]), str(item["jp"])))
    return grouped


def _cache_entries_by_file_side(
    cache_path: Path,
    *,
    patterns: Sequence[str],
) -> Dict[Tuple[str, str], List[dict]]:
    data, entries = _load_cache(cache_path)
    del data
    grouped: Dict[Tuple[str, str], List[dict]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        file_name = str(entry.get("file") or "")
        side = _normalize_side(entry.get("side"))
        jp = str(entry.get("jp") or "")
        cn = str(entry.get("en") or "")
        if not file_name or side is None or not jp or not cn:
            continue
        if not any(Path(file_name).match(pattern) for pattern in patterns):
            continue
        grouped.setdefault((file_name, side), []).append(entry)
    for entries in grouped.values():
        entries.sort(key=lambda item: (int(item["offset"]), str(item["jp"])))
    return grouped


def _cache_structured_sources(
    cache_path: Path,
    *,
    patterns: Sequence[str],
) -> Dict[Tuple[str, str], List[Tuple[str, str]]]:
    data, entries = _load_cache(cache_path)
    del data
    grouped: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        file_name = str(entry.get("file") or "")
        side = _normalize_side(entry.get("side"))
        full_jp = str(entry.get("jp") or "")
        full_en = str(entry.get("en") or "")
        if not file_name or side is None or not full_jp or not full_en:
            continue
        if not any(Path(file_name).match(pattern) for pattern in patterns):
            continue
        grouped.setdefault((file_name, side), []).append((full_jp, full_en))
    return grouped


def _project_unique_en_slice(target_jp: str, sources: Sequence[Tuple[str, str]]) -> Optional[str]:
    target_lines = target_jp.split("\n")
    candidates: set[str] = set()
    for full_jp, full_en in sources:
        source_lines = full_jp.split("\n")
        en_lines = full_en.split("\n")
        if len(source_lines) != len(en_lines):
            continue
        if len(source_lines) < len(target_lines):
            continue
        for start in range(len(source_lines) - len(target_lines) + 1):
            if source_lines[start:start + len(target_lines)] != target_lines:
                continue
            candidates.add("\n".join(en_lines[start:start + len(target_lines)]))
    if len(candidates) == 1:
        return next(iter(candidates))
    return None


def _project_unique_structured_en_slice(current_entry: dict, sources: Sequence[Tuple[str, str]]) -> Optional[str]:
    speaker = str(current_entry.get("speaker") or "").strip()
    body_text = str(current_entry.get("body_text") or "")
    if not speaker or not body_text:
        return None

    body_lines = body_text.split("\n")
    candidates: set[str] = set()
    for full_jp, full_en in sources:
        if full_jp == body_text and full_en:
            candidates.add(full_en)
        source_lines = full_jp.split("\n")
        en_lines = full_en.split("\n")
        if len(source_lines) != len(en_lines):
            continue
        if len(source_lines) < len(body_lines) + 1:
            continue
        if not source_lines or source_lines[0].strip() != speaker:
            continue

        source_speaker_en = en_lines[0]
        source_body_lines = source_lines[1:]
        source_body_en_lines = en_lines[1:]
        for start in range(len(source_body_lines) - len(body_lines) + 1):
            if source_body_lines[start:start + len(body_lines)] != body_lines:
                continue
            body_en = "\n".join(source_body_en_lines[start:start + len(body_lines)])
            if body_en:
                candidates.add(body_en)
    if len(candidates) == 1:
        return next(iter(candidates))
    return None


def _project_unique_structured_speaker_en(
    current_entry: dict,
    sources: Sequence[Tuple[str, str]],
) -> Optional[str]:
    speaker = str(current_entry.get("speaker") or "").strip()
    body_text = str(current_entry.get("body_text") or "")
    if not speaker:
        return None

    body_lines = body_text.split("\n") if body_text else []
    candidates: set[str] = set()
    for full_jp, full_en in sources:
        if full_jp.strip() == speaker and full_en:
            candidates.add(full_en.split("\n")[0])
        source_lines = full_jp.split("\n")
        en_lines = full_en.split("\n")
        if len(source_lines) != len(en_lines):
            continue
        if not source_lines or source_lines[0].strip() != speaker:
            continue
        if body_lines:
            source_body_lines = source_lines[1:]
            matched = any(
                source_body_lines[start:start + len(body_lines)] == body_lines
                for start in range(len(source_body_lines) - len(body_lines) + 1)
            )
            if not matched:
                continue
        if en_lines[0]:
            candidates.add(en_lines[0])
    if len(candidates) == 1:
        return next(iter(candidates))
    return None


def _is_structured_cache_entry(entry: dict) -> bool:
    return bool(
        str(entry.get("speaker") or "").strip()
        and str(entry.get("body_text") or "")
    )


def _compose_projected_en(cache_entry: dict, speaker_en: str, body_en: str) -> str:
    speaker_source = str(cache_entry.get("speaker_source") or "")
    if speaker_source == "inherited":
        return body_en
    if speaker_en:
        return speaker_en + ("\n" + body_en if body_en else "")
    return body_en


def _project_source_entry_to_cache_shape(cache_entry: dict, source_entry: dict) -> dict:
    source_en = str(source_entry.get("en") or "")
    source_speaker_en = str(source_entry.get("speaker_en") or "")
    source_body_en = str(source_entry.get("body_en") or "")
    source_part_lines = _normalize_part_lines(source_entry.get("part_lines"))
    if not _is_structured_cache_entry(cache_entry):
        projected = {
            "en": source_en,
            "speaker_en": source_speaker_en,
            "body_en": source_body_en,
        }
        if source_part_lines is not None:
            projected["part_lines"] = source_part_lines
        return projected

    speaker = str(cache_entry.get("speaker") or "").strip()
    body_text = str(cache_entry.get("body_text") or "")
    source_jp = str(source_entry.get("jp") or "")
    if not source_body_en:
        source_body_en = _project_unique_structured_en_slice(
            cache_entry,
            [(source_jp, source_en)],
        ) or ""
        if not source_body_en and source_jp == body_text:
            source_body_en = source_en

    if not source_speaker_en:
        source_jp_lines = source_jp.split("\n")
        source_en_lines = source_en.split("\n")
        if (
            speaker
            and source_jp_lines
            and source_en_lines
            and len(source_jp_lines) == len(source_en_lines)
            and source_jp_lines[0].strip() == speaker
        ):
            source_speaker_en = source_en_lines[0]
        else:
            source_speaker_en = str(cache_entry.get("speaker_en") or "")

    projected = {
        "en": _compose_projected_en(cache_entry, source_speaker_en, source_body_en),
        "speaker_en": source_speaker_en,
        "body_en": source_body_en,
    }
    if source_part_lines is not None:
        projected["part_lines"] = source_part_lines
    return projected


def _variant_sides_for_target(side: str) -> Tuple[str, ...]:
    normalized = _normalize_side(side) or "common"
    if normalized == "common":
        return ("common", "script", "scriptf")
    return (normalized, "common")


def _structured_slices_from_entries(entries: Sequence[dict]) -> List[Tuple[str, str]]:
    slices: List[Tuple[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        jp = str(entry.get("jp") or "")
        cn = str(entry.get("en") or "")
        if not jp or not cn:
            continue
        slices.append((jp, cn))
    return slices


def _build_global_exact_source_index(
    source_map: Dict[Tuple[str, str], List[dict]],
) -> Dict[str, List[dict]]:
    grouped: Dict[str, List[dict]] = {}
    for entries in source_map.values():
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            jp = str(entry.get("jp") or "")
            cn = str(entry.get("en") or "")
            if not jp or not cn:
                continue
            grouped.setdefault(jp, []).append(entry)
    return grouped


def _resolve_unique_exact_source_entry(entries: Sequence[dict]) -> Optional[dict]:
    variants: Dict[Tuple[str, str, str], dict] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        cn = str(entry.get("en") or "")
        if not cn:
            continue
        key = (
            cn,
            str(entry.get("speaker_en") or ""),
            str(entry.get("body_en") or ""),
        )
        variants.setdefault(key, entry)
    if len(variants) == 1:
        return next(iter(variants.values()))
    return None


def _normalize_cache_speaker_fields(cache_entries: Sequence[dict]) -> None:
    def _line_key(value: object) -> str:
        return str(value or "").replace("\u3000", " ").strip()

    for entry in cache_entries:
        if not isinstance(entry, dict):
            continue
        cn = str(entry.get("en") or "")
        speaker_en = str(entry.get("speaker_en") or "")
        body_en = str(entry.get("body_en") or "")
        speaker_source = str(entry.get("speaker_source") or "")
        speaker = str(entry.get("speaker") or "")
        body_text = str(entry.get("body_text") or "")

        if speaker_source == "inherited":
            if body_en:
                cn = body_en
        elif speaker_en:
            cn = speaker_en + ("\n" + body_en if body_en else "")
        elif body_en:
            cn = body_en

        entry["en"] = cn
        entry["speaker_en"] = speaker_en
        entry["body_en"] = body_en


def _prune_redundant_common_side_entries(cache_data: dict) -> int:
    entries = cache_data.get("entries")
    if not isinstance(entries, list):
        return 0

    base_candidates: Dict[Tuple[str, str], List[dict]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("category") or "") != "common":
            continue
        if _normalize_side(entry.get("side")) != "common":
            continue
        file_name = str(entry.get("file") or "")
        jp = str(entry.get("jp") or "")
        if not file_name or not jp:
            continue
        base_candidates.setdefault((file_name, jp), []).append(entry)

    unique_base_payload: Dict[Tuple[str, str], Tuple[str, str, str, Optional[Tuple[str, ...]]]] = {}
    for key, values in base_candidates.items():
        payloads = {
            (
                str(value.get("en") or ""),
                str(value.get("speaker_en") or ""),
                str(value.get("body_en") or ""),
                tuple(part_lines) if (part_lines := _normalize_part_lines(value.get("part_lines"))) is not None else None,
            )
            for value in values
        }
        if len(payloads) == 1:
            unique_base_payload[key] = next(iter(payloads))

    kept: List[dict] = []
    pruned = 0
    for entry in entries:
        if not isinstance(entry, dict):
            kept.append(entry)
            continue
        if str(entry.get("category") or "") != "common":
            kept.append(entry)
            continue
        side = _normalize_side(entry.get("side"))
        if side not in {"script", "scriptf"}:
            kept.append(entry)
            continue
        entry_en = str(entry.get("en") or "")
        entry_speaker_en = str(entry.get("speaker_en") or "")
        entry_body_en = str(entry.get("body_en") or "")
        entry_jp = str(entry.get("jp") or "")
        if not entry_en and not entry_body_en:
            pruned += 1
            continue
        if "\n" in entry_jp and entry_speaker_en and not entry_body_en and entry_en == entry_speaker_en:
            pruned += 1
            continue
        base_payload = unique_base_payload.get((str(entry.get("file") or ""), str(entry.get("jp") or "")))
        if base_payload is None:
            kept.append(entry)
            continue
        side_part_lines = _normalize_part_lines(entry.get("part_lines"))
        side_payload = (
            str(entry.get("en") or ""),
            str(entry.get("speaker_en") or ""),
            str(entry.get("body_en") or ""),
            tuple(side_part_lines) if side_part_lines is not None else None,
        )
        if side_payload == base_payload:
            pruned += 1
            continue
        kept.append(entry)

    if pruned:
        cache_data["entries"] = kept
    return pruned


def sync_review_to_cache(
    *,
    translated_dir: Path,
    source_dir: Path,
    cache_path: Path,
    patterns: Sequence[str],
    fill_only: bool = False,
    source_kind: str = "review",
    target_cache: str = "canonical",
) -> dict:
    cache_data, cache_entries = _load_cache(cache_path)
    cache_index = _build_cache_index(cache_entries)
    current_map = _current_entries_by_file_side(
        translated_dir,
        patterns=patterns,
        target_cache=target_cache,
    )
    structured_sources: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
    if source_kind == "review":
        source_map = _review_entries_by_file_side(source_dir, patterns=patterns)
    elif source_kind == "translated":
        source_map = _translated_entries_by_file_side(
            source_dir,
            patterns=patterns,
            target_cache=target_cache,
        )
    elif source_kind == "cache":
        source_map = _cache_entries_by_file_side(source_dir, patterns=patterns)
        structured_sources = _cache_structured_sources(source_dir, patterns=patterns)
    else:
        raise RuntimeError(f"不支持的 source_kind: {source_kind}")
    global_exact_sources = _build_global_exact_source_index(source_map)

    exact_hits = 0
    exact_matches = 0
    exact_noop_matches = 0
    sequence_hits = 0
    sequence_matches = 0
    sequence_noop_matches = 0
    slice_hits = 0
    slice_matches = 0
    slice_noop_matches = 0
    stale_source_entries = 0
    created_entries = 0

    for file_side, current_entries in current_map.items():
        file_name, side = file_side
        source_entries = source_map.get(file_side, [])
        if not source_entries:
            source_entries = []

        matched_current: set[int] = set()
        matched_source: set[int] = set()

        for source_idx, source_entry in enumerate(source_entries):
            offset = source_entry.get("offset")
            if offset is None:
                continue
            key = (
                str(source_entry["file"]),
                str(source_entry["side"]),
                int(offset),
                str(source_entry["jp"]),
            )
            cache_entry = cache_index.get(key)
            if cache_entry is None:
                continue
            apply_fn = _apply_review_to_cache_entry_fill_only if fill_only else _apply_review_to_cache_entry
            exact_hits += 1
            projected_source_entry = _project_source_entry_to_cache_shape(cache_entry, source_entry)
            if apply_fn(cache_entry, projected_source_entry):
                exact_matches += 1
            else:
                exact_noop_matches += 1
            matched_source.add(source_idx)
            for current_idx, current_entry in enumerate(current_entries):
                if (
                    int(current_entry["offset"]) == int(offset)
                    and str(current_entry["jp"]) == str(source_entry["jp"])
                ):
                    matched_current.add(current_idx)
                    break

        unmatched_current = [
            entry for idx, entry in enumerate(current_entries) if idx not in matched_current
        ]
        unmatched_source = [
            entry for idx, entry in enumerate(source_entries) if idx not in matched_source
        ]
        for current_idx, source_idx in _sequence_align_indices(unmatched_current, unmatched_source):
            current_entry = unmatched_current[current_idx]
            source_entry = unmatched_source[source_idx]
            key = (
                str(current_entry["file"]),
                str(current_entry["side"]),
                int(current_entry["offset"]),
                str(current_entry["jp"]),
            )
            cache_entry = cache_index.get(key)
            if cache_entry is None:
                cache_entry = dict(current_entry)
                cache_entry.setdefault("speaker_en", "")
                cache_entry.setdefault("body_en", "")
                cache_entries.append(cache_entry)
                cache_index[key] = cache_entry
                created_entries += 1
            apply_fn = _apply_review_to_cache_entry_fill_only if fill_only else _apply_review_to_cache_entry
            sequence_hits += 1
            projected_source_entry = _project_source_entry_to_cache_shape(cache_entry, source_entry)
            if apply_fn(cache_entry, projected_source_entry):
                sequence_matches += 1
            else:
                sequence_noop_matches += 1

        variant_entries: List[dict] = []
        variant_sides = _variant_sides_for_target(side)
        for variant_side in variant_sides:
            variant_entries.extend(source_map.get((file_name, variant_side), []))

        if source_kind == "cache":
            source_slices: List[Tuple[str, str]] = []
            for variant_side in variant_sides:
                source_slices.extend(structured_sources.get((file_name, variant_side), []))
        else:
            source_slices = _structured_slices_from_entries(variant_entries)

        for current_entry in current_entries:
            key = (
                str(current_entry["file"]),
                str(current_entry["side"]),
                int(current_entry["offset"]),
                str(current_entry["jp"]),
            )
            cache_entry = cache_index.get(key)
            if cache_entry is None:
                cache_entry = dict(current_entry)
                cache_entry.setdefault("speaker_en", "")
                cache_entry.setdefault("body_en", "")
                cache_entries.append(cache_entry)
                cache_index[key] = cache_entry
                created_entries += 1

            candidates: set[str] = set()
            target_jp = str(current_entry["jp"])
            structured_target = bool(
                str(current_entry.get("speaker") or "").strip()
                and str(current_entry.get("body_text") or "")
            )
            exact_variant_entry = _resolve_unique_exact_source_entry(
                [
                    source_entry
                    for source_entry in variant_entries
                    if str(source_entry.get("jp") or "") == target_jp
                ]
            )
            apply_fn = _apply_review_to_cache_entry_fill_only if fill_only else _apply_review_to_cache_entry
            if exact_variant_entry is not None:
                slice_hits += 1
                projected_source_entry = _project_source_entry_to_cache_shape(cache_entry, exact_variant_entry)
                if apply_fn(cache_entry, projected_source_entry):
                    slice_matches += 1
                else:
                    slice_noop_matches += 1
                continue

            if structured_target:
                projected_body_en = _project_unique_structured_en_slice(current_entry, source_slices)
                projected_speaker_en = _project_unique_structured_speaker_en(current_entry, source_slices)
                current_speaker_en = str(cache_entry.get("speaker_en") or "")
                current_body_en = str(cache_entry.get("body_en") or "")
                resolved_speaker_en = projected_speaker_en or current_speaker_en
                resolved_body_en = projected_body_en or current_body_en
                body_text = str(current_entry.get("body_text") or "")
                can_apply_structured_projection = bool(projected_body_en)
                if not body_text.strip() and projected_speaker_en:
                    can_apply_structured_projection = True
                if current_body_en and projected_speaker_en:
                    can_apply_structured_projection = True
                if (
                    can_apply_structured_projection
                    and
                    (projected_speaker_en or projected_body_en)
                    and (
                        resolved_speaker_en != current_speaker_en
                        or resolved_body_en != current_body_en
                    )
                ):
                    projected_entry = {
                        "en": _compose_projected_en(
                            cache_entry,
                            resolved_speaker_en,
                            resolved_body_en,
                        ),
                        "speaker_en": resolved_speaker_en,
                        "body_en": resolved_body_en,
                    }
                    slice_hits += 1
                    if apply_fn(cache_entry, projected_entry):
                        slice_matches += 1
                    else:
                        slice_noop_matches += 1
                    continue
            else:
                exact_en = {
                    str(source_entry.get("en") or "").strip()
                    for source_entry in variant_entries
                    if str(source_entry.get("jp") or "") == target_jp
                    and str(source_entry.get("en") or "").strip()
                }
                if len(exact_en) == 1:
                    candidates.add(next(iter(exact_en)))

                projected_en = _project_unique_en_slice(target_jp, source_slices)
                if projected_en:
                    candidates.add(projected_en)

            if len(candidates) != 1:
                exact_source_entry = _resolve_unique_exact_source_entry(
                    global_exact_sources.get(target_jp, [])
                )
                if exact_source_entry is None:
                    continue
                slice_hits += 1
                projected_source_entry = _project_source_entry_to_cache_shape(cache_entry, exact_source_entry)
                if apply_fn(cache_entry, projected_source_entry):
                    slice_matches += 1
                else:
                    slice_noop_matches += 1
                continue

            projected_body_en = next(iter(candidates))
            projected_speaker_en = str(cache_entry.get("speaker_en") or "")
            if structured_target:
                projected_speaker_en = (
                    _project_unique_structured_speaker_en(current_entry, source_slices)
                    or projected_speaker_en
                )
            projected_en = _compose_projected_en(
                cache_entry,
                projected_speaker_en,
                projected_body_en,
            )
            projected_entry = {
                "en": projected_en,
                "speaker_en": projected_speaker_en,
                "body_en": projected_body_en,
            }
            slice_hits += 1
            if apply_fn(cache_entry, projected_entry):
                slice_matches += 1
            else:
                slice_noop_matches += 1

        current_jps = {str(entry["jp"]) for entry in current_entries}
        for idx, source_entry in enumerate(source_entries):
            if idx in matched_source:
                continue
            if str(source_entry["jp"]) not in current_jps:
                stale_source_entries += 1

    _normalize_cache_speaker_fields(cache_entries)
    pruned_entries = _prune_redundant_common_side_entries(cache_data)
    cache_path.write_text(json.dumps(cache_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "exact_hits": exact_hits,
        "exact_matches": exact_matches,
        "exact_noop_matches": exact_noop_matches,
        "sequence_hits": sequence_hits,
        "sequence_matches": sequence_matches,
        "sequence_noop_matches": sequence_noop_matches,
        "slice_hits": slice_hits,
        "slice_matches": slice_matches,
        "slice_noop_matches": slice_noop_matches,
        "created_entries": created_entries,
        "stale_source_entries": stale_source_entries,
        "normalized_exact_variants": 0,
        "pruned_redundant_common_side_entries": pruned_entries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="将 review 精确投影回当前 extracted canonical cache")
    parser.add_argument("--translated-dir", type=Path, default=DEFAULT_TRANSLATED_DIR)
    parser.add_argument("--review-dir", type=Path, default=DEFAULT_REVIEW_DIR)
    parser.add_argument(
        "--source-kind",
        choices=("review", "translated", "cache"),
        default="review",
        help="authority source 类型",
    )
    parser.add_argument(
        "--target-cache",
        choices=("canonical", "eve", "rl"),
        default="canonical",
        help="当前 translated 里要投影的目标缓存类型",
    )
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE_PATH)
    parser.add_argument("--fill-only", action="store_true", help="只填充 cache 中仍为空的英文字段")
    parser.add_argument(
        "--pattern",
        action="append",
        default=[],
        help="仅处理匹配的 translated 文件名模式，例如 aku*.mgs.json",
    )
    args = parser.parse_args()

    patterns = args.pattern or ["*.json"]
    report = sync_review_to_cache(
        translated_dir=args.translated_dir,
        source_dir=args.review_dir,
        cache_path=args.cache,
        patterns=patterns,
        fill_only=args.fill_only,
        source_kind=args.source_kind,
        target_cache=args.target_cache,
    )
    print(f"{args.source_kind} -> cache 同步完成")
    for key in (
        "exact_hits",
        "exact_matches",
        "exact_noop_matches",
        "sequence_hits",
        "sequence_matches",
        "sequence_noop_matches",
        "slice_hits",
        "slice_matches",
        "slice_noop_matches",
        "created_entries",
        "stale_source_entries",
        "normalized_exact_variants",
        "pruned_redundant_common_side_entries",
    ):
        print(f"  {key}: {report[key]}")


if __name__ == "__main__":
    main()
