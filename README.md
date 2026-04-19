# SMT NINE English Translation Source Package

This directory is a cleaned shareable workspace rebuilt from the current active implementation. It is not an old snapshot of `smt9chn`.

It keeps the current working pipeline while switching the target-language data model to English:

- review/cache entries use `en`
- writer inputs and RTS/XBE sources use `english`
- speaker/body splits use `speaker_en` and `body_en`
- all target-language values are intentionally blank for future manual translation

What this package keeps:

- the active script writeback tools and helper modules
- the full `review` authority and regeneratable cache outputs
- the active `translated` writer inputs
- separate `XBE` and `RTS` translation sources
- the current font build scripts, mapping tables, font inputs, and generated outputs
- the current workflow and reverse-engineering documentation

What this package intentionally excludes:

- runtime and packaging outputs such as `Media/`, `DDS9/`, ISO files, and live deployment trees
- obsolete backups and one-off repair snapshots
- machine-local temporary reports and intermediate validation dumps

## Layout

```text
smt9eng/
├── LICENSE
├── README.md
├── docs/
├── reference/
├── font_pipeline/
└── script_tools/
```

## Directory Guide

- `docs/`
  - `docs/deployment_guide.md`
  - `docs/script_writeback_pipeline.md`
  - `docs/FILE_INDEX.md`
  - `docs/THIRD_PARTY_NOTICES.md`
  - `docs/RELEASE_GUIDE.md`
  - `docs/font_and_writeback_pipeline_guide.md`
  - `docs/EVE_XBE_final_verified_report.md`
  - `docs/EVE_MGS_MGP_text_extraction_manual.md`
- `reference/`
  - root-level name lists and retained font/table reference files
- `font_pipeline/`
  - the current font build scripts, tables, TTF inputs, and `f24/f18` outputs
- `script_tools/`
  - main pipeline scripts, helper modules, and category-specific data folders
  - `cache/`
  - `data/`
  - `review/`
  - `sources/`
  - `translated/`

## Active Authorities

- manual authority: `script_tools/review/*.review.json`
- regeneratable cache outputs:
  - `script_tools/cache/translation_cache.json`
  - `script_tools/cache/EVE_cache.json`
  - `script_tools/cache/RL_cache.json`
- writer inputs: `script_tools/translated/*.json`
- XBE source: `script_tools/sources/xbe_strings.json`
- RTS source: `script_tools/sources/rts_messages.json`
- active text table: `font_pipeline/final_game_f24_full.tbl`

## `script_tools` Minimal Set

Retained scripts and modules:

- `extract_scripts.py`
- `sync_review_to_cache.py`
- `apply_cache.py`
- `write_script_binaries.py`
- `regenerate_caches.py`
- `script_binary_helpers.py`
- `apply_xbe.py`
- `extract_rts_scripts.py`
- `apply_rts_scripts.py`
- `patch_hdd_rts.py`
- `translate_context.py`
- `count_hanzi.py`
- `build_final_hanzi_table.py`
- `cache_paths.py`
- `eve_storage_layout.py`
- `fullwidth_ascii.py`
- `mgp_vm.py`
- `rebuild_cache_from_extracted.py`
- `rts_scripts_common.py`
- `xbe_percent_marks.py`

Retained data and notes:

- `script_tools/data/hanzi_frequency.txt`
- `docs/font_and_writeback_pipeline_guide.md`
- `docs/EVE_XBE_final_verified_report.md`
- `docs/EVE_MGS_MGP_text_extraction_manual.md`
- `script_tools/sources/xbe_strings.json`
- `script_tools/sources/rts_messages.json`

## External Prerequisites Not Bundled Here

This package is meant for source sharing. It does not include original game assets. To extract, write back, deploy, or rebuild from scratch, you still need your own game dump providing:

- `backup/default.xbe`
- `backup/Media/Script/*`
- `backup/Media/Scriptf/*`
- `backup/Media/SysFont/sysfont.tbl`
- the original `sys_f24.xpr` and `sys_f18.xpr` if you want to rebuild fonts from scratch

## Notes

- No build or writeback step was rerun while assembling this package; it is a curated copy of the active workspace.
- Documentation uses relative paths and placeholders such as `<DDS9_DIR>` and `<XBOX_HDD>`.
- The font inputs `SimSun.ttf`, `NSimSun.ttf`, and `simhei.ttf` are still present because they are part of the current font branch. Check their redistribution status before publishing.

## Are cache files required in the published package

No.

In the current implementation, `script_tools/cache/*.json` is derived from:

- `script_tools/translated/*.json`
- `script_tools/review/*.review.json`

If you do not want to publish large files such as `script_tools/cache/translation_cache.json`, keep `translated` and `review`, then regenerate the cache locally:

```powershell
python script_tools/regenerate_caches.py
```

This performs the current explicit sequence:

1. rebuild the three cache files from `translated`
2. project `review` authority back into:
   - `translation_cache.json`
   - `EVE_cache.json`
   - `RL_cache.json`
