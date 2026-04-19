# SMT NINE English Package File Index

This index only describes the files retained in `smt9eng/`.

## Root Directory

| File/Directory | Purpose |
|------|---------|
| `LICENSE` | Placeholder license file to be replaced before publication |
| `README.md` | Package overview |
| `docs/` | Root-level documentation set |
| `reference/` | Name lists and retained font/table reference files |
| `font_pipeline/` | Current font build pipeline |
| `script_tools/` | Current extraction, sync, and writeback pipeline |

## `docs/`

| File | Purpose |
|------|---------|
| `RELEASE_GUIDE.md` | Release checklist and publishing notes |
| `FILE_INDEX.md` | This file index |
| `THIRD_PARTY_NOTICES.md` | Redistribution notes for third-party assets |
| `deployment_guide.md` | Deployment steps from source files to live / DDS9 / ISO |
| `script_writeback_pipeline.md` | Main `review -> cache -> translated -> writer` pipeline summary |
| `font_and_writeback_pipeline_guide.md` | Combined font/build/writeback workflow note |
| `EVE_XBE_final_verified_report.md` | Verified `XBE` conclusions used by the `EVE / MGS / MGP` extraction pipeline |
| `EVE_MGS_MGP_text_extraction_manual.md` | Package-local `EVE / MGS / MGP` extraction and writeback manual |

## `reference/`

| File | Purpose |
|------|---------|
| `SMT_NINE_demon_names.md` | Demon-name reference used by the font build |
| `SMT_NINE_skill_names.md` | Skill-name reference used by the font build |
| `sysfont.tbl` | Retained runtime binary font table reference |
| `sysfont_jp.tbl` | Retained original Japanese binary font table reference |
| `sysfont_f18_map.csv` | Small-font mapping reference |
| `sysfont_f24_map.csv` | Large-font mapping reference |

## `font_pipeline/`

| File | Purpose |
|------|---------|
| `_append_chars_to_font.py` | Helper for appending characters to the end of the font set |
| `expand_font.py` | Expands base font pages and `sysfont.tbl` |
| `build_smt_nine_f24.py` | Builds the current `f24` runtime font |
| `build_smt_nine_f18.py` | Builds the current `f18` runtime font |
| `final_game_hanzi.txt` | Current character set consumed by the font build |
| `final_game_hanzi_table.csv` | Current character statistics output |
| `final_game_f24.tbl` | New-character mapping table for `f24` |
| `final_game_f24.csv` | CSV export of `final_game_f24.tbl` |
| `final_game_f24.json` | JSON export of `f24` mappings, also used by the `f18` build |
| `final_game_f24_full.tbl` | Full runtime text table used by the active writeback chain |
| `final_game_f24_full.csv` | CSV export of `final_game_f24_full.tbl` |
| `final_game_f18.csv` | CSV export of `f18` mappings |
| `final_game_f18.json` | JSON export of `f18` mappings |
| `sys_f24_final_game.xpr` | Current `f24` runtime font output |
| `sys_f18_final_game.xpr` | Current `f18` runtime font output |
| `sysfont.tbl` | Current runtime binary font table |
| `sysfont_cn.tbl` | Retained Chinese font-table reference artifact |
| `sysfont_jp.tbl` | Retained Japanese font-table reference artifact |
| `sysfont_orig_jp.tbl` | Retained original Japanese font-table reference artifact |
| `SimSun.ttf` | Current `f24` build font input |
| `NSimSun.ttf` | Alternate font input kept with the package |
| `simhei.ttf` | Current `f18` build font input |

## `script_tools/` Top Level

| File | Purpose |
|------|---------|
| `extract_scripts.py` | Main extractor, including the active EVE structural extractor |
| `sync_review_to_cache.py` | Projects `review` authorities into the three cache files |
| `apply_cache.py` | Pushes the three caches back into `translated` |
| `write_script_binaries.py` | Current production script writer |
| `regenerate_caches.py` | Rebuilds the three cache files from `translated + review` |
| `script_binary_helpers.py` | Helper module used by the script writer for legacy MGS parsing and exact slot handling |
| `apply_xbe.py` | XBE writer |
| `extract_rts_scripts.py` | RTS extractor |
| `apply_rts_scripts.py` | RTS writer |
| `patch_hdd_rts.py` | Updates cached RTS data inside the xemu HDD image |
| `translate_context.py` | Initial MT / helper entry point, not part of the normal incremental writeback chain |
| `count_hanzi.py` | Counts characters currently used by the translation set |
| `build_final_hanzi_table.py` | Builds the character set consumed by the font build |
| `cache_paths.py` | Cache loading helper module |
| `eve_storage_layout.py` | EVE storage-layout helper module |
| `fullwidth_ascii.py` | Full-width / half-width visible-character helper module |
| `mgp_vm.py` | `MGP` VM layout helper module |
| `rebuild_cache_from_extracted.py` | Indexing helper used by `review -> cache` sync |
| `rts_scripts_common.py` | Shared RTS extraction/writeback module |
| `xbe_percent_marks.py` | XBE `%` handling helper module |

## `script_tools/cache/`

This directory may be empty in the published package.

When needed, regenerate these outputs with `regenerate_caches.py`:

- `translation_cache.json`
- `EVE_cache.json`
- `RL_cache.json`

## `script_tools/data/`

| File | Purpose |
|------|---------|
| `hanzi_frequency.txt` | Character-frequency input used by the font branch |

## `script_tools/sources/`

| File | Purpose |
|------|---------|
| `xbe_strings.json` | Active XBE translation source, now using blank `english` fields |
| `rts_messages.json` | Active RTS translation source, now using blank `english` fields |

## `script_tools/review/`

These files are the manual source of truth.

```text
_layout_failures.json
aku_00.mgs.review.json
aku_01.mgs.review.json
aku_02.mgs.review.json
aku_03.mgs.review.json
aku_04.mgs.review.json
aku_05.mgs.review.json
aku_06.mgs.review.json
aku_07.mgs.review.json
aku_08.mgs.review.json
aku_09.mgs.review.json
aku_10.mgs.review.json
aku_11.mgs.review.json
aku_12.mgs.review.json
aku_13.mgs.review.json
aku_14.mgs.review.json
aku_15.mgs.review.json
aku_teki.mgs.review.json
aku_yuko.mgs.review.json
EVE.mgp.review.json
MAK.mgp.review.json
MGA.mgp.review.json
MHA.mgp.review.json
MIK.mgp.review.json
MIKRE.mgp.review.json
MKJ.mgp.review.json
MMA.mgp.review.json
MRP.mgp.review.json
MSB.mgp.review.json
MSJ.mgp.review.json
MSN.mgp.review.json
MUE.mgp.review.json
MWM.mgp.review.json
ride_off.mgs.review.json
ride_on.mgs.review.json
RL.mgp.review.json
```

## `script_tools/translated/`

These files are the direct inputs consumed by the active script writer.

```text
aku_00.mgs.json
aku_01.mgs.json
aku_02.mgs.json
aku_03.mgs.json
aku_04.mgs.json
aku_05.mgs.json
aku_06.mgs.json
aku_07.mgs.json
aku_08.mgs.json
aku_09.mgs.json
aku_10.mgs.json
aku_11.mgs.json
aku_12.mgs.json
aku_13.mgs.json
aku_14.mgs.json
aku_15.mgs.json
aku_teki.mgs.json
aku_yuko.mgs.json
EVE.mgp.json
MAK.mgp.json
MGA.mgp.json
MGARE.mgp.json
MHA.mgp.json
MIK.mgp.json
MIKRE.mgp.json
MKJ.mgp.json
MKJRE.mgp.json
MMA.mgp.json
MMARE.mgp.json
MRP.mgp.json
MRPRE.mgp.json
MSB.mgp.json
MSBRE.mgp.json
MSJ.mgp.json
MSN.mgp.json
MTK.mgp.json
MUE.mgp.json
MUERE.mgp.json
MWM.mgp.json
ride_exit.mgs.json
ride_off.mgs.json
ride_on.mgs.json
RL.mgp.json
```
