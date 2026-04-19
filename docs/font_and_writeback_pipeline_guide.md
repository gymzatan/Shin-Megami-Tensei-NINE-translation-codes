# Font Build and Script Writeback Guide

This document only describes the minimal active chain retained in this package.

If you only remember one sentence, use this one:

**The active font branch is `final_game_f24`, and the active script writer uses `../font_pipeline/final_game_f24_full.tbl`.**

## 1. Separate the file classes first

### 1.1 Binary font resources: `xpr`

The runtime loads glyph texture pages from:

- `../font_pipeline/sys_f24_final_game.xpr`
- `../font_pipeline/sys_f18_final_game.xpr`

These are ultimately deployed to:

- `Media/SysFont/`
- `<DDS9_DIR>/Media/SysFont/`

### 1.2 Binary runtime table: `sysfont.tbl`

Important files:

- `../font_pipeline/sysfont.tbl`
- `../reference/sysfont.tbl`
- `../reference/sysfont_jp.tbl`

These are part of the original/runtime font system. They are not the text tables used by the script writer.

### 1.3 Text tables: `*.tbl`

The writer uses:

- `../font_pipeline/final_game_f24_full.tbl`

Related exports:

- `../font_pipeline/final_game_f24.tbl`
- `../font_pipeline/final_game_f24.json`
- `../font_pipeline/final_game_f24.csv`
- `../font_pipeline/final_game_f24_full.csv`

Relationship:

- `final_game_f24.tbl`
  - mapping of the newly built character set
- `final_game_f24_full.tbl`
  - full exported slot table used by the active writeback chain

## 2. Font-side chain

### 2.1 Count characters used by the current translation set

Scripts:

- `count_hanzi.py`
- `build_final_hanzi_table.py`

Input:

- `script_tools/data/hanzi_frequency.txt`

Outputs:

- `../font_pipeline/final_game_hanzi.txt`
- `../font_pipeline/final_game_hanzi_table.csv`

### 2.2 Expand the base font

Script:

- `../font_pipeline/expand_font.py`

Role:

- expands `sys_f24.xpr`
- expands `sys_f18.xpr`
- expands `sysfont.tbl`

### 2.3 Build the current `f24`

Script:

- `../font_pipeline/build_smt_nine_f24.py`

Inputs:

- `sys_f24.xpr`
- `sysfont.tbl`
- `SimSun.ttf`
- `final_game_hanzi.txt`

Outputs:

- `sys_f24_final_game.xpr`
- `final_game_f24.tbl`
- `final_game_f24.json`
- `final_game_f24.csv`
- `final_game_f24_full.tbl`
- `final_game_f24_full.csv`

### 2.4 Build the current `f18`

Script:

- `../font_pipeline/build_smt_nine_f18.py`

Inputs:

- `sys_f18.xpr`
- `sysfont.tbl`
- `simhei.ttf`
- `final_game_f24.json`

Outputs:

- `sys_f18_final_game.xpr`
- `final_game_f18.json`
- `final_game_f18.csv`

## 3. Script-side chain

### 3.1 Extraction

Main entry:

- `extract_scripts.py`

Role:

- re-extracts scripts from the original `backup/Media/Script*`
- handles the active structured EVE extraction

### 3.2 Review

Final manual authority:

- `script_tools/review/*.review.json`

### 3.3 `review -> cache`

Script:

- `sync_review_to_cache.py`

Outputs:

- `script_tools/cache/translation_cache.json`
- `script_tools/cache/EVE_cache.json`
- `script_tools/cache/RL_cache.json`

Dependency:

- `rebuild_cache_from_extracted.py`

### 3.4 `cache -> translated`

Script:

- `apply_cache.py`

Role:

- pushes the three caches into `script_tools/translated/*.json`
- syncs `speaker_en` and `body_en`
- syncs `part_lines`

### 3.5 Script writer

Main entry:

- `write_script_binaries.py`

Direct dependencies:

- `script_binary_helpers.py`
- `fullwidth_ascii.py`
- `mgp_vm.py`
- `cache_paths.py`
- `eve_storage_layout.py`

Inputs:

- `script_tools/translated/*.json`
- `../font_pipeline/final_game_f24_full.tbl`

Outputs:

- `output/Script`
- `output/Scriptf`

### 3.6 XBE writer

Main entry:

- `apply_xbe.py`

Dependencies:

- `fullwidth_ascii.py`
- `xbe_percent_marks.py`

Inputs:

- `script_tools/sources/xbe_strings.json`
- `../font_pipeline/final_game_f24_full.tbl`

Outputs:

- `output/default.xbe`

### 3.7 RTS

Scripts:

- `extract_rts_scripts.py`
- `apply_rts_scripts.py`
- `patch_hdd_rts.py`

Dependency:

- `rts_scripts_common.py`

## 4. Final deployment order

1. `count_hanzi.py`
2. `build_final_hanzi_table.py`
3. `build_smt_nine_f24.py`
4. `build_smt_nine_f18.py`
5. `sync_review_to_cache.py`
6. `apply_cache.py`
7. `write_script_binaries.py --include-rl`
8. `apply_xbe.py`
9. `apply_rts_scripts.py --deploy-live`
10. deploy the `xpr` outputs, `sysfont.tbl`, script outputs, and XBE output into the local runtime tree
11. sync to `<DDS9_DIR>` and rebuild the ISO
12. when needed, run `patch_hdd_rts.py` to update `<XBOX_HDD>`

## 5. Highest-priority acceptance checks

Do not decide that a script is correct from JSON appearance alone. Prioritize these checks:

- whether `review`, `cache`, and `translated` still match structurally
- whether the writer uses `final_game_f24_full.tbl`
- whether a fresh extraction from the binary still matches the source

