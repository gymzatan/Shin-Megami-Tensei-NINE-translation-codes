# -*- coding: utf-8 -*-
"""
统计所有翻译文件中 english 字段的汉字频率
只统计中文翻译部分，不统计日文原文
"""

import json
import re
from pathlib import Path
from collections import Counter

SCRIPT_DIR = Path(__file__).parent
TRANSLATED_DIR = SCRIPT_DIR / "translated"
TBL_CANDIDATES = [
    SCRIPT_DIR.parent / "font_pipeline" / "final_game_f24_full.tbl",
    SCRIPT_DIR.parent / "font_pipeline" / "final_game_f24.tbl",
    SCRIPT_DIR.parent / "font_pipeline" / "sysfont_cn.tbl",
]


def is_hanzi(ch: str) -> bool:
    """判断是否为CJK汉字（不含假名、标点、拉丁字母、数字）"""
    cp = ord(ch)
    # CJK统一汉字
    if 0x4E00 <= cp <= 0x9FFF:
        return True
    # CJK扩展A
    if 0x3400 <= cp <= 0x4DBF:
        return True
    # CJK兼容汉字
    if 0xF900 <= cp <= 0xFAFF:
        return True
    return False


def extract_english_texts(data, texts: list):
    """从JSON数据中提取所有中文翻译字段"""
    if isinstance(data, dict):
        for key, value in data.items():
            if key in {"english", "script_english", "scriptf_english"} and value and isinstance(value, str):
                texts.append(value)
                continue
            extract_english_texts(value, texts)
    elif isinstance(data, list):
        for item in data:
            extract_english_texts(item, texts)


def resolve_tbl_file() -> Path | None:
    for path in TBL_CANDIDATES:
        if path.exists():
            return path
    return None


def load_tbl_chars(tbl_path: Path) -> set:
    """加载TBL中已有的汉字"""
    chars = set()
    if not tbl_path.exists():
        return chars
    with open(tbl_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if '=' in line:
                ch = line.split('=', 1)[1]
                if len(ch) == 1 and is_hanzi(ch):
                    chars.add(ch)
    return chars


def main():
    # 收集所有中文翻译文本
    all_texts = []
    json_files = sorted(
        jf for jf in TRANSLATED_DIR.glob("*.json")
        if not jf.name.endswith("_report.json")
    )
    print(f"扫描 {len(json_files)} 个翻译文件...")

    for jf in json_files:
        with open(jf, 'r', encoding='utf-8') as f:
            data = json.load(f)
        extract_english_texts(data, all_texts)

    print(f"共 {len(all_texts)} 条翻译文本")

    # 统计汉字频率
    counter = Counter()
    for text in all_texts:
        for ch in text:
            if is_hanzi(ch):
                counter[ch] += 1

    total_hanzi = sum(counter.values())
    unique_hanzi = len(counter)
    print(f"汉字总出现次数: {total_hanzi}")
    print(f"不重复汉字数: {unique_hanzi}")

    # 加载TBL
    tbl_path = resolve_tbl_file()
    tbl_chars = load_tbl_chars(tbl_path) if tbl_path else set()
    if tbl_path:
        print(f"TBL已有汉字数: {len(tbl_chars)} ({tbl_path.name})")
    else:
        print("TBL已有汉字数: 0 (未找到可用 TBL)")

    # 区分TBL中有/无
    in_tbl = {ch: cnt for ch, cnt in counter.items() if ch in tbl_chars}
    not_in_tbl = {ch: cnt for ch, cnt in counter.items() if ch not in tbl_chars}

    print(f"翻译用到的汉字中: TBL已有 {len(in_tbl)}, TBL缺少 {len(not_in_tbl)}")

    # 按频率排序输出
    sorted_all = counter.most_common()

    # 写出完整频率表
    out_path = SCRIPT_DIR / "data" / "hanzi_frequency.txt"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(f"SMT NINE 中文翻译汉字频率统计\n")
        f.write(f"{'='*50}\n")
        f.write(f"翻译文件数: {len(json_files)}\n")
        f.write(f"翻译条目数: {len(all_texts)}\n")
        f.write(f"汉字总出现次数: {total_hanzi}\n")
        f.write(f"不重复汉字数: {unique_hanzi}\n")
        f.write(f"TBL已有汉字: {len(tbl_chars)}\n")
        f.write(f"翻译需要且TBL已有: {len(in_tbl)}\n")
        f.write(f"翻译需要但TBL缺少: {len(not_in_tbl)}\n")
        f.write(f"{'='*50}\n\n")

        # 缺少的汉字（最重要）
        if not_in_tbl:
            f.write(f"【TBL缺少的汉字】共 {len(not_in_tbl)} 个\n")
            f.write(f"{'-'*50}\n")
            f.write(f"{'汉字':>4}  {'频次':>6}  状态\n")
            for ch, cnt in sorted(not_in_tbl.items(), key=lambda x: -x[1]):
                f.write(f"  {ch}    {cnt:>6}  *** 需添加\n")
            f.write(f"\n")

        # 全部汉字频率表
        f.write(f"【全部汉字频率表】共 {unique_hanzi} 个\n")
        f.write(f"{'-'*50}\n")
        f.write(f"{'排名':>4} {'汉字':>4}  {'频次':>6}  {'TBL':>4}\n")
        for rank, (ch, cnt) in enumerate(sorted_all, 1):
            status = "有" if ch in tbl_chars else "缺"
            f.write(f"{rank:>4}   {ch}    {cnt:>6}   {status}\n")

    print(f"\n详细报告已保存: {out_path}")

    # 终端显示前30和缺少的
    print(f"\n--- 频率最高的30个汉字 ---")
    print(f"{'排名':>4} {'字':>2} {'频次':>6} {'TBL':>4}")
    for rank, (ch, cnt) in enumerate(sorted_all[:30], 1):
        status = "Y" if ch in tbl_chars else "N"
        print(f"{rank:>4}  {ch}  {cnt:>6}  {status}")

    if not_in_tbl:
        print(f"\n--- TBL缺少的汉字 (共{len(not_in_tbl)}个) ---")
        for ch, cnt in sorted(not_in_tbl.items(), key=lambda x: -x[1]):
            print(f"  {ch}  频次:{cnt}")


if __name__ == '__main__':
    main()
