# SMT NINE Deployment Guide

This document describes the current production deployment flow preserved in this package.  
Its goal is to take the source-side assets in `review / cache / translated / XBE / RTS / font_pipeline` and deploy them into:

- the local runtime tree
- the `DDS9` test tree
- the final `ISO`

## Scope

This guide only covers the active chain retained in this package:

- `script_tools/review/`
- `script_tools/cache/`
- `script_tools/translated/`
- `script_tools/sources/`
- `font_pipeline/`

It does not cover legacy scripts, old snapshots, or one-off repair workflows, and it does not permit fallback behavior to hide source problems.

## Prerequisites

Commands below assume you run them from the repository root and that you provide your own original game dump:

```text
.
├── backup/
│   ├── default.xbe
│   └── Media/
│       ├── Script/
│       ├── Scriptf/
│       ├── SysFont/sysfont.tbl
│       └── RTS/Scripts/RTSScript.bin
├── Media/
├── font_pipeline/
└── script_tools/
```

Two external paths are also assumed:

- `DDS9_DIR`
  - your unpacked xemu test directory, for example `...\XEMU\Roms\DDS9`
- `XBOX_HDD`
  - your xemu HDD image, for example `...\xbox_hdd.qcow2`

## Active inputs

- manual script authority: `script_tools/review/*.review.json`
- script authority cache:
  - `script_tools/cache/translation_cache.json`
  - `script_tools/cache/EVE_cache.json`
  - `script_tools/cache/RL_cache.json`
- writer inputs: `script_tools/translated/*.json`
- XBE translation source: `script_tools/sources/xbe_strings.json`
- RTS translation source: `script_tools/sources/rts_messages.json`
- active text table: `font_pipeline/final_game_f24_full.tbl`

If the shared package does not include `script_tools/cache/*.json`, run:

```powershell
python script_tools/regenerate_caches.py
```

## The three TBL roles

| File | Role |
|------|------|
| `backup/Media/SysFont/sysfont.tbl` | original Japanese binary TBL used only for extraction and decoding |
| `font_pipeline/sysfont.tbl` | current runtime binary TBL deployed with the font outputs |
| `font_pipeline/final_game_f24_full.tbl` | text-encoding table used by `write_script_binaries.py` and `apply_xbe.py` |

These three files must not be mixed.

## XBE bytes that matter

| Offset | Purpose |
|--------|---------|
| `0x002AE1` | path-mode flag; live/root builds usually use `0x7A`, ISO packaging usually uses `0x64` |
| `0x102B31` | scene-name layout related |
| `0x140CB2` | font page count |
| `0x1412AE` | extended SJIS upper bound |

`apply_xbe.py` handles the last three automatically.  
`0x2AE1` still has to be set according to the deployment target.

## Standard deployment order

### 1. Build the fonts

```powershell
Set-Location font_pipeline

python -X utf8 ..\script_tools\count_hanzi.py
python -X utf8 ..\script_tools\build_final_hanzi_table.py

python build_smt_nine_f24.py --xpr-in sys_f24.xpr --tbl-in sysfont.tbl `
  --ttf SimSun.ttf --common-chars-file final_game_hanzi.txt `
  --out-xpr sys_f24_final_game.xpr --out-prefix final_game_f24

python build_smt_nine_f18.py --xpr-in sys_f18.xpr --tbl-in sysfont.tbl `
  --mapping-json final_game_f24.json --ttf simhei.ttf `
  --out-xpr sys_f18_final_game.xpr --out-prefix final_game_f18
```

Key outputs:

- `font_pipeline/sys_f24_final_game.xpr`
- `font_pipeline/sys_f18_final_game.xpr`
- `font_pipeline/sysfont.tbl`
- `font_pipeline/final_game_f24_full.tbl`

### 2. Sync `review -> cache`

```powershell
Set-Location script_tools
python sync_review_to_cache.py
```

This projects manually confirmed authority into the three cache files.

### 3. Sync `cache -> translated`

```powershell
Set-Location script_tools
python apply_cache.py
```

This step:

- projects the three cache files into `translated/*.json`
- maintains `speaker_en` / `body_en`
- syncs `part_lines`

### 4. Write script binaries

```powershell
Set-Location script_tools
python write_script_binaries.py --include-rl
```

Output directories:

- `script_tools/output/Script`
- `script_tools/output/Scriptf`

### 5. Write XBE

```powershell
Set-Location script_tools
python apply_xbe.py
```

Input:

- `script_tools/sources/xbe_strings.json`

Output:

- `script_tools/output/default.xbe`

### 6. Write RTS

```powershell
Set-Location script_tools
python apply_rts_scripts.py --deploy-live
```

If the cached RTS copy inside the xemu HDD image must also be refreshed:

```powershell
Set-Location script_tools
python patch_hdd_rts.py output/RTS/Scripts/RTSScript.bin --hdd "<XBOX_HDD>"
```

## Deploy into the local runtime tree

### Fonts

```powershell
Copy-Item font_pipeline\sys_f24_final_game.xpr Media\SysFont\sys_f24.xpr -Force
Copy-Item font_pipeline\sys_f18_final_game.xpr Media\SysFont\sys_f18.xpr -Force
Copy-Item font_pipeline\sysfont.tbl Media\SysFont\sysfont.tbl -Force
```

### Scripts and XBE

```powershell
xcopy script_tools\output\Script Media\Script /E /Y
xcopy script_tools\output\Scriptf Media\Scriptf /E /Y
Copy-Item script_tools\output\default.xbe default.xbe -Force
```

## Sync to DDS9 and rebuild the ISO

```powershell
xcopy Media "$env:DDS9_DIR\Media" /E /Y
Copy-Item script_tools\output\default.xbe "$env:DDS9_DIR\default.xbe" -Force
```

Patch `DDS9/default.xbe` so that `0x2AE1 = 0x64`:

```powershell
$p = Join-Path $env:DDS9_DIR 'default.xbe'
$d = [System.IO.File]::ReadAllBytes($p)
$d[0x2AE1] = 0x64
[System.IO.File]::WriteAllBytes($p, $d)
```

Rebuild:

```powershell
Set-Location (Split-Path $env:DDS9_DIR -Parent)
.\extract-xiso.exe -c (Split-Path $env:DDS9_DIR -Leaf)
```

The output is `DDS9.iso` in the same parent directory.

## Recommended validation

For each deployment, confirm at minimum:

- `script_tools/review/_layout_failures.json` is empty or intentionally understood
- `script_tools/output/Script*` has been regenerated
- `script_tools/output/default.xbe` has been regenerated
- `Media/` and `DDS9/` both contain the current outputs
- the ISO copy of `default.xbe` has `0x2AE1 = 0x64`

If the issue is script-related, accept based on the real binary and real in-game rendering, not the grouped JSON appearance.

## Common mistakes

- deploying `final_game_f24_full.tbl` as if it were the runtime TBL
- extracting with a Chinese/generated TBL instead of `backup/Media/SysFont/sysfont.tbl`
- editing only `translated` or the live binaries without syncing back to `review`
- forgetting to set `0x2AE1 = 0x64` in the ISO copy of the XBE
- rebuilding the ISO without refreshing the HDD RTS cache afterward
