# Release Guide

This note is for anyone preparing to publish `smt9eng/` as a source repository or archive.

## Current state

This directory has been reduced to a minimal active-chain source package:

- it keeps the current valid writeback chain
- it keeps `review`, `cache`, and `translated`
- it keeps the current font-build scripts and generated font outputs
- it does not include the original game dump, live runtime trees, DDS9, or ISO outputs

## Required checks before release

### 1. License

The root `LICENSE` file is only a placeholder, not a final open-source license.

Before publishing:

1. choose the real license
2. replace `LICENSE` with the final license text
3. verify that the license matches the exact files you intend to publish

### 2. Font files

This package currently contains:

- `font_pipeline/SimSun.ttf`
- `font_pipeline/NSimSun.ttf`
- `font_pipeline/simhei.ttf`

You need to confirm whether redistribution is allowed.

If redistribution is unclear, the safest choice is:

1. remove these three `.ttf` files from the public package
2. document that users must provide fonts with the same filenames
3. keep the build scripts, but stop bundling the font files directly

### 3. Original game assets

Do not publish:

- `backup/default.xbe`
- `backup/Media/Script/*`
- `backup/Media/Scriptf/*`
- the original `sys_f24.xpr` and `sys_f18.xpr`
- any live runtime tree, DDS9 tree, ISO, or HDD image

### 4. External tools

The package assumes the user will provide:

- Python 3
- `extract-xiso.exe`
- xemu

## Recommended release form

If the goal is to publish source code rather than a full runnable game package, keep:

- `font_pipeline/`
- `script_tools/`
- `README.md`
- `FILE_INDEX.md`
- `THIRD_PARTY_NOTICES.md`
- `deployment_guide.md`
- `script_writeback_pipeline.md`
- `LICENSE`

Then decide separately whether the `.ttf` files should remain.

## Final pre-release check

1. replace the placeholder `LICENSE`
2. review `THIRD_PARTY_NOTICES.md` one more time
3. confirm the package does not contain original game assets or runtime outputs
4. confirm the documentation still matches the actual contents of the directory
