"""
Append new characters to existing f24 and f18 font XPR files.
Does NOT re-sort or re-build the entire font - only adds glyphs at new code positions.

Usage:
  python _append_chars_to_font.py

Reads the current sysfont.tbl (binary) to find slot indices for new codes,
renders glyphs using SimSun/SimHei, and patches them into the existing XPR files.
"""
import sys, os, json, struct
import numpy as np
from pathlib import Path
from PIL import ImageFont

# Import rendering functions from existing build script
sys.path.insert(0, str(Path(__file__).parent))
from build_smt_nine_f24 import (
    read_sysfont_tbl_f24, read_xpr_f24, render_char_masks,
    encode_cell_to_bc1_blocks, rgb888_to_565
)

# New characters to add: (SJIS code hex, character)
NEW_CHARS = [
    (0xF247, '㹢'),
    (0xF248, '㺢'),
    (0xF249, '崎'),
    (0xF24A, '狓'),
    (0xF24B, '胫'),
    (0xF24C, '苜'),
    (0xF24D, '蓿'),
    (0xF24E, '觐'),
    (0xF24F, '躬'),
    (0xF250, '鞠'),
]

def patch_f24():
    """Add new char glyphs to f24 XPR"""
    tbl_path = Path('sysfont.tbl')
    xpr_in = Path('sys_f24_final_game.xpr')
    xpr_out = xpr_in  # overwrite in place
    ttf_path = Path('SimSun.ttf')

    print(f"=== Patching f24 XPR ===")

    # Read TBL to get code→slot mapping
    f24 = read_sysfont_tbl_f24(tbl_path)
    codes = f24.codes  # list of SJIS codes, index = slot index

    # Build code→slot_index map
    code_to_slot = {}
    for idx, cp in enumerate(codes):
        code_to_slot[cp] = idx

    # Check if new codes exist in TBL
    # They might not be in the binary TBL yet - we need to add them
    # First, check current TBL size
    print(f"  TBL codes: {len(codes)}")
    print(f"  Max code in TBL: {max(codes):04X}")

    # If new codes aren't in binary TBL, we need to extend it
    missing_codes = [cp for cp, ch in NEW_CHARS if cp not in code_to_slot]
    if missing_codes:
        print(f"  New codes not in binary TBL: {[f'{c:04X}' for c in missing_codes]}")
        print(f"  Need to extend binary TBL first!")
        # Extend the binary TBL
        extend_binary_tbl(tbl_path, missing_codes)
        # Re-read
        f24 = read_sysfont_tbl_f24(tbl_path)
        codes = f24.codes
        code_to_slot = {cp: idx for idx, cp in enumerate(codes)}

    # Read XPR
    xpr = read_xpr_f24(xpr_in)

    # Check if we need more pages
    max_slot = max(code_to_slot[cp] for cp, ch in NEW_CHARS)
    needed_page = max_slot // (21*21)
    if needed_page >= len(xpr.pages):
        print(f"  Need page {needed_page} but XPR only has {len(xpr.pages)} pages")
        print(f"  ERROR: Cannot extend XPR pages automatically. Need to rebuild with more pages.")
        return False

    # Setup font
    cell_px = 24
    oversample = 4
    canvas = cell_px * oversample
    font_size = int(canvas * 0.92)
    font = ImageFont.truetype(str(ttf_path.resolve()), size=font_size)

    fill565 = rgb888_to_565(255, 255, 255)
    outline565 = rgb888_to_565(0, 0, 0)

    # Render and write each new char
    for cp, ch in NEW_CHARS:
        slot_index = code_to_slot[cp]
        page = slot_index // (21*21)
        local = slot_index % (21*21)
        row = local // 21
        col = local % 21

        fill, edge, outline = render_char_masks(
            ch, font, oversample=oversample, cell_px=cell_px,
            fill_threshold=100, edge_threshold=60, y_shift=0,
        )

        cell_cls = np.zeros((24,24), dtype=np.uint8)
        cell_cls[fill] = 1
        cell_cls[edge] = 3
        cell_cls[outline] = 2

        blocks = encode_cell_to_bc1_blocks(cell_cls, fill565=fill565, outline565=outline565)

        block_x = col * 6
        block_y = row * 6
        page_data = xpr.pages[page]

        for by in range(6):
            for bx in range(6):
                bi = (block_y + by) * 128 + (block_x + bx)
                off = bi * 8
                page_data[off:off+8] = blocks[by*6 + bx]

        print(f"  {cp:04X}={ch}: page={page} row={row} col={col} slot={slot_index}")

    # Save XPR
    save_xpr_f24(xpr, str(xpr_out))
    print(f"  Saved {xpr_out}")
    return True


def extend_binary_tbl(tbl_path, new_codes):
    """Append new code entries to binary sysfont.tbl"""
    data = bytearray(open(tbl_path, 'rb').read())

    # Binary TBL format:
    # Header: 2 bytes (entry count LE uint16) + 2 bytes padding
    # Then: array of uint16 LE SJIS codes
    entry_count = struct.unpack_from('<H', data, 0)[0]
    print(f"  Binary TBL: {entry_count} entries, extending by {len(new_codes)}")

    # Append new codes
    for cp in sorted(new_codes):
        data += struct.pack('<H', cp)

    # Update entry count
    new_count = entry_count + len(new_codes)
    struct.pack_into('<H', data, 0, new_count)

    # Save
    open(tbl_path, 'wb').write(data)
    print(f"  Updated binary TBL: {new_count} entries")


def save_xpr_f24(xpr, path):
    """Save XPR file (reconstruct from pages)"""
    # XPR format: header + page data
    # The header size and structure depend on the original file
    # We just overwrite the page data portions
    with open(path, 'rb') as f:
        original = bytearray(f.read())

    # Each page is 128*128*8 = 131072 bytes of BC1 data
    # Pages start after header
    # Find page offsets from the XPR header
    page_size = 128 * 128 * 8  # BC1: 128x128 blocks, 8 bytes each

    # The XPR header contains texture descriptors
    # For simplicity, compute from known structure:
    # Header is at start, followed by page data
    header_size = len(original) - len(xpr.pages) * page_size

    for i, page_data in enumerate(xpr.pages):
        offset = header_size + i * page_size
        original[offset:offset+page_size] = page_data

    with open(path, 'wb') as f:
        f.write(original)


def patch_f18():
    """Add new char glyphs to f18 XPR using same code positions"""
    print(f"\n=== Patching f18 XPR ===")
    # f18 uses the same code mapping but with SimHei at 18x18
    # The f18 build script uses --mapping-json to share code positions with f24
    # We need to update final_game_f24.json first, then patch f18

    # Update mapping JSON
    mapping_path = Path('final_game_f24.json')
    with open(mapping_path, 'r', encoding='utf-8') as f:
        mapping = json.load(f)

    for cp, ch in NEW_CHARS:
        mapping[ch] = f"{cp:04X}"

    with open(mapping_path, 'w', encoding='utf-8') as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)
    print(f"  Updated {mapping_path}: added {len(NEW_CHARS)} entries")

    # For f18, we need similar patching but with 18x18 cells and SimHei
    # The f18 XPR has 28x28 cells per page (different from f24's 21x21)
    # This is more complex - let's use the f18 build script's logic
    print(f"  f18 patch requires running build_smt_nine_f18.py with --mapping-json")
    print(f"  But that would re-render ALL chars. Need incremental approach.")
    print(f"  For now, f18 can be rebuilt since it uses mapping-json (no re-sort issue)")


if __name__ == '__main__':
    ok = patch_f24()
    if ok:
        patch_f18()
        print("\nDone! Remember to also update:")
        print("  1. Copy sys_f24_final_game.xpr -> Media/SysFont/sys_f24.xpr")
        print("  2. Copy sysfont.tbl -> Media/SysFont/sysfont.tbl")
        print("  3. Rebuild f18 if needed")
