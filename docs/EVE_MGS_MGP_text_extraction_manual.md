# EVE / MGS / MGP Text Extraction and Writeback Manual

`XBE`-level semantics are defined by [EVE_XBE_final_verified_report.md](./EVE_XBE_final_verified_report.md).  
This document only explains how the current package implements those conclusions.

## Relevant files in this package

The script pipeline for `EVE / MGS / MGP` currently uses:

- `extract_scripts.py`
- `mgp_vm.py`
- `sync_review_to_cache.py`
- `apply_cache.py`
- `write_script_binaries.py`
- `apply_xbe.py`

The related data sources are:

- `script_tools/review/*.review.json`
- `script_tools/cache/translation_cache.json`
- `script_tools/cache/EVE_cache.json`
- `script_tools/cache/RL_cache.json`
- `script_tools/translated/*.json`
- `script_tools/sources/xbe_strings.json`
- `script_tools/sources/rts_messages.json`

In the current package layout:

- `review` and `translated` contain script translations only
- `script_tools/sources/xbe_strings.json` is separate and dedicated to `XBE`
- `script_tools/sources/rts_messages.json` is separate and dedicated to `RTS`

## Container layer

- Top-level `MGP` files are parsed as `u16 version + u16 scene_count + scene offset table`.
- In `EVE.mgp`, the top-level dword table is just `scene_offsets[]`.
- `MGS` files are interpreted as single-scene containers according to the real `default.xbe` loader behavior.
- Both `MGS` and `MGP scene-local` nested blocks are interpreted as `7E 00 + 4 meaningful dwords`.
- The `local_text` table uses the same layout:
  - `u16 count`
  - `count * u8 lengths`
  - `u16 total_bytes`
  - `records`
- For large `MGS` files, `total_bytes` is still treated with 16-bit wraparound during both extraction and reconstruction.

## Extraction layer

- `extract_scripts.py` uses scene-local VM extraction and no longer relies on the older text-scan heuristics.
- CFG pass starts are collected from `XBE` control flow, covering:
  - root
  - child-scene
  - label
  - stop-resume
- Current explicit text events include:
  - `0x01 / 0x02`
  - `0x1A / 0x26 / 0x58`
  - `0x21 / 0x2F`
  - `0x55 / 0x72`
- `0x01` is preserved as the speaker storage line.
- Continued body lines may inherit display speaker context, but the inherited display speaker is not written back into the physical text slot.
- Standalone `local_text` records that are not referenced by bytecode are not emitted.

Each extracted entry preserves the metadata required for exact writeback:

- `offset`
- `original_offset`
- `scene_idx`
- `scene_entry_index`
- `vm_channel`
- `vm_text_family`
- `vm_slot_id`
- `vm_block_start`
- `vm_block_end`
- `parts`
- `pages`
- `storage_jp_lines`
- `storage_line_roles`
- `part_line_map`

In practice:

- `offset` is the bytecode event start
- `original_offset` is the original physical `local_text` slot
- `pages[]` preserves the real page-block structure

## Review / cache / translated layer

The current authority chain is:

1. `script_tools/review/*.review.json`
2. `script_tools/cache/translation_cache.json` / `script_tools/cache/EVE_cache.json` / `script_tools/cache/RL_cache.json`
3. `script_tools/translated/*.json`

Meaning:

- `review` is the manual authority
- the three cache files are the structured authority cache layer
- `translated` is only the writer input, not the manual source of truth

Normal sync order:

1. `sync_review_to_cache.py`
2. `apply_cache.py`
3. `write_script_binaries.py`

Exact matching rules:

- canonical script entries use exact `(file, side, offset/ref, jp)`
- `EVE` and `RL` allow exact full-text and exact `speaker + body` matching
- `part_lines` only survive if they are explicitly present in the cache record
- if the exact record does not explicitly carry `part_lines`, stale leftovers are removed so the writer can rebuild payloads from the current target text

## RL-specific notes

- `RL` still runs on the same `XBE` VM. There is no filename-specific interpreter.
- Output must remain legal for the same opcode / label / jump structure.
- Continuation-line indentation is only applied when the original Japanese block already uses indentation.
- `RL` block splitting only treats `「` as an inline speaker start.
- `『...』` is treated as quoted body text, not as a new chunk trigger.

## Writeback layer

- `write_script_binaries.py` performs exact writeback against scene-local `local_text + bytecode`.
- In default exact mode, a single payload may contain multiple target-language lines.
- The writer does not hardcode a one-payload-per-line rule.
- Explicit layout rewrites require:
  - `part_lines`
  - `target_pages`
- Page count must remain consistent with the original `pages`.
- The writer rebuilds text opcode sequences per page block instead of forcing the target text to mirror the Japanese payload count.
- When payload sizes change, the writer also relocates:
  - `label_offsets`
  - `0x15`
  - `0x16`

Rebuilt structures:

- `MGS`
  - scene code
  - `local_text table`
  - child table
  - target table
  - the four header dwords
- `MGP`
  - scene code
  - scene-local text table
  - top-level scene table

If one `local_text` slot must resolve to different target strings at different bytecode call sites, the writer uses clone / repoint behavior.

## Separation kept in this package

This package deliberately keeps three distinct source layers:

- scripts: `review/`, the three cache files, and `translated/`
- `XBE`: `script_tools/sources/xbe_strings.json`
- `RTS`: `script_tools/sources/rts_messages.json`

Therefore:

- do not move `XBE` or `RTS` data back into `review` or `translated`
- do not apply script-authority rules to `XBE` or `RTS`
- do not add fallback behavior to compensate for older outputs

## Recommended workflow

1. edit `script_tools/review/*.review.json`
2. run `sync_review_to_cache.py`
3. run `apply_cache.py`
4. run `write_script_binaries.py`
5. when needed, run:
   - `apply_xbe.py`
   - `apply_rts_scripts.py`

## Package limitation

This package does not bundle the original game dump. It only preserves:

- the current scripts and data model
- the current writeback entry points
- the current documentation

If you need to re-verify the low-level conclusions, you still need your own original:

- `default.xbe`
- `Media/Script/*.mg*`

This document describes how the current package uses the verified conclusions. It does not duplicate the raw evidence files.
