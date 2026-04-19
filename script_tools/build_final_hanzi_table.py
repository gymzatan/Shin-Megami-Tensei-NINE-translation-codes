#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Build the final game hanzi table from the characters actually used by the
current translated text.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
FONT_DIR = SCRIPT_DIR.parent / "font_pipeline"

FREQ_TXT = SCRIPT_DIR / "data" / "hanzi_frequency.txt"

OUT_CSV = FONT_DIR / "final_game_hanzi_table.csv"
OUT_TXT = FONT_DIR / "final_game_hanzi.txt"

FULL_TABLE_HEADER = "【全部汉字频率表】"
FULL_TABLE_ROW_RE = re.compile(r"^\s*(\d+)\s+(\S)\s+(\d+)\s+(有|缺)\s*$")


def read_frequency_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    in_full_table = False

    for line in FREQ_TXT.read_text(encoding="utf-8").splitlines():
        if line.startswith(FULL_TABLE_HEADER):
            in_full_table = True
            continue
        if not in_full_table:
            continue

        match = FULL_TABLE_ROW_RE.match(line)
        if not match:
            continue

        rank, char, frequency, tbl_status = match.groups()
        rows.append(
            {
                "rank": rank,
                "char": char,
                "frequency": frequency,
                "tbl_status": tbl_status,
            }
        )

    if not rows:
        raise ValueError(f"Failed to parse full frequency table from {FREQ_TXT}")

    return rows


def build_rows(
    freq_rows: list[dict[str, str]],
) -> tuple[list[dict[str, str]], list[str]]:
    final_rows: list[dict[str, str]] = []
    final_chars: list[str] = []
    seen_chars: set[str] = set()

    for idx, row in enumerate(freq_rows, start=1):
        char = row["char"]
        if char in seen_chars:
            continue
        seen_chars.add(char)
        final_rows.append(
            {
                "index": str(idx),
                "source": "translated_frequency",
                "gb2312_hex": "",
                "unicode_hex": f"{ord(char):04X}",
                "char": char,
                "frequency": row["frequency"],
                "rank_in_frequency": row["rank"],
                "tbl_status": row["tbl_status"],
            }
        )
        final_chars.append(char)

    return final_rows, final_chars


def write_csv(rows: list[dict[str, str]]) -> None:
    fieldnames = [
        "index",
        "source",
        "gb2312_hex",
        "unicode_hex",
        "char",
        "frequency",
        "rank_in_frequency",
        "tbl_status",
    ]
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_txt(chars: list[str]) -> None:
    OUT_TXT.write_text("".join(chars) + "\n", encoding="utf-8")


def main() -> None:
    freq_rows = read_frequency_rows()
    final_rows, final_chars = build_rows(freq_rows)

    write_csv(final_rows)
    write_txt(final_chars)

    print(f"Chars required by frequency table: {len(freq_rows)}")
    print(f"Final char table size: {len(final_chars)}")
    print(f"Wrote: {OUT_CSV}")
    print(f"Wrote: {OUT_TXT}")


if __name__ == "__main__":
    main()
