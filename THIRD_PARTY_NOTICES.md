# Third-Party Notices

This package keeps the current reproducible main chain, which means a small number of third-party input assets are still present. Review their redistribution status before publishing.

## 1. Font files

The package currently includes:

- `SMTNINE_f24_clean_script/SimSun.ttf`
- `SMTNINE_f24_clean_script/NSimSun.ttf`
- `SMTNINE_f24_clean_script/simhei.ttf`

Their role in the current workflow:

- `SimSun.ttf`
  - current input font for `build_smt_nine_f24.py`
- `simhei.ttf`
  - current input font for `build_smt_nine_f18.py`
- `NSimSun.ttf`
  - retained as an alternate font input

Notes:

- these fonts are commonly distributed with operating systems, but that does not automatically grant redistribution rights
- this package does not bundle separate license files for these fonts
- if you plan to publish the repository or provide a public archive, verify their redistribution terms yourself first

If you do not want to ship the fonts directly, the usual options are:

1. remove the three `.ttf` files and document that users must supply fonts with the same filenames
2. replace them with fonts you are allowed to redistribute and update the generated font outputs and documentation accordingly

## 2. External tools

This package does not include the following tools, but release notes should usually mention them:

- Python 3
- `extract-xiso.exe`
- xemu

They are not part of this package and must be provided by the user.

## 3. Original game assets

This package does not include original game files. Actual extraction, writeback, and deployment still require the user to supply:

- `backup/default.xbe`
- `backup/Media/Script/*`
- `backup/Media/Scriptf/*`
- `backup/Media/SysFont/sysfont.tbl`
- the original `sys_f24.xpr` and `sys_f18.xpr`

Do not redistribute these original assets with the source package unless you are certain you have the right to do so.

## 4. Practical recommendation

If the goal is to publish source code instead of a complete runnable package, the safest approach is usually:

1. keep the scripts, review files, caches, `translated_v2`, mapping tables, and documentation
2. decide whether to remove `SimSun.ttf`, `NSimSun.ttf`, and `simhei.ttf`
3. require users to provide their own original game dump and external tools
