# EVE / MGS / MGP Final Verified Extraction Report

## Purpose

This report preserves the `XBE`-level conclusions that the current script pipeline depends on.

This shareable package does not bundle the original game binaries. What it retains is the verified result of the reverse-engineering work, not the raw evidence files themselves.

## Evidence standard

The original verification work only accepted two kinds of evidence:

- direct disassembly results from `default.xbe`
- direct structural reads from the original `backup/Media/Script/EVE.mgp`

Accordingly, conclusions are split into three classes:

- `verified`: directly proven from `XBE` or the original binary
- `rejected`: contradicted by direct `XBE` evidence
- `inference`: consistent with runtime behavior, but not yet directly proven as a specific visible text buffer

## Conclusions that the current pipeline may rely on

- The top-level `EVE.mgp` container is not "`7E 00` + dword table". Its layout is:

```text
u16 version
u16 scene_count
u32 scene_offsets[scene_count]
```

- The nested scene block, not the top-level file header, is what starts with `7E 00`.
- The scene wrapper does not contain five meaningful section dwords. It contains four:
  - `d0 = code_end = meta_start`
  - `d1 = local_text table start`
  - `d2 = child-scene name table start`
  - `d3 = target-label-name table start`
- The runtime entry point is not fixed at `0x16`; the loader uses the first label target.
- `0x01` is explicit top text for the main dialogue slot, `0x02` is the body text for that slot, and `0x03` clears the slot and ends the current pass.
- `0x54/0x55` and `0x71/0x72` are separate body-text channels. `0x55` and `0x72` do not carry speaker text.
- `0x20..0x25` belong to a separate overlay / prompt family and are not part of the main dialogue slot.
- `0x04` is not a literal page-break token. It is a timed stop opcode with a `float32` parameter, and it observes the previously executed opcode.
- `FFxx` sequences are in-text placeholders expanded by the string decoder. They are not VM opcodes.
- `0x07/0x08/0x09/0x42..0x48/0x59/0x5A/0x5B/0x61/0x62/0x67/0x68/0x6A/0x6B` are fixed-size numeric packets, not text.

## Explicitly rejected legacy claims

- "The top-level `MGP` format is `7E 00` followed by a dword table"
- "The scene wrapper is `7E 00 + 5 meaningful dwords`"
- "The runtime entry point is always `0x16`"
- "`0x04` is only a page break / flush opcode"
- "`0x04` looks at the next opcode"
- "`0x05` has already been directly proven to write visible speaker text"

These claims must not be used as implementation rules.

## What still remains inference only

- In scenes that do not emit `0x01`, the visible top speaker text may still be related to profile / controller state published by `0x05`.

This may be useful as a runtime explanation, but it is not strong enough to become an extraction or writeback rule.

## How these conclusions map to this package

The files in this package that directly depend on these conclusions are:

- `extract_scripts.py`
- `mgp_vm.py`
- `write_script_binaries.py`
- `apply_xbe.py`
- [EVE_MGS_MGP_text_extraction_manual.md](./EVE_MGS_MGP_text_extraction_manual.md)

Within this package:

- `script_tools/review/*.review.json` and `script_tools/translated/*.json` contain script translations only
- `script_tools/sources/xbe_strings.json` is the dedicated `XBE` translation source
- `script_tools/sources/rts_messages.json` is the dedicated `RTS` translation source

That separation is intentional. Script, `XBE`, and `RTS` data are no longer mixed together.

## Scope of this report

This report applies to:

- the `EVE.mgp` container structure
- the scene wrapper
- the VM control flow
- text-family classification
- page / wait / window-switch behavior
- `FFxx` placeholder decoding

It should not be overextended to:

- every outer-container variant used by every `MGS` file
- final end-user naming of every renderer or UI vtable slot
- any handcrafted rule without direct `XBE` evidence

## How to use this report

When maintaining the `EVE / MGS / MGP` extraction and writeback pipeline:

1. Treat the `XBE` conclusions in this report as the ground truth.
2. Use [EVE_MGS_MGP_text_extraction_manual.md](./EVE_MGS_MGP_text_extraction_manual.md) for the package-local implementation mapping.
3. Do not add behavior that is not backed by `XBE` evidence.

That is the only reason this report is retained in the package.
