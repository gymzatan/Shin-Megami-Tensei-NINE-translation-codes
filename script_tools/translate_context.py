# -*- coding: utf-8 -*-
"""
SMT NINE 逐条上下文翻译工具

每个条目单独调用 API，附带前后各5条上下文。
读取 extracted/（合并格式），保存为分类 dict（供 write_script_binaries.py 使用）。

用法:
  python translate_context.py              # 增量翻译（只翻译未翻译条目）
  python translate_context.py --force      # 强制重译所有条目
  python translate_context.py --file X.json  # 只翻译指定文件
"""

import subprocess
import json
import re
import sys
import io
import time
import argparse
from pathlib import Path
from typing import List, Dict, Optional, Tuple

if __name__ == '__main__':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# ─── 配置 ────────────────────────────────────────────

SCRIPT_DIR = Path(__file__).parent
EXTRACTED_DIR = SCRIPT_DIR / "extracted"
TRANSLATED_DIR = SCRIPT_DIR / "translated"
WORK_DIR = SCRIPT_DIR / "work"

TRANSLATED_DIR.mkdir(parents=True, exist_ok=True)
WORK_DIR.mkdir(parents=True, exist_ok=True)

# 翻译参数
CONTEXT_ENTRIES = 5      # 前后各几条上下文
MAX_RETRIES = 3          # 翻译失败重试次数
SAVE_EVERY_N_CALLS = 20  # 每 N 次 API 调用保存一次
RATE_LIMIT_DELAY = 0.5   # API 调用间隔（秒）


# ─── Gemini 调用 ────────────────────────────────────

class QuotaExhaustedError(Exception):
    """Gemini API 配额耗尽"""
    def __init__(self, msg, wait_secs=None):
        super().__init__(msg)
        self.wait_secs = wait_secs


def _parse_quota_wait(stderr: str) -> Optional[float]:
    """从 stderr 中解析配额等待时间（秒），支持复合格式如 '1h 45m 30s'"""
    import re as _re
    # 先找到 "reset after ..." 附近的时间片段，避免误匹配其他内容
    m = _re.search(r'reset after\s+([\dhmsh\s.]+)', stderr, _re.IGNORECASE)
    if m:
        time_str = m.group(1)
        parts = _re.findall(r'(\d+\.?\d*)\s*([smh])', time_str)
        if parts:
            total = 0.0
            for val_str, unit in parts:
                val = float(val_str)
                if unit == 'h':
                    total += val * 3600
                elif unit == 'm':
                    total += val * 60
                else:
                    total += val
            return total
        # 纯数字无单位（假设秒）
        m2 = _re.match(r'(\d+\.?\d*)', time_str)
        if m2:
            return float(m2.group(1))
    return None


QUOTA_RETRY_THRESHOLD = 60  # 有明确等待时间且≤此值（秒）时自动重试
QUOTA_MAX_RETRIES = 3       # 配额限速最多重试次数
RATE_LIMIT_BACKOFF = 30     # 429无明确等待时间时的默认退避秒数


def call_gemini(prompt: str, timeout: int = 180) -> Optional[str]:
    """调用 Gemini CLI，短暂限速自动等待重试，长时间配额耗尽抛出 QuotaExhaustedError"""
    temp_file = WORK_DIR / f"temp_prompt_{time.time()}.txt"
    prompt_clean = prompt.replace('\x00', '').replace('\r', '')

    try:
        with open(temp_file, 'w', encoding='utf-8') as f:
            f.write(prompt_clean)

        cmd = (f'[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; '
               f'$p = Get-Content -Raw -Encoding UTF8 "{temp_file}"; '
               f'gemini --model gemini-3-flash-preview $p')

        for quota_attempt in range(QUOTA_MAX_RETRIES + 1):
            result = subprocess.run(
                ["powershell", "-Command", cmd],
                capture_output=True, text=True,
                encoding='utf-8', timeout=timeout, errors='replace'
            )

            stderr = result.stderr
            # 检测配额/限速错误（含429临时限速）
            is_quota_error = 'QuotaError' in stderr or 'exhausted' in stderr
            is_429 = '429' in stderr or 'Too Many Requests' in stderr or 'RESOURCE_EXHAUSTED' in stderr
            if is_quota_error or is_429:
                wait_secs = _parse_quota_wait(stderr)

                if wait_secs is not None and wait_secs <= QUOTA_RETRY_THRESHOLD and quota_attempt < QUOTA_MAX_RETRIES:
                    # 有明确等待时间且较短 → 等待后重试
                    wait_actual = max(wait_secs, 5)
                    print(f"\n    [限速] 等待 {wait_actual:.0f}s 后重试 ({quota_attempt+1}/{QUOTA_MAX_RETRIES})...", end="", flush=True)
                    time.sleep(wait_actual)
                    continue
                elif wait_secs is None and quota_attempt < QUOTA_MAX_RETRIES:
                    # 无明确等待时间（临时429）→ 短暂退避后重试
                    print(f"\n    [429] 临时限速，等待 {RATE_LIMIT_BACKOFF}s 后重试 ({quota_attempt+1}/{QUOTA_MAX_RETRIES})...", end="", flush=True)
                    time.sleep(RATE_LIMIT_BACKOFF)
                    continue

                # 有明确长等待时间 或 重试次数用尽 → 抛出异常
                wait_info = f"{wait_secs:.0f}s" if wait_secs is not None else "未知"
                stderr_short = stderr.strip().replace('\n', ' ')[:200]
                print(f"\n    [!] 配额耗尽，恢复时间: {wait_info}")
                print(f"    [!] 原始错误: {stderr_short}")
                raise QuotaExhaustedError(f"配额耗尽，恢复时间: {wait_info}", wait_secs=wait_secs)

            # 成功：解析输出
            output = result.stdout.strip()
            lines = output.split('\n')
            clean = [l for l in lines
                     if 'Loaded cached credentials' not in l
                     and '--prompt (-p) flag' not in l]
            return '\n'.join(clean).strip()

        # 不应到达这里，但以防万一
        raise QuotaExhaustedError("配额限速重试次数用尽")

    except QuotaExhaustedError:
        raise  # 向上传播，不吞掉
    except subprocess.TimeoutExpired:
        return None
    except Exception as e:
        print(f"    [错误: {e}]")
        return None
    finally:
        try:
            temp_file.unlink()
        except:
            pass


# ─── Prompt 构建 ────────────────────────────────────

GLOSSARY = """\
人名固定翻译（必须严格遵守）：
- スミレ→菫（女主角）
- バラキ→原木（男主角的朋友）
- ミランダ→米兰达（男主角路线的女性同伴）
- ムビオラ→穆比欧拉（女主角路线的男性同伴）
- エミ→艾米（主角的妹妹）
- ナイトウ→内藤
- スティーブン→史蒂芬（博士）
- フェリス→菲莉丝
- ツヅミ→鼓
- シキ→式
- アンコ→安可（恶魔小孩名字）
- チコ→琪可（恶魔小孩名字，与アンコ是一对）
- 案内係→接待员
- 支部の男→支部男

术语固定翻译：
- 悪魔→恶魔
- 仲魔→仲魔
- マッカ→魔货
- マグネタイト→MAG（不要翻译成磁铁矿、磁力矿、磁晶、磁界石、磁力等）
- 磁界→磁界
- 召喚→召唤
- ナビ→导航（导航伙伴，不是仲魔）
- コンピュータ→电脑
- デビルバスター→恶魔克星
- イデアスペース→理念空间
- リストラ→利斯特拉（小恶魔把"裁员"误认为怪兽的名字，音译。リスとトラ的拆解翻为「利斯(松鼠)和特拉(老虎)」）
- 少年チンプ→少年Chimp（杂志名，恶搞少年Jump）

特殊符号说明（极其重要！）：
- 原文中的特殊符号（⊇ ⊃ ⊆ ∪ ∮ ∟ ⊿ 等）是游戏控制码/特殊字形，必须逐字原样保留
- 绝对不能把一个符号替换成另一个（例如不能把 ⊃ 写成 ⊇，它们是不同符号）
- <FF><07> 等尖括号控制码是运行时变量，必须原样保留
- 翻译时只翻译日文/中文文字部分，所有符号保持与原文完全一致"""


def build_single_prompt(text: str,
                        ctx_before: List[Tuple[str, Optional[str]]],
                        ctx_after: List[str]) -> str:
    """构建单条翻译 prompt

    Args:
        text: 待翻译的日文文本（可能含 \\n 表示多行）
        ctx_before: 上文条目列表，每项 (日文, 中文或None)
        ctx_after: 下文条目列表，每项为日文文本
    """
    lines_list = text.split('\n')
    n_lines = len(lines_list)

    parts = [
        "请将以下日文游戏台词翻译成简体中文。这是《真女神转生NINE》。\n",
        GLOSSARY, "\n",
        "翻译要求：",
        "1. 保持角色的语域（register）：古风角色用文言/半文言中文（如 ござらぬ→岂非/不曾、ワラワ→妾身、ぞえ→矣/呀、おる→在此），现代角色用自然口语",
        "2. 语调保留（重要！）：日文角色的发音特征必须用中文音译保留，不可抹平！",
        "   - 走音/口齿不清：うぉれ(俺)→呜我、うぉまえ(お前)→呜你、すぉれ→嗖那、なずぇ→为嘛、どぅぉ→咋",
        "   - 拖音：ぁぁ/ァァ/ぅぅ→用重复字表现，如 だぁぁ→啊啊、るるるぅ→了了了",
        "   - 口癖/语尾词：原样用中文拟声词保留，如 ホ～→ho～、くぁ→呱",
        "   - 外来语走音：はぁとうぉぉみんぐ(heart warming)→嗨特呜噢明古（走音音译，不意译）",
        "   - 注意区分语法助词和拟声：かえ（＝かい，古风疑问助词）→不音译，翻成疑问句。もー/もう（够了/真是/都）→不是拟声词，翻成'真是/不/可'等副词",
        "   - 绝对禁止罗马字！不得在中文译文中出现日语罗马字（如yo,ne,wa,de,na,ee,no,ka,sa,da,kedo,desho等）。语气助词必须翻成中文：よ→呀/哟、ね→呢/呐、わ→哇/呀、の→的/呢、か→吗、さ→啦、ぞ→哦、ぜ→啊、だ→呀、な→呀/呐",
        "   - 关键原则：角色说话含糊就翻得含糊，角色拖音就翻出拖音，不要'修正'成流利中文",
        "3. 标点规则：日文台词故意不加句号，中文保留这种节奏",
        "   - 不加句号！原文没有句号，译文也不加句号",
        "   - 连续多行构成一句话时：中间行有自然停顿→加逗号，紧密相连→不加标点",
        "   - 问号（？）：原文有？或疑问语气（か、の、だろう、かい、かな等疑问助词）→加？",
        "   - 感叹号（！）：原文有！或强烈语气（ぞ、ぜ、よ+命令形等）→加！",
        "   - 虚词结尾（的/在/了/把/被/将/对/向/从/给）→绝对不加逗号",
        "4. 多行是同一个文本框，必须作为一个整体理解再翻译。一个句子跨两行时（如'せいかいしたキミには\\nあげるよ'='给答对的你奖品'），不要每行各翻一遍导致意思重复",
        "5. 如果原文某行只有标点符号或特殊符号，原样保留该行",
        "6. 只输出译文，不要加任何解释",
    ]

    # 上文参考
    if ctx_before:
        parts.append("\n【上文参考（不翻译）】")
        for jp, en in ctx_before:
            if en:
                parts.append(f"{jp} → {en}")
            else:
                parts.append(jp)

    # 待翻译
    if n_lines == 1:
        parts.append(f"\n【待翻译（1行）】")
        parts.append(text.strip())
    else:
        parts.append(f"\n【待翻译（{n_lines}行）】")
        for i, line in enumerate(lines_list):
            parts.append(f"[{i+1}] {line.strip() or '　'}")

    # 下文参考
    if ctx_after:
        parts.append("\n【下文参考（不翻译）】")
        for jp in ctx_after:
            parts.append(jp)

    # 输出指令
    if n_lines == 1:
        parts.append(f"\n只输出1行译文：")
    else:
        parts.append(f"\n输出{n_lines}行译文，每行[N]开头：")

    return '\n'.join(parts)


def parse_single_result(result: str, n_lines: int) -> Optional[str]:
    """解析单条翻译结果

    Args:
        result: Gemini 返回的原始文本
        n_lines: 期望的行数

    Returns:
        翻译后的文本（多行用 \\n 连接），或 None
    """
    if not result:
        return None

    raw_lines = result.strip().split('\n')

    # 过滤掉空行和元信息
    valid_lines = []
    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith('【') and stripped.endswith('】'):
            continue
        if stripped == '---':
            continue
        # 跳过明显的元信息
        if stripped.startswith('翻译') or stripped.startswith('译文') or stripped.startswith('中文'):
            continue
        valid_lines.append(stripped)

    if not valid_lines:
        return None

    if n_lines == 1:
        # 单行：取第一个有效行，去掉可能的 [1] 前缀
        line = valid_lines[0]
        m = re.match(r'^\[1\]\s*(.+)$', line)
        if m:
            return m.group(1).strip()
        return line.strip()

    # 多行：尝试按 [N] 标记提取
    translations = [None] * n_lines

    for line in valid_lines:
        m = re.match(r'^\[(\d+)\]\s*(.*)$', line)
        if m:
            idx = int(m.group(1)) - 1
            text = m.group(2).strip()
            if 0 <= idx < n_lines and text:
                translations[idx] = text

    matched = sum(1 for t in translations if t is not None)

    # 如果标记匹配不足，按顺序回退
    if matched < n_lines * 0.5:
        # 去掉所有标记前缀，按顺序分配
        clean_lines = []
        for line in valid_lines:
            m = re.match(r'^\[?\d+[\].\)、]\s*(.+)$', line)
            if m:
                clean_lines.append(m.group(1).strip())
            else:
                clean_lines.append(line)

        for i in range(min(n_lines, len(clean_lines))):
            translations[i] = clean_lines[i]

    # 如果仍有缺失，返回 None
    if any(t is None for t in translations):
        # 尝试补足：用空字符串填充
        for i in range(n_lines):
            if translations[i] is None:
                translations[i] = ''

    return '\n'.join(translations)


def translate_single_entry(text: str,
                           ctx_before: List[Tuple[str, Optional[str]]],
                           ctx_after: List[str]) -> Optional[str]:
    """翻译单条条目

    Args:
        text: 待翻译日文
        ctx_before: 上文 (日文, 中文|None) 列表
        ctx_after: 下文日文列表

    Returns:
        中文翻译或 None
    """
    n_lines = len(text.split('\n'))
    prompt = build_single_prompt(text, ctx_before, ctx_after)

    best_result = None

    for retry in range(MAX_RETRIES):
        result = call_gemini(prompt, timeout=120)
        if not result:
            if retry < MAX_RETRIES - 1:
                time.sleep(2)
            continue

        parsed = parse_single_result(result, n_lines)
        if parsed:
            return parsed

        if not best_result:
            best_result = result

        if retry < MAX_RETRIES - 1:
            time.sleep(1)

    # 最后一次尝试从最佳结果中提取
    if best_result:
        return parse_single_result(best_result, n_lines)

    return None


# ─── 路线数据结构 ────────────────────────────────────

class RouteItem:
    """路线视图中的一个条目"""
    __slots__ = ['offset', 'length', 'text', 'category', 'orig_index',
                 'english_key', 'english']

    def __init__(self, offset, length, text, category, orig_index, english_key):
        self.offset = offset
        self.length = length
        self.text = text
        self.category = category
        self.orig_index = orig_index
        self.english_key = english_key
        self.english = None


def _get_length(item: dict, raw_key: str = 'raw_hex') -> int:
    """获取条目的字节长度（优先用 length 字段，否则用 raw_hex）"""
    length = item.get('length', -1)
    if length > 0:
        return length
    raw = item.get(raw_key, '')
    if raw:
        return len(raw) // 2
    return 0


def build_route_items(data: dict, route: str) -> List[RouteItem]:
    """构建路线视图（按 offset 排序）

    route: 'script' 或 'scriptf'
    """
    items = []

    # common
    for i, item in enumerate(data.get('common', [])):
        ri = RouteItem(item['offset'], _get_length(item, 'raw_hex'),
                       item.get('text', ''), 'common', i, 'english')
        ri.english = item.get('english', '')
        items.append(ri)

    # route-specific
    cat_name = 'script_only' if route == 'script' else 'scriptf_only'
    for i, item in enumerate(data.get(cat_name, [])):
        ri = RouteItem(item['offset'], _get_length(item, 'raw_hex'),
                       item.get('text', ''), cat_name, i, 'english')
        ri.english = item.get('english', '')
        items.append(ri)

    # different
    text_key = 'script_text' if route == 'script' else 'scriptf_text'
    cn_key = 'script_english' if route == 'script' else 'scriptf_english'
    raw_key = 'script_raw' if route == 'script' else 'scriptf_raw'

    for i, item in enumerate(data.get('different', [])):
        ri = RouteItem(item['offset'], _get_length(item, raw_key),
                       item.get(text_key, ''), 'different', i, cn_key)
        ri.english = item.get(cn_key, '')
        items.append(ri)

    items.sort(key=lambda x: x.offset)
    return items


def write_back(data: dict, route_items: List[RouteItem]):
    """将翻译写回原始数据"""
    for ri in route_items:
        if not ri.english:
            continue
        if ri.category == 'common':
            data['common'][ri.orig_index]['english'] = ri.english
        elif ri.category == 'script_only':
            data['script_only'][ri.orig_index]['english'] = ri.english
        elif ri.category == 'scriptf_only':
            data['scriptf_only'][ri.orig_index]['english'] = ri.english
        elif ri.category == 'different':
            data['different'][ri.orig_index][ri.english_key] = ri.english


# ─── 保存与加载 ────────────────────────────────────────

def save_categorized(data: dict, output_path: Path):
    """保存分类格式 JSON（供 write_script_binaries.py 使用）"""
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_existing_translations(data: dict, output_path: Path):
    """从已有翻译文件合并 english 字段到 data

    兼容两种格式：
    - 分类 dict 格式（新格式）
    - 扁平 list 格式（旧格式）
    """
    if not output_path.exists():
        return

    with open(output_path, 'r', encoding='utf-8') as f:
        existing = json.load(f)

    if isinstance(existing, list):
        # 旧的扁平格式：按 offset 映射
        trans_map = {}
        for item in existing:
            offset = item.get('offset')
            if offset is not None:
                trans_map[offset] = item

        for cat in ['common', 'script_only', 'scriptf_only']:
            for item in data.get(cat, []):
                ex = trans_map.get(item.get('offset'))
                if ex and ex.get('english'):
                    item['english'] = ex['english']

        for item in data.get('different', []):
            ex = trans_map.get(item.get('offset'))
            if ex:
                if ex.get('script_english'):
                    item['script_english'] = ex['script_english']
                if ex.get('scriptf_english'):
                    item['scriptf_english'] = ex['scriptf_english']
    else:
        # 新的分类格式
        for cat in ['common', 'script_only', 'scriptf_only']:
            ex_map = {item.get('offset'): item.get('english', '')
                      for item in existing.get(cat, []) if item.get('english')}
            for item in data.get(cat, []):
                en = ex_map.get(item.get('offset'))
                if en:
                    item['english'] = en

        for ex_item in existing.get('different', []):
            for item in data.get('different', []):
                if ex_item.get('offset') == item.get('offset'):
                    if ex_item.get('script_english'):
                        item['script_english'] = ex_item['script_english']
                    if ex_item.get('scriptf_english'):
                        item['scriptf_english'] = ex_item['scriptf_english']


# ─── 翻译调度 ────────────────────────────────────────

def needs_translation(ri: RouteItem, route: str, force: bool) -> bool:
    """判断条目是否需要翻译"""
    if not ri.text.strip():
        return False
    if force:
        # 强制重译：scriptf 路线中 common 条目不重复翻译
        if route == 'scriptf' and ri.category == 'common':
            return False
        return True
    # 增量模式：只翻译没有中文的
    if ri.english:
        return False
    # scriptf 路线中 common 条目已在 script 路线翻译过
    if route == 'scriptf' and ri.category == 'common':
        return False
    return True


def translate_route(data: dict, route: str, filename: str,
                    force: bool, output_path: Path,
                    text_dedup: dict = None) -> Tuple[int, int]:
    """翻译一条路线，返回 (new_translations, total_items)

    text_dedup: 文本去重字典，key = entry.text.strip(), value = 中文翻译。
                日文文本完全匹配时复用翻译，避免重复调用 API。
    """
    if text_dedup is None:
        text_dedup = {}

    route_items = build_route_items(data, route)
    if not route_items:
        return 0, 0

    route_label = "男主" if route == "script" else "女主"
    total = len(route_items)

    # 统计需要翻译的条目数
    need_count = sum(1 for ri in route_items if needs_translation(ri, route, force))
    already = sum(1 for ri in route_items if ri.english)

    if need_count == 0:
        print(f"  {route_label}路线: 全部已翻译 ({total} 条)")
        return 0, total

    print(f"  {route_label}路线: {need_count} 条需翻译 (共 {total} 条, 已有 {already})")

    new_count = 0
    api_calls = 0
    dedup_count = 0

    try:
        for pos, ri in enumerate(route_items):
            if not needs_translation(ri, route, force):
                continue

            text_key = ri.text.strip()

            # 去重：检查是否已有相同文本的翻译
            if text_key in text_dedup:
                ri.english = text_dedup[text_key]
                new_count += 1
                dedup_count += 1
                continue

            # 构建上下文
            ctx_before = []
            for ctx_ri in route_items[max(0, pos - CONTEXT_ENTRIES):pos]:
                jp = ctx_ri.text.strip()
                en = ctx_ri.english if ctx_ri.english else None
                ctx_before.append((jp, en))

            ctx_after = []
            for ctx_ri in route_items[pos + 1:pos + 1 + CONTEXT_ENTRIES]:
                ctx_after.append(ctx_ri.text.strip())

            # 调用 API
            print(f"    [{pos+1}/{total}] {text_key[:30]}...", end=" ", flush=True)

            en = translate_single_entry(ri.text, ctx_before, ctx_after)
            api_calls += 1

            if en:
                ri.english = en
                text_dedup[text_key] = en
                new_count += 1
                print(f"→ {en[:30]}")
            else:
                print("失败")

            # API 调用间隔
            time.sleep(RATE_LIMIT_DELAY)

            # 定期保存
            if api_calls % SAVE_EVERY_N_CALLS == 0:
                write_back(data, route_items)
                save_categorized(data, output_path)
                print(f"    [已保存进度 - {api_calls} 次调用]")

    except QuotaExhaustedError as e:
        print(f"\n    [!] {e}")
        print(f"    [!] 已完成 {api_calls} 次调用，紧急保存进度...")
        write_back(data, route_items)
        save_categorized(data, output_path)
        print(f"    [!] 进度已保存。请等配额恢复后用增量模式继续。")
        raise

    # 最终写回
    write_back(data, route_items)

    # 将所有已翻译条目写入去重字典
    for ri in route_items:
        if ri.english:
            text_dedup[ri.text.strip()] = ri.english

    if dedup_count > 0:
        print(f"  {route_label}路线去重复用: {dedup_count} 条")

    print(f"  {route_label}路线完成: 新增 {new_count} 条 (API {api_calls} 次)")
    return new_count, total


# ─── 文件级处理 ────────────────────────────────────────

def translate_file(json_path: Path, force: bool = False) -> Tuple[int, int]:
    """翻译单个 JSON 文件，返回 (translated, total)"""
    filename = json_path.name
    output_path = TRANSLATED_DIR / filename

    print(f"\n{'='*60}")
    print(f"处理: {filename}")

    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # 合并已有翻译（force 模式也合并，以便配额耗尽后续翻）
    load_existing_translations(data, output_path)

    # 文本级去重字典：script 翻译完后，scriptf 中相同文本直接复用
    text_dedup = {}

    # Script 路线
    new_s, total_s = translate_route(data, 'script', filename, force, output_path,
                                     text_dedup=text_dedup)

    # 中间保存
    save_categorized(data, output_path)

    # Scriptf 路线（携带 script 的去重字典）
    new_f, total_f = translate_route(data, 'scriptf', filename, force, output_path,
                                     text_dedup=text_dedup)

    # 最终保存
    save_categorized(data, output_path)

    # 统计
    total_count = 0
    translated_count = 0
    for cat in ['common', 'script_only', 'scriptf_only']:
        for item in data.get(cat, []):
            total_count += 1
            if item.get('english'):
                translated_count += 1
    for item in data.get('different', []):
        total_count += 1
        if item.get('script_english'):
            translated_count += 1
        total_count += 1
        if item.get('scriptf_english'):
            translated_count += 1

    if total_count > 0:
        pct = translated_count / total_count * 100
        print(f"  完成: {translated_count}/{total_count} ({pct:.1f}%)")
    else:
        print(f"  完成: 无需翻译的条目")

    return translated_count, total_count


# ─── 主程序 ────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="SMT NINE 逐条上下文翻译工具")
    parser.add_argument('--force', action='store_true',
                        help='强制重新翻译所有条目（忽略已有翻译）')
    parser.add_argument('--file', type=str, default=None,
                        help='只翻译指定文件（如 MSN.mgp.json）')
    args = parser.parse_args()

    mode_str = '强制重译' if args.force else '增量翻译'
    print("=" * 60)
    print("SMT NINE 逐条上下文翻译工具")
    print(f"模式: {mode_str}")
    print(f"上下文条目数: 前后各 {CONTEXT_ENTRIES} 条")
    print(f"API 间隔: {RATE_LIMIT_DELAY}s")
    print("=" * 60)

    all_files = [f for f in EXTRACTED_DIR.glob("*.json") if not f.name.startswith('_')]
    mgs_files = sorted(f for f in all_files if f.name.endswith('.mgs.json'))
    mgp_files = sorted(f for f in all_files if f.name.endswith('.mgp.json'))
    other_files = sorted(f for f in all_files if not f.name.endswith('.mgs.json') and not f.name.endswith('.mgp.json'))
    json_files = mgs_files + mgp_files + other_files

    if args.file:
        json_files = [f for f in json_files if f.name == args.file]
        if not json_files:
            print(f"未找到文件: {args.file}")
            return

    print(f"\n找到 {len(json_files)} 个JSON文件")

    grand_total = 0
    grand_translated = 0

    file_idx = 0
    while file_idx < len(json_files):
        try:
            while file_idx < len(json_files):
                translated, total = translate_file(json_files[file_idx], force=args.force)
                grand_translated += translated
                grand_total += total
                file_idx += 1
        except QuotaExhaustedError as e:
            wait = e.wait_secs
            if wait is None:
                wait = 300  # 无法解析时默认等5分钟
            # 限制最大等待时间为30分钟
            MAX_WAIT = 1800
            actual_wait = min(wait, MAX_WAIT)
            from datetime import datetime, timedelta
            print("\n" + "=" * 60)
            print(f"[!] 配额耗尽（报告需等 {wait/60:.0f} 分钟）")
            print(f"[!] 实际等待 {actual_wait/60:.0f} 分钟后重试...")
            print(f"[!] 已完成: {grand_translated} 条")
            print("=" * 60, flush=True)
            time.sleep(actual_wait)
            print(f"\n[*] 等待结束，重试翻译...\n", flush=True)

    print("\n" + "=" * 60)
    if grand_total > 0:
        pct = grand_translated / grand_total * 100
        print(f"总计: {grand_translated}/{grand_total} ({pct:.1f}%)")
    else:
        print("无需翻译的条目")
    print("=" * 60)
    print("\n下一步: 运行 write_script_binaries.py 应用翻译")


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        import traceback
        print(f"\n[致命错误] {e}", flush=True)
        traceback.print_exc()
        sys.exit(1)
