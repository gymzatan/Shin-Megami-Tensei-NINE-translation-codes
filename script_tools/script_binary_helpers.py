# -*- coding: utf-8 -*-
"""
SMT NINE 脚本翻译应用工具

策略：
1. 解析原始脚本的槽位结构（每个00分隔的文本段是一个槽位）
2. 尊重翻译中的显式换行（这是翻译者指定的换行点）
3. 解析翻译中的 <XX> 控制码并写回
4. 不做 soft-wrap；放不下就报问题
"""

import sys
import io
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
elif hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from bisect import bisect_left, bisect_right
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
import json
import re
import struct
from pathlib import Path
from typing import Dict, Optional, Set, Tuple, List, Sequence

from cache_paths import load_canonical_cache
from eve_storage_layout import decode_cp932_part_text
from fullwidth_ascii import normalize_visible_ascii, to_fullwidth_char

SCRIPT_DIR = Path(__file__).parent
TRANSLATED_DIR = SCRIPT_DIR / "translated"
OUTPUT_DIR = SCRIPT_DIR / "output"
RL_WINDOW_CACHE: Path | None = None
TBL_CANDIDATES = [
    SCRIPT_DIR.parent / "font_pipeline" / "final_game_f24_full.tbl",
    SCRIPT_DIR.parent / "font_pipeline" / "final_game_f24.tbl",
    SCRIPT_DIR.parent / "font_pipeline" / "sysfont_cn.tbl",
]
FALLBACK_TRANSLATION_DIRS = [
    SCRIPT_DIR / "translated_backup_old",
    SCRIPT_DIR / "translated_old",
]
ORIGINAL_BINARY_TBL_CANDIDATES = [
    SCRIPT_DIR.parent / "backup" / "Media" / "SysFont" / "sysfont.tbl",
    SCRIPT_DIR.parent / "font_pipeline" / "_backup_pre_expand" / "sysfont.tbl",
    SCRIPT_DIR.parent / "font_pipeline" / "sysfont.tbl",
]
BACKUP_DIR = SCRIPT_DIR.parent / "backup" / "Media"
INVALID_TRANSLATION_PREFIXES = (
    "检查：",
    "**Maintaining ",
    "**Matching ",
)
INVALID_TRANSLATION_SUBSTRINGS = (
    "翻译一致 ✓",
    "准确 ✓",
    "日文正确",
)
BAD_TRANSLATION_HINTS = (
    "JP:",
    "同[",
)
DEFAULT_MGP_PAGE_LINE_LIMIT = 3
MGP_VISIBLE_TEXT_OPCODES = {0x02, 0x55, 0x72}
SYMBOL_NORMALIZATION = {
    "·": "・",
    "－": "ー",
    "—": "ー",
    "～": "〜",
    "~": "〜",
    "Ⅰ": "Ｉ",
    "Ⅱ": "ＩＩ",
    "Ⅲ": "ＩＩＩ",
    "Ⅳ": "ＩＶ",
    "é": "e",
    "ā": "a",
    "ū": "u",
    "호": "ho",
}
ORIGINAL_GLYPH_BYTES = {
    # These three symbols already exist in the original script/font data.
    # Write them back with their original raw bytes instead of forcing new TBL entries.
    "∮": bytes.fromhex("8793"),
    "∟": bytes.fromhex("8798"),
    "⊿": bytes.fromhex("8799"),
}
# MGP speaker name records referenced by speaker opcodes (07/08/09).
# Maps Japanese name (cp932) → Chinese translation.
SPEAKER_NAME_TABLE: Dict[str, str] = {
    # Main characters (from translation_glossary.md)
    "ミランダ": "米兰达",
    "ムビオラ": "穆比欧拉",
    "ツヅミ": "鼓",
    "スミレ": "菫",
    "バラキ": "原木",
    "エミ": "艾米",
    "ナイトウ": "内藤",
    "シキ": "式",
    "スティーブン": "史蒂芬",
    "案内係": "接待员",
    "支部の男": "支部男",
    "アイカワ": "相川",
    "ソフィア": "索菲亚",
    "ババ": "婆婆",
    "フェリス": "菲莉丝",
    "アベール": "阿贝尔",
    "ハヤシ": "林",
    # Demon names (from SMT_NINE_demon_names.md)
    "ケルベロス": "刻耳柏洛斯",
    "マリア": "玛利亚",
    "ランダ": "兰达",
    "モリーアン": "摩莉甘",
    "ルシファー": "路西法",
    "ラクシャーサ": "罗刹",
    "アリス": "爱丽丝",
    # NPC types
    "武器屋": "武器屋",
    "係員": "职员",
    "情報屋": "情报商",
    "カフェ店員": "咖啡店员",
    "メシア司教": "弥赛亚主教",
    "道具屋": "道具屋",
    "回復屋": "回复屋",
    "防具屋": "防具屋",
    "アナウンサー": "播音员",
    "スタッフ": "工作人员",
    "観客": "观众",
    "ＮＰＣ女": "ＮＰＣ女",
    "美女": "美女",
    "用心棒": "保镖",
    "局員": "局员",
    "管理局員": "管理局员",
    "ビオラ": "维奥拉",
    "アクマ": "恶魔",
    "男": "男",
    "支配人": "支配人",
    "スミレの父": "菫的父亲",
    "店員": "店员",
    "若者男": "年轻男子",
    "母": "母亲",
    "少年": "少年",
    "少女": "少女",
    "花屋": "花店",
    # Arena / EVE NPCs
    "オカモチ": "冈持",
    "マキシマン": "马克西曼",
    "ヘルナース": "赫尔纳斯",
    "ブッチー": "布奇",
    "グリーンベアー": "绿熊",
    "ツネ": "常",
    "ヒムロ": "冰室",
    "ミウラ": "三浦",
    "サメジマ": "鲛岛",
    "セリ": "芹",
    "マカイ": "魔界",
    "バラキさん": "原木先生",
    "スミレさん": "菫",
    # Additional demons
    "ラグエル": "拉结尔",
    "アーシーズ": "土精灵",
    "エリゴール": "埃力格",
    "ハーピー": "哈耳庇厄",
    "スダマ": "木灵",
    "コカトライス": "鸡蛇",
    "エンジェル": "天使",
    "アズミ": "安昙神",
    "サキュバス": "女梦魔",
    "インキュバス": "男梦魔",
    "ルキフグス": "路西法格",
    "デビルバラキ": "恶魔原木",
    "デビルスミレ": "恶魔菫",
}
# Pre-compute raw bytes → JP/CN mappings for fast lookup during apply.
_SPEAKER_RAW_TO_CN: Dict[bytes, str] = {}
_SPEAKER_RAW_TO_JP: Dict[bytes, str] = {}
for _jp, _cn in SPEAKER_NAME_TABLE.items():
    try:
        _raw = _jp.encode('cp932')
        _SPEAKER_RAW_TO_CN[_raw] = _cn
        _SPEAKER_RAW_TO_JP[_raw] = _jp
    except UnicodeEncodeError:
        pass
_FALLBACK_TRANSLATION_CACHE: Optional[Dict[str, Dict[str, Dict[int, str]]]] = None
_GENERIC_EXACT_TRANSLATION_MEMORY: Optional[Dict[str, str]] = None
LINE_FILLER_RE = re.compile(r'^\s*（补全第\d+行）\s*$')
MGS_WRAPPER_ONLY_LINE_RE = re.compile(r'^(?:<FF>|<FF><[0-9A-Fa-f]{2}>)+$')
DEFAULT_SCRIPT_LINE_WIDTH = 13
RL_STREAM_LINE_WIDTH = 23
ORPHAN_TAIL_PARTICLE_RE = re.compile(r'^[吧吗呢啊呀哦啦嘛耶哟呗呐哈哪][？！?!。．…]*$')
RL_SPEAKER_LINE_RE = re.compile(r'^[^「]{1,8}「')
RL_SPEAKER_CAPTURE_RE = re.compile(r'^([^「]{1,8})「(.*)$')
RL_CONTINUATION_START_RE = re.compile(
    r'^(?:'
    r'[，。、；：:？！?!…」』】）》]+'
    r'|[都就才还也又并而但却仍再更会能该要可把被给跟向对朝往在于从将拿让替为和与及]'
    r'|不(?:是|会|能|该|要|用|知|认|拿|去|想|行|懂)'
    r'|有(?:可|人|点|时|些|人)'
    r'|没(?:有|人|法|想)'
    r'|如果|因为|所以|于是|然后|而且|但是|不过|的话|的话，'
    r')'
)
RL_HARD_BREAK_AFTER = set("。！？?!；;…")
RL_SOFT_BREAK_AFTER = set("，、,：:")
RL_BAD_LINE_START = set("，。、！？；：:、)]】》」』")
RL_BAD_LINE_END = set("([【《「『")
RL_PREFIX_TRANSFER_CHARS = {"「", "『", "（", "【", "〈", "《", "〔", "［", "｛"}
RL_CONNECTOR_PREFIXES = (
    "但是", "可是", "不过", "然而", "所以", "因此", "于是", "然后", "接着",
    "如果", "虽然", "为了", "只是", "否则", "要是", "哪怕", "并且", "而且",
    "那么", "那就", "因为",
)
RL_BAD_TAIL_PREFIXES = (
    "吧", "吗", "呢", "啊", "呀", "哦", "啦", "嘛", "耶", "哟", "呗", "呐", "哈", "哪",
    "了吧", "了吗", "了呢", "了啊", "了呀", "了哦", "了嘛",
)
RL_BAD_NEXT_PREFIXES = (
    "不", "没", "就", "都", "会", "的", "了", "吧", "啊", "呢", "吗", "呀", "哦",
    "用", "在", "将", "把", "被", "给", "跟", "对", "向", "从", "到", "与", "和",
)
RL_TWO_CHAR_WORDS = {
    "结束", "整理", "号码", "百货", "商场", "购物", "中心", "终端", "管理", "身份",
    "确认", "使用", "欢迎", "享用", "偶像", "机会", "演唱", "哥哥", "姐姐", "里姬",
    "美纪", "当天", "首日", "限流", "新宿", "可能", "拜托", "姓名", "报上", "不报",
}
RL_PROTECTED_TERMS = (
    "里姬美纪",
    "ＡＬＴＯ前面",
    "简易终端机",
    "整理号码",
    "购物中心",
    "演唱会",
    "中央管理局",
    "管理局员",
    "除骇者",
)
RL_HIDDEN_LABEL_TRANSLATIONS = {
    "自宅": "家中",
    "質問": "提问",
    "了解": "了解",
    "移動": "移动",
    "竜宮城": "龙宫城",
    "真東京": "真东京",
    "工場地帯": "工厂地带",
    "住宅街": "住宅区",
}
RL_RECORD_LABEL_TRANSLATIONS = {
    "ガイア教施設": "盖亚教设施",
    "見晴らしの良い場所": "视野开阔之地",
    "どう思う？": "你怎么看？",
    "どちらに行く？": "去哪边？",
}


class WritebackFailure(RuntimeError):
    """Fail-fast writeback error with entry context."""


def raise_writeback_failure(
    file_name: str,
    error: str,
    offset: Optional[int] = None,
    japanese: str = "",
    english: str = "",
    attempted_candidate: str = "",
) -> None:
    lines = [f"写回失败: {file_name}"]
    if offset is not None:
        lines.append(f"offset: {offset}")
    lines.append(f"error: {error}")
    if japanese:
        lines.append(f"jp: {japanese}")
    if english:
        lines.append(f"en: {english}")
    if attempted_candidate and attempted_candidate != english:
        lines.append(f"attempted: {attempted_candidate}")
    raise WritebackFailure("\n".join(lines))
RL_DIALOGUE_BREAK_LINES = {
    "潜入",
    "交谈",
    "问题",
    "了解",
    "导航",
    "家中",
    "ＣＡＬＬ",
    "去",
    "不去",
    "里姬",
    "否定",
    "肯定",
}
RL_PREFIX_PRESERVED_SLOT_OVERRIDES = {
    66949: "画廊多普勒地下仓库",
    73733: "视野开阔之地",
}
RL_EXACT_SLOT_OVERRIDES = {
    "ＣＡＬＬ": "ＣＡＬＬ",
    "ダイブ": "潜入",
    "話す": "交谈",
    "ウラヒメ": "里姬",
    "自宅": "家中",
    "質問": "问题",
    "了解": "了解",
    "ナビ": "导航",
    "ノイズ": "噪声",
    "デバッカー": "除骇者",
    "エナジー協会": "能源协会",
    "ドール化": "人偶化",
    "マグネタイト": "MAG",
    "バラキ「": "原木「",
    "スミレ「": "菫「",
    "ミランダ「": "米兰达「",
    "ツヅミ「": "鼓「",
    "エミ「": "艾米「",
    "母「": "妈妈「",
    "案内係「": "接待员「",
    "フェリス「": "菲莉丝「",
    "ムビオラ「": "穆比欧拉「",
    "ナイトウ「": "内藤「",
    "支部の男「": "支部男「",
    "本部に来てくれ。": "到本部来。",
    "よろしいですよ。": "可以。",
    "待ち合せ場所": "会面地点",
    "先に行ってっからな。": "我先过去了。",
    "一緒に池袋に行こう。": "一起去池袋吧。",
    "出頭してくれ。": "来报到。",
    "とにかく気をつけて行ってきてね。": "总之路上小心。",
    "品川大聖堂に行ってみましょう。": "去品川大圣堂看看吧。",
    "パスワードについて調べましょう。": "去查查密码吧。",
    "六本木に行こうゼ、": "去六本木吧",
    "見ていろよ。": "你就看着吧。",
    "どうしますか？": "怎么办？",
    "行く": "去",
    "行かない": "不去",
    "司令室に集合してくれ。": "到司令室集合。",
    "新宿まで来いよ！": "快来新宿吧！",
    "イデアスペースをお楽しみ下さい。": "请尽情享受理念空间。",
    "よかったら遊びに来いよ。": "有空就来玩吧。",
    "気をつけてね、": "小心点，",
    "エミちゃんが…": "艾米她……",
    "スミレ「どうする、": "菫「怎么办，",
    "スミレ「もちろん、行くよね？": "菫「当然会去吧？",
    "エミ「じゃ、いってきまぁす！": "艾米「那我出门啦！",
    "ツヅミ「重大な話がある。": "鼓「有重要的事。",
    "バラキ「じゃ、またな。": "原木「那回头见。",
    "『ネットニュース』": "《网络新闻》",
    "案内係「ご利用ですね、<01>さま。": "接待员「欢迎使用，<01>阁下。",
    "案内係「ご利用ですね、": "接待员「欢迎使用，",
    "さま。": "阁下。",
    "案内係「それでは、イデアスペースの": "接待员「那么，理念空间的",
    "世界を十分にご堪能下さい。": "世界，请尽情享受。",
    "案内係「<01>さまですね。": "接待员「是<01>阁下呢。",
    "さまですね。": "阁下呢。",
    "確認が取れました。": "已经确认完毕。",
    "案内係「それでは、イデアスペースでの生活を": "接待员「那么，理念空间中的生活",
    "お楽しみ下さい。": "请尽情享受。",
    "いつもご利用ありがとうございます。": "感谢您一直以来的使用。",
    "スミレ「あ、<02>！": "菫「あ，<02>！",
    "スミレ「あ、": "菫「啊，",
    "バラキ「あ、": "原木「啊，",
    "スミレ「ねえ、": "菫「喂，",
    "スミレ「ねえ": "菫「喂",
    "スミレ「あのね": "菫「对了",
    "ムビオラ「<02>、またあとでな。": "穆比欧拉「<02>，回头见。",
    "、またあとでな。": "，回头见。",
    "ミランダ「<02>、大変なことが起こったわ！": "米兰达「<02>，出大事了！",
    "、大変なことが起こったわ！": "，出大事了！",
    "ミランダ「<02>、これを見て。": "米兰达「<02>，你看这个。",
    "、これを見て。": "，看这个。",
    "スミレ「行こう、<02>！": "菫「走吧，<02>！",
    "スミレ「行こう、": "菫「走吧，",
    "ミランダ「<02>、明日、": "米兰达「<02>，明天，",
    "バラキ「よぉ、<02>、": "原木「哟，<02>，",
    "バラキ「よぉ、": "原木「哟，",
    "バラキ「よぉ<02>、こないだ話した": "原木「哟，<02>，上次说的",
    "バラキ「よぉ": "原木「哟",
    "、こないだ話した": "，上次说的",
    "バラキ「よぉ<02>。": "原木「哟，<02>。",
    "ミランダ「<02>、ミランダです。": "米兰达「<02>，我是米兰达。",
    "、ミランダです。": "，是我。",
    "ツヅミ「<02>、新たな任務が入った。": "鼓「<02>，有新任务进来了。",
    "、新たな任務が入った。": "，有新任务。",
    "、詳しいことはツヅミから": "，详情去问鼓。",
    "知っているようですね。": "看来你已经知道了。",
    "オレは": "我是",
    "以外を": "以外",
    "@調べてみよう。": "@调查一下吧。",
    "、あなたも街について": "，你也在查这座城",
    "、君も街について": "，你也在查这座城",
    "が海上に出たら、": "一到海上，",
    "、秋葉原にある": "，在秋叶原的",
    "、まさか": "，不会吧",
    "、これ見て。": "，看这个。",
    "、これ見てくれ。": "，看这个。",
    "<17>+-!'+<1D>#\"<01>画廊ドッペルの地下倉庫": "<17>+-!'+<1D>#\"<01>画廊多普勒地下仓库",
    "<13><0F>#<1F><1B>'%!<1F>!,<01>見晴らしの良い場所": "<13><0F>#<1F><1B>'%!<1F>!,<01>视野开阔之地",
    "スミレ「今度はアタシが": "菫「这次换我",
    "と行く！": "一起去！",
    "の男「これはガイア教に入信するための": "男「这是加入盖亚教的",
    "ムビオラ「その街はいつできたのだ？": "穆比欧拉「那座城何时建成？",
    "スミレ「さぁ…": "菫「谁知道…",
    "、ミランダ、": "，米兰达，",
    "壊しちゃ": "毁掉了",
    "『原宿竹下通り』の構築に反対し…": "反对“原宿竹下通”建设…",
    "、ガイア教の行動をどう思う？": "，你怎么看盖亚教？",
    "バラキ「悪魔が出てくるのって、": "原木「恶魔会出现，",
    "発散させるために作られた場所。": "为了发泄而创造的地方。",
    "ついて来て、": "跟我来，",
    "、ムビオラだ。": "，是我。",
    "ムビオラ「行こう、": "穆比欧拉「走吧，",
    "バラキ「もう、": "原木「现在，",
    "を束縛するものは、": "谁也束缚不了你",
    "これからどこに行こう、": "接下来去哪儿，",
    "スミレ「腕試しのつもりで": "菫「就当试试身手",
    "届いているみたいだよ。": "好像已经送到了。",
    "ムビオラ「新人の君に頼んで": "穆比欧拉「拜托你这个新人",
    "ライフゴーストの情報が": "生命幽灵的消息",
    "バラキ「中央って、いったいなんなんだよ": "原木「中央到底是什么啊？",
    "バラキ「中央って、いったいなんなんだよ？": "原木「中央到底是什么啊？",
    "さんを": "带到",
    "イデアスペースのアジトに": "理念空间的据点去",
    "子供の誘拐事件を任": "儿童绑架案。",
    "子供の誘拐事件を任されたわ。": "儿童绑架案。",
    "バラキ「今日やるそうだ！": "原木「就在今天呢！",
    "ムビオラ「君はここの風紀を乱すだけだ！": "穆比欧拉「你只会破坏这里的秩序！",
    "ミランダ「イデアスペースで具現化さ": "米兰达「在理念空间具现化的",
    "ミランダ「イデアスペースで具現化された意識が、": "米兰达「在理念空间具现化的意识，",
}
_RL_EXACT_TRANSLATION_MEMORY: Optional[Dict[str, str]] = None
_RL_EXACT_GROUP_TRANSLATION_MEMORY: Optional[List[Dict[str, object]]] = None


def resolve_tbl_file(tbl_path: Optional[Path] = None) -> Path:
    """Resolve the preferred write-back TBL, allowing an explicit override."""
    if tbl_path is not None:
        return tbl_path

    for candidate in TBL_CANDIDATES:
        if candidate.exists():
            return candidate

    return TBL_CANDIDATES[0]


def infer_script_line_width(filename: str) -> int:
    return RL_STREAM_LINE_WIDTH if filename.upper() == 'RL.MGP' else DEFAULT_SCRIPT_LINE_WIDTH


def encode_writeback_text(text: str, char_map: Dict[str, bytes]) -> bytes:
    out = bytearray()
    for ch in text:
        code = char_map.get(ch)
        if code is None:
            raise KeyError(ch)
        out.extend(code)
    return bytes(out)


def patch_rl_hidden_labels(data: bytearray, char_map: Dict[str, bytes]) -> None:
    """
    RL.mgp contains hidden call-overlay labels that are not extracted into JSON.
    They still live in the binary and must be translated after normal text write-back.
    """
    for original_text, translated_text in RL_HIDDEN_LABEL_TRANSLATIONS.items():
        src = original_text.encode('cp932')
        dst = encode_writeback_text(translated_text, char_map)
        if len(src) != len(dst):
            raise ValueError(
                f"RL隐藏标签长度变化: {original_text}->{translated_text} ({len(src)} != {len(dst)})"
            )
        start = 0
        while True:
            idx = data.find(src, start)
            if idx < 0:
                break
            data[idx:idx + len(src)] = dst
            start = idx + len(dst)


def sanitize_translation_text(text: str) -> str:
    """Strip obvious review noise and normalize symbol variants before encoding."""
    if not text:
        return ""

    cleaned = text.replace('\r\n', '\n').replace('\r', '\n')
    # Keep explicit leading/trailing blank lines: translators use them to leave
    # specific script spans empty on purpose.
    cleaned = cleaned.strip(" \t")

    probe = cleaned.lstrip('\n')
    if probe.startswith("修正后的译文："):
        prefix_idx = cleaned.find("修正后的译文：")
        cleaned = cleaned[:prefix_idx] + cleaned[prefix_idx + len("修正后的译文："):].lstrip(" \t")
        probe = cleaned.lstrip('\n')

    if probe.startswith("**"):
        return ""
    if any(probe.startswith(prefix) for prefix in INVALID_TRANSLATION_PREFIXES):
        return ""
    if any(token in probe for token in INVALID_TRANSLATION_SUBSTRINGS):
        return ""
    if "✓" in cleaned or "\ufffd" in cleaned:
        return ""

    cleaned_lines = [
        line.rstrip(" \t")
        for line in cleaned.split('\n')
        if not LINE_FILLER_RE.match(line.strip())
    ]
    cleaned = '\n'.join(cleaned_lines)
    if not cleaned.strip(" \t\n"):
        return ""

    out = ''.join(SYMBOL_NORMALIZATION.get(char, char) for char in cleaned)
    return normalize_visible_ascii(out, preserve_control_tags=True)


def sanitize_mgs_translation_text(text: str) -> str:
    """Preserve runtime-visible MGS text bytes without symbol normalization."""
    if not text:
        return ""

    cleaned = text.replace('\r\n', '\n').replace('\r', '\n')
    cleaned = cleaned.strip(" \t")

    probe = cleaned.lstrip('\n')
    if probe.startswith("修正后的译文："):
        prefix_idx = cleaned.find("修正后的译文：")
        cleaned = cleaned[:prefix_idx] + cleaned[prefix_idx + len("修正后的译文："):].lstrip(" \t")
        probe = cleaned.lstrip('\n')

    if probe.startswith("**"):
        return ""
    if any(probe.startswith(prefix) for prefix in INVALID_TRANSLATION_PREFIXES):
        return ""
    if any(token in probe for token in INVALID_TRANSLATION_SUBSTRINGS):
        return ""
    if "✓" in cleaned or "\ufffd" in cleaned:
        return ""

    cleaned_lines = [
        line.rstrip(" \t")
        for line in cleaned.split('\n')
        if not LINE_FILLER_RE.match(line.strip())
    ]
    cleaned = '\n'.join(cleaned_lines)
    if not cleaned.strip(" \t\n"):
        return ""
    return cleaned



def is_bad_translation_text(text: str) -> bool:
    if not text:
        return False
    return any(hint in text for hint in BAD_TRANSLATION_HINTS)


def load_fallback_translation_cache() -> Dict[str, Dict[str, Dict[int, str]]]:
    return {}


def load_generic_exact_translation_memory() -> Dict[str, str]:
    global _GENERIC_EXACT_TRANSLATION_MEMORY
    if _GENERIC_EXACT_TRANSLATION_MEMORY is not None:
        return _GENERIC_EXACT_TRANSLATION_MEMORY

    memory: Dict[str, str] = {}
    try:
        cache = load_canonical_cache()
    except Exception:
        cache = {}

    for jp, en in cache.items():
        jp_text = str(jp or "").strip()
        cn_text = sanitize_translation_text(str(en or "")).strip()
        if not jp_text or not cn_text or is_bad_translation_text(cn_text):
            continue
        memory.setdefault(jp_text, cn_text)

    _GENERIC_EXACT_TRANSLATION_MEMORY = memory
    return memory


def load_rl_exact_translation_memory() -> Dict[str, str]:
    global _RL_EXACT_TRANSLATION_MEMORY
    if _RL_EXACT_TRANSLATION_MEMORY is not None:
        return _RL_EXACT_TRANSLATION_MEMORY

    memory: Dict[str, str] = {}
    for jp, en in RL_EXACT_SLOT_OVERRIDES.items():
        jp_text = jp.strip()
        cn_text = sanitize_translation_text(en).strip()
        if not jp_text or not cn_text or is_bad_translation_text(cn_text):
            continue
        memory.setdefault(jp_text, cn_text)

    _RL_EXACT_TRANSLATION_MEMORY = memory
    return memory


def load_rl_exact_group_translation_memory() -> List[Dict[str, object]]:
    global _RL_EXACT_GROUP_TRANSLATION_MEMORY
    if _RL_EXACT_GROUP_TRANSLATION_MEMORY is not None:
        return _RL_EXACT_GROUP_TRANSLATION_MEMORY

    entries: List[Dict[str, object]] = []
    seen: Set[Tuple[str, str, str]] = set()

    def add_entry(
        jp_text: str,
        cn_text: str,
        *,
        speaker_en: str = "",
    ) -> None:
        jp_clean = sanitize_translation_text(jp_text)
        cn_clean = sanitize_translation_text(cn_text)
        speaker_clean = sanitize_translation_text(speaker_en)
        if not jp_clean or not cn_clean or is_bad_translation_text(cn_clean):
            return
        key = (jp_clean, cn_clean, speaker_clean)
        if key in seen:
            return
        seen.add(key)
        entries.append({
            'jp_lines': jp_clean.split('\n'),
            'cn_lines': cn_clean.split('\n'),
            'speaker_en': speaker_clean,
            'jp_text': jp_clean,
        })

    for jp_text, cn_text in RL_EXACT_SLOT_OVERRIDES.items():
        add_entry(jp_text, cn_text)

    if RL_WINDOW_CACHE is not None and RL_WINDOW_CACHE.exists():
        try:
            cache_data = json.loads(RL_WINDOW_CACHE.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            cache_data = {}
        raw_entries = cache_data.get('entries') if isinstance(cache_data, dict) else None
        if isinstance(raw_entries, dict):
            for jp_text, payload in raw_entries.items():
                if not isinstance(payload, dict):
                    continue
                cn_text = str(payload.get('en') or payload.get('text') or "")
                speaker_en = str(payload.get('speaker_en') or "")
                add_entry(str(jp_text), cn_text, speaker_en=speaker_en)

    entries.sort(
        key=lambda item: (
            -len(item['jp_lines']),  # type: ignore[arg-type]
            -len(item['jp_text']),   # type: ignore[arg-type]
            str(item['jp_text']),
        )
    )
    _RL_EXACT_GROUP_TRANSLATION_MEMORY = entries
    return entries


def match_rl_exact_entry_group(
    local_texts: List[Dict[str, object]],
    start_pos: int,
    entry: Dict[str, object],
    decode_map: Dict[bytes, str],
) -> Optional[Tuple[List[int], Optional[str]]]:
    jp_lines = list(entry.get('jp_lines') or [])
    if not jp_lines:
        return None
    if start_pos + len(jp_lines) > len(local_texts):
        return None

    record_indices: List[int] = []
    speaker_jp: Optional[str] = None
    for idx, expected_line in enumerate(jp_lines):
        local_text = local_texts[start_pos + idx]
        local_idx = int(local_text['local_idx'])
        current_text = decode_entry_bytes(bytes(local_text['raw']), decode_map)
        if current_text == expected_line:
            record_indices.append(local_idx)
            continue
        if idx == 0:
            speaker_match = RL_SPEAKER_CAPTURE_RE.match(current_text)
            if speaker_match and speaker_match.group(2) == expected_line:
                speaker_jp = speaker_match.group(1)
                record_indices.append(local_idx)
                continue
        return None

    return record_indices, speaker_jp


def patch_rl_scene_exact_groups(
    replacements: Dict[int, bytes],
    local_texts: List[Dict[str, object]],
    char_map: Dict[str, bytes],
    decode_map: Dict[bytes, str],
) -> int:
    patched = 0
    exact_entries = load_rl_exact_group_translation_memory()
    pos = 0
    while pos < len(local_texts):
        matched = False
        for entry in exact_entries:
            matched_group = match_rl_exact_entry_group(
                local_texts,
                pos,
                entry,
                decode_map,
            )
            if matched_group is None:
                continue

            record_indices, speaker_jp = matched_group
            cn_lines = list(entry.get('cn_lines') or [])
            if len(cn_lines) > len(record_indices):
                continue

            speaker_en = ""
            if speaker_jp:
                speaker_en = SPEAKER_NAME_TABLE.get(speaker_jp) or str(entry.get('speaker_en') or "")
                if not speaker_en:
                    continue

            encoded_records: List[bytes] = []
            try:
                material_lines = list(cn_lines)
                if speaker_en and material_lines:
                    material_lines[0] = f"{speaker_en}「{material_lines[0]}" if material_lines[0] else f"{speaker_en}「"
                    jp_text = '\n'.join(str(line) for line in (entry.get('jp_lines') or []))
                    material_lines = _add_rl_speaker_indent('\n'.join(material_lines), jp_text).split('\n')
                for line_idx, _record_idx in enumerate(record_indices):
                    line = material_lines[line_idx] if line_idx < len(material_lines) else ""
                    encoded = encode_tokens(tokenize_line(line), char_map) if line else b""
                    if len(encoded) + 1 > 0xFF:
                        raise ValueError
                    encoded_records.append(encoded)
            except (KeyError, ValueError):
                continue

            for record_idx, encoded in zip(record_indices, encoded_records):
                replacements[record_idx] = encoded
            patched += len(record_indices)
            pos += len(record_indices)
            matched = True
            break

        if not matched:
            pos += 1

    return patched


def _insert_mid_speakers(
    item: dict,
    english: str,
    jp_text: str,
) -> Tuple[str, str]:
    """Re-insert mid-entry speaker lines that were extracted into *mid_speakers*.

    During extraction, speaker records that appear in the middle of merged
    entries (not line-0) are stripped from text/english and stored in the
    ``mid_speakers`` field.  Before writeback we must re-insert them at
    the correct part positions so that the line↔part 1:1 mapping holds.

    Each mid_speaker has ``part_index`` (0-based index into parts[]) and
    ``speaker_jp``.  Because the line-0 speaker is prepended before this
    function is called, the insertion index equals ``part_index``.
    """
    mid_speakers = item.get('mid_speakers')
    if not mid_speakers:
        return english, jp_text

    # Skip speaker-only entries (all parts are speakers, no dialogue to insert into)
    parts = item.get('parts') or []
    if parts and all(p.get('bytecode_kind') == 'speaker' for p in parts):
        return english, jp_text

    has_line0_speaker = bool(item.get('speaker'))
    for ms in sorted(mid_speakers, key=lambda m: int(m['part_index'])):
        idx = int(ms['part_index'])
        # Skip line-0 speaker if already handled by the speaker field
        if idx == 0 and has_line0_speaker:
            continue
        sp_jp = ms.get('speaker_jp', '')
        sp_cn = SPEAKER_NAME_TABLE.get(sp_jp, sp_jp)

        if english:
            cn_lines = english.split('\n')
            cn_lines.insert(idx, sp_cn)
            english = '\n'.join(cn_lines)

        if jp_text:
            jp_lines = jp_text.split('\n')
            jp_lines.insert(idx, sp_jp)
            jp_text = '\n'.join(jp_lines)

    return english, jp_text


def _part_uses_speaker_slot(part: Dict[str, object]) -> bool:
    kind = str(part.get('bytecode_kind') or '')
    if kind:
        return kind == 'speaker'
    bc_raw = str(part.get('bytecode_raw') or '')
    if bc_raw.startswith('01') and len(bc_raw) >= 4 and bc_raw[2:4] in ('07', '08', '09'):
        return True
    return len(bc_raw) >= 2 and bc_raw[:2] in ('07', '08', '09')


def _speaker_name_from_part(part: Dict[str, object]) -> Optional[str]:
    raw_hex = str(part.get('raw_hex') or '')
    if not raw_hex:
        return None
    try:
        raw = bytes.fromhex(raw_hex)
    except ValueError:
        return None
    return _SPEAKER_RAW_TO_JP.get(raw)


def _load_side_value(item: dict, key: str, side_prefix: Optional[str]) -> object:
    if side_prefix:
        side_value = item.get(f'{side_prefix}_{key}')
        if side_value is not None:
            return side_value
    return item.get(key)


def _extract_exact_speaker_projection(
    item: dict,
    parts: List[Dict[str, object]],
    *,
    side_prefix: Optional[str] = None,
) -> Tuple[Optional[str], List[Dict[str, object]]]:
    raw_part_line_map = _load_side_value(item, 'part_line_map', side_prefix)
    raw_storage_jp_lines = _load_side_value(item, 'storage_jp_lines', side_prefix)
    raw_storage_line_roles = _load_side_value(item, 'storage_line_roles', side_prefix)

    normalized_part_line_map = normalize_part_line_map(raw_part_line_map, parts)
    if (
        normalized_part_line_map is None
        or not isinstance(raw_storage_jp_lines, list)
        or not isinstance(raw_storage_line_roles, list)
        or not raw_storage_jp_lines
        or len(raw_storage_jp_lines) != len(raw_storage_line_roles)
        or max(normalized_part_line_map) >= len(raw_storage_jp_lines)
    ):
        return None, []

    line_to_first_part: Dict[int, int] = {}
    for part_index, line_index in enumerate(normalized_part_line_map):
        line_to_first_part.setdefault(int(line_index), int(part_index))

    exact_projected_speakers: List[Dict[str, object]] = []
    exact_storage_speaker: Optional[str] = None
    for line_index, raw_role in enumerate(raw_storage_line_roles):
        if str(raw_role or '') != 'speaker':
            continue
        speaker_jp = str(raw_storage_jp_lines[line_index] or '')
        if not speaker_jp:
            continue
        part_index = line_to_first_part.get(line_index)
        if part_index is None:
            continue
        exact_projected_speakers.append({
            'part_index': int(part_index),
            'text_line': int(part_index),
            'speaker_jp': speaker_jp,
        })
        if part_index == 0 and exact_storage_speaker is None:
            exact_storage_speaker = speaker_jp

    return exact_storage_speaker, exact_projected_speakers


def _resolve_storage_speaker_layout(
    item: dict,
    parts: List[Dict[str, object]],
    *,
    side_prefix: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], List[Dict[str, object]]]:
    speaker_positions = [
        idx
        for idx, part in enumerate(parts)
        if isinstance(part, dict) and _part_uses_speaker_slot(part)
    ]

    speaker: Optional[str] = None
    speaker_source: Optional[str] = None
    raw_speaker = _load_side_value(item, 'speaker', side_prefix)
    if isinstance(raw_speaker, str) and raw_speaker:
        speaker = raw_speaker

    raw_source = _load_side_value(item, 'speaker_source', side_prefix)
    if isinstance(raw_source, str) and raw_source:
        speaker_source = raw_source

    exact_storage_speaker, exact_projected_speakers = _extract_exact_speaker_projection(
        item,
        parts,
        side_prefix=side_prefix,
    )
    if exact_projected_speakers:
        return exact_storage_speaker, speaker_source, exact_projected_speakers

    speaker_names_from_parts: List[Optional[str]] = [
        _speaker_name_from_part(parts[pos])
        for pos in speaker_positions
    ]
    if speaker_positions and speaker_positions[0] == 0 and speaker_names_from_parts and speaker_names_from_parts[0]:
        storage_speaker = speaker_names_from_parts[0]
    else:
        storage_speaker = speaker if speaker_positions and speaker_positions[0] == 0 else None

    if speaker_positions and all(speaker_names_from_parts):
        return (
            storage_speaker,
            speaker_source,
            [
                {
                    'part_index': pos,
                    'text_line': pos,
                    'speaker_jp': str(speaker_jp),
                }
                for pos, speaker_jp in zip(speaker_positions, speaker_names_from_parts)
            ],
        )

    candidate_mid_speakers = None
    if side_prefix:
        candidate_mid_speakers = item.get(f'{side_prefix}_mid_speakers')
    if candidate_mid_speakers is None:
        candidate_mid_speakers = item.get('mid_speakers')

    projected_mid_speakers: List[Dict[str, object]] = []
    if not speaker_positions or not isinstance(candidate_mid_speakers, list) or not candidate_mid_speakers:
        return storage_speaker, speaker_source, projected_mid_speakers

    ordered_speaker_names: List[str] = []
    for mid_speaker in candidate_mid_speakers:
        if not isinstance(mid_speaker, dict):
            continue
        speaker_jp = str(mid_speaker.get('speaker_jp') or '')
        if speaker_jp:
            ordered_speaker_names.append(speaker_jp)

    if len(ordered_speaker_names) == len(speaker_positions):
        return (
            storage_speaker,
            speaker_source,
            [
                {
                    'part_index': pos,
                    'text_line': pos,
                    'speaker_jp': speaker_jp,
                }
                for pos, speaker_jp in zip(speaker_positions, ordered_speaker_names)
            ],
        )

    candidate_by_position: Dict[int, Dict[str, object]] = {}
    for mid_speaker in candidate_mid_speakers:
        if not isinstance(mid_speaker, dict):
            continue
        try:
            part_index = int(mid_speaker.get('part_index'))
        except (TypeError, ValueError):
            continue
        speaker_jp = str(mid_speaker.get('speaker_jp') or '')
        if not speaker_jp or part_index not in speaker_positions or part_index in candidate_by_position:
            continue
        candidate_by_position[part_index] = {
            'part_index': part_index,
            'text_line': part_index,
            'speaker_jp': speaker_jp,
        }

    for pos in speaker_positions:
        mapped = candidate_by_position.get(pos)
        if mapped is not None:
            projected_mid_speakers.append(mapped)

    return storage_speaker, speaker_source, projected_mid_speakers


def _resolved_item_speaker(
    item: dict,
    *,
    side_prefix: Optional[str] = None,
) -> Optional[str]:
    if side_prefix:
        raw_speaker = item.get(f'{side_prefix}_speaker')
        if isinstance(raw_speaker, str) and raw_speaker:
            return raw_speaker
    raw_speaker = item.get('speaker')
    if isinstance(raw_speaker, str) and raw_speaker:
        return raw_speaker
    return None


def _strip_inherited_speaker_prefix(
    english: str,
    *,
    speaker_jp: Optional[str],
) -> str:
    if not english or not speaker_jp:
        return english
    speaker_en = SPEAKER_NAME_TABLE.get(speaker_jp, speaker_jp)
    prefix = speaker_en + '\n'
    if english.startswith(prefix):
        return english[len(prefix):]
    if english == speaker_en:
        return ""
    return english


def _select_writeback_base_text(
    text: str,
    body_text: Optional[str],
    *,
    storage_speaker: Optional[str],
    speaker_source: Optional[str],
    projected_mid_speakers: List[Dict[str, object]],
) -> str:
    if body_text is None:
        return text
    if storage_speaker or projected_mid_speakers or speaker_source == 'inherited':
        return body_text
    return text


def choose_translation_text(
    file_name: str,
    offset: Optional[int],
    english: str,
    is_scriptf: bool,
    *,
    japanese: Optional[str] = None,
) -> str:
    sanitized = sanitize_translation_text(english)
    if japanese:
        exact_memory = load_generic_exact_translation_memory()
        cached = exact_memory.get(japanese) or exact_memory.get(japanese.strip())
        if cached:
            return cached
    return sanitized


def lookup_fallback_translation_text(
    file_name: str,
    offset: Optional[int],
    is_scriptf: bool,
) -> str:
    return ""


def load_tbl(tbl_path: Path) -> Dict[str, bytes]:
    """加载TBL字符映射表"""
    char_map = {}
    with open(tbl_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.rstrip('\r\n')
            if not line or line.startswith('#') or '=' not in line:
                continue
            parts = line.split('=', 1)
            if len(parts) != 2:
                continue
            hex_code = parts[0].strip()
            chars = parts[1]
            if not hex_code:
                continue
            try:
                code_bytes = bytes.fromhex(hex_code)
                for char in chars:
                    if char not in char_map:
                        char_map[char] = code_bytes
            except ValueError:
                pass
    for char, code_bytes in ORIGINAL_GLYPH_BYTES.items():
        char_map.setdefault(char, code_bytes)
    return char_map


def half_to_full(text: str) -> str:
    """将半角英数字和符号转换为全角"""
    return ''.join(to_fullwidth_char(char) for char in text)


def normalize_char(char: str) -> str:
    """单字符半角转全角"""
    return half_to_full(char)


def tokenize_line(line: str) -> List[Tuple[str, object]]:
    """
    将一行文本分解为 token:
      ("ctrl", int_byte) 或 ("char", str_char)
    """
    tokens: List[Tuple[str, object]] = []
    i = 0
    while i < len(line):
        if line[i] == '<' and i + 3 < len(line) and line[i + 3] == '>':
            hex_part = line[i + 1:i + 3]
            if all(c in "0123456789abcdefABCDEF" for c in hex_part):
                tokens.append(("ctrl", int(hex_part, 16)))
                i += 4
                continue
        tokens.append(("char", line[i]))
        i += 1
    return tokens


def strip_leading_control_tags_from_first_line(text: str, control_byte_count: int) -> str:
    """Remove a fixed number of leading <XX> control tags from the first line."""
    if control_byte_count <= 0 or not text:
        return text

    lines = split_text_to_lines(text)
    if not lines:
        return text

    first = lines[0]
    i = 0
    removed = 0
    while removed < control_byte_count and i + 3 < len(first):
        if first[i] == '<' and first[i + 3] == '>':
            hex_part = first[i + 1:i + 3]
            if all(c in "0123456789abcdefABCDEF" for c in hex_part):
                i += 4
                removed += 1
                continue
        break

    if removed != control_byte_count:
        return text

    lines[0] = first[i:]
    return "\n".join(lines)


def split_text_to_lines(text: str) -> List[str]:
    """
    将文本按\n分割（尊重翻译者的换行）。
    前导/尾随空行也必须保留，因为它们用于显式留空某些 script span。
    """
    lines = []
    for line in sanitize_translation_text(text).split('\n'):
        line = line.rstrip('\r')
        # 保留空行
        lines.append(line)
    return lines


def resolve_storage_lines(
    text: str,
    part_lines: Optional[List[object]] = None,
) -> Tuple[Optional[List[str]], str]:
    """
    Resolve the actual per-span/per-entry storage lines.

    `english` is the translator-facing display text. When storage must target
    specific original parts, JSON may provide `part_lines`, one string per part.
    """
    if part_lines is None:
        return split_text_to_lines(text), ""

    if not isinstance(part_lines, list):
        return None, "part_lines必须是数组"

    lines: List[str] = []
    for idx, raw_line in enumerate(part_lines):
        if raw_line is None:
            lines.append("")
            continue
        line = sanitize_translation_text(str(raw_line))
        if '\n' in line:
            return None, f"part_lines[{idx}] 不能包含换行"
        lines.append(line)
    return lines, ""


def part_lines_match_parts(
    part_lines: Optional[List[object]],
    parts: Optional[List[dict]],
) -> bool:
    if not isinstance(part_lines, list):
        return False
    if not isinstance(parts, list) or not parts:
        return False
    return len(part_lines) == len(parts)


def normalize_part_line_map(
    part_line_map: object,
    parts: Optional[Sequence[dict]],
) -> Optional[List[int]]:
    if not isinstance(part_line_map, list):
        return None
    if not isinstance(parts, list) or not parts or len(part_line_map) != len(parts):
        return None

    normalized: List[int] = []
    for idx, raw_value in enumerate(part_line_map):
        if not isinstance(raw_value, int) or isinstance(raw_value, bool) or raw_value < 0:
            return None
        normalized.append(int(raw_value))

    if not normalized:
        return None
    max_index = max(normalized)
    if sorted(set(normalized)) != list(range(max_index + 1)):
        return None
    return normalized


def storage_line_count_for_parts(
    parts: Optional[Sequence[dict]],
    part_line_map: object = None,
) -> Optional[int]:
    normalized_map = normalize_part_line_map(part_line_map, parts)
    if normalized_map is not None:
        return max(normalized_map) + 1
    if isinstance(parts, list) and parts:
        return len(parts)
    return None


def part_lines_match_storage_layout(
    part_lines: Optional[List[object]],
    parts: Optional[List[dict]],
    part_line_map: object = None,
) -> bool:
    if not isinstance(part_lines, list):
        return False
    if not isinstance(parts, list) or not parts:
        return False
    expected_count = storage_line_count_for_parts(parts, part_line_map)
    if expected_count is None:
        return False
    return len(part_lines) in (expected_count, len(parts))


def select_storage_part_lines(
    item: dict,
    *,
    side_prefix: str | None,
    parts: Optional[List[dict]],
    part_line_map: object = None,
) -> Optional[List[object]]:
    if side_prefix:
        side_specific = item.get(f'{side_prefix}_part_lines')
        if part_lines_match_storage_layout(side_specific, parts, part_line_map):
            return side_specific
    generic = item.get('part_lines')
    if part_lines_match_storage_layout(generic, parts, part_line_map):
        return generic
    return None


def expand_mapped_part_lines_to_raw_parts(
    part_lines: Optional[List[object]],
    parts: Sequence[dict],
    part_line_map: object,
) -> Optional[List[object]]:
    if not isinstance(part_lines, list):
        return None
    if len(part_lines) == len(parts):
        return list(part_lines)

    normalized_map = normalize_part_line_map(part_line_map, parts)
    if normalized_map is None:
        return None

    expected_count = max(normalized_map) + 1
    if len(part_lines) != expected_count:
        return None

    return [part_lines[line_index] for line_index in normalized_map]


def build_eve_display_segment_map(
    parts: Sequence[dict],
    pages: Sequence[dict],
    part_line_map: object,
    storage_line_roles: object,
) -> Optional[List[int]]:
    normalized_map = normalize_part_line_map(part_line_map, parts)
    if normalized_map is None:
        return None
    if not isinstance(storage_line_roles, list) or not storage_line_roles:
        return None
    if max(normalized_map) >= len(storage_line_roles):
        return None

    roles: List[str] = []
    for raw_role in storage_line_roles:
        role = str(raw_role or '')
        if role not in ('speaker', 'text'):
            return None
        roles.append(role)

    if not isinstance(pages, list) or not pages:
        return None

    part_to_page: List[int] = [-1] * len(parts)
    for page_index, page in enumerate(pages):
        if not isinstance(page, dict):
            return None
        part_start = page.get('part_start')
        part_count = page.get('part_count')
        if (
            not isinstance(part_start, int)
            or isinstance(part_start, bool)
            or not isinstance(part_count, int)
            or isinstance(part_count, bool)
            or part_start < 0
            or part_count <= 0
            or part_start + part_count > len(parts)
        ):
            return None
        for part_idx in range(part_start, part_start + part_count):
            if part_to_page[part_idx] != -1:
                return None
            part_to_page[part_idx] = page_index

    if any(page_idx < 0 for page_idx in part_to_page):
        return None

    segment_map: List[int] = []
    current_segment = -1
    previous_line_index: Optional[int] = None
    previous_page_index: Optional[int] = None
    previous_role: Optional[str] = None

    for part_idx, line_index in enumerate(normalized_map):
        page_index = part_to_page[part_idx]
        role = roles[line_index]
        reuse_segment = False
        if previous_line_index is not None and line_index == previous_line_index:
            reuse_segment = True
        elif (
            previous_page_index is not None
            and page_index == previous_page_index
            and previous_role == 'text'
            and role == 'text'
        ):
            reuse_segment = True

        if not reuse_segment:
            current_segment += 1
        segment_map.append(current_segment)
        previous_line_index = line_index
        previous_page_index = page_index
        previous_role = role

    return segment_map if current_segment >= 0 else None


def extract_eve_body_lines(
    text: str,
    storage_jp_lines: object,
    storage_line_roles: object,
) -> Optional[List[str]]:
    if not isinstance(storage_jp_lines, list) or not isinstance(storage_line_roles, list):
        return None
    if not storage_jp_lines or len(storage_jp_lines) != len(storage_line_roles):
        return None

    expected_speakers: List[str] = []
    for jp_line, raw_role in zip(storage_jp_lines, storage_line_roles):
        role = str(raw_role or '')
        if role not in ('speaker', 'text'):
            return None
        if role == 'speaker':
            speaker_jp = str(jp_line or '')
            expected_speakers.append(SPEAKER_NAME_TABLE.get(speaker_jp, speaker_jp))

    display_lines = split_text_to_lines(text)
    if not expected_speakers:
        return display_lines

    body_lines: List[str] = []
    speaker_idx = 0
    for line in display_lines:
        stripped = line.strip(" \t\u3000")
        if speaker_idx < len(expected_speakers) and stripped == expected_speakers[speaker_idx]:
            speaker_idx += 1
            continue
        body_lines.append(line)
    return body_lines


def eve_page_boundary_cost(left_text: str, right_text: str) -> int:
    left = str(left_text or '').strip(" \t\u3000")
    right = str(right_text or '').strip(" \t\u3000")
    if not left or not right:
        return 0

    cost = 0
    left_char = normalize_char(left[-1])
    right_char = normalize_char(right[0])

    if left_char in RL_HARD_BREAK_AFTER:
        cost -= 20
    elif left_char in RL_SOFT_BREAK_AFTER:
        cost -= 8
    else:
        cost += 8

    if RL_CONTINUATION_START_RE.match(right):
        cost += 10
    if ORPHAN_TAIL_PARTICLE_RE.fullmatch(right):
        cost += 12
    if left_char in RL_BAD_LINE_END:
        cost += 8
    if right_char in RL_BAD_LINE_START:
        cost += 8
    if any(right.startswith(prefix) for prefix in RL_CONNECTOR_PREFIXES):
        cost += 4
    if any(right.startswith(prefix) for prefix in RL_BAD_TAIL_PREFIXES):
        cost += 8
    if any(right.startswith(prefix) for prefix in RL_BAD_NEXT_PREFIXES):
        cost += 6
    if len(left) <= 2:
        cost += 4
    return cost


def resolve_eve_page_layout_part_lines(
    text: str,
    parts: Sequence[dict],
    pages: Sequence[dict],
    part_line_map: object,
    storage_jp_lines: object,
    storage_line_roles: object,
) -> Optional[List[str]]:
    normalized_map = normalize_part_line_map(part_line_map, parts)
    if normalized_map is None:
        return None
    if not isinstance(storage_jp_lines, list) or not isinstance(storage_line_roles, list):
        return None
    if not storage_jp_lines or len(storage_jp_lines) != len(storage_line_roles):
        return None
    if max(normalized_map) >= len(storage_jp_lines):
        return None

    roles: List[str] = []
    for raw_role in storage_line_roles:
        role = str(raw_role or '')
        if role not in ('speaker', 'text'):
            return None
        roles.append(role)

    offset_counts = Counter(part.get('offset') for part in parts)
    phantom_indices: Set[int] = set()
    phantom_aliases: Dict[int, int] = {}

    def find_alias_index(part_index: int, part_offset: object) -> Optional[int]:
        candidates: List[int] = []
        fallback_candidates: List[int] = []
        for other_index, other_part in enumerate(parts):
            if other_index == part_index:
                continue
            if other_part.get('offset') != part_offset:
                continue
            other_raw = str(other_part.get('bytecode_raw') or '')
            other_kind = str(other_part.get('bytecode_kind') or '')
            if (
                other_raw.startswith('02')
                or other_raw.startswith('55')
                or other_raw.startswith('72')
                or other_raw.startswith('010200')
                or other_raw.startswith('015500')
                or other_raw.startswith('017200')
            ):
                candidates.append(other_index)
                continue
            if other_kind == 'text':
                fallback_candidates.append(other_index)
        if candidates:
            return candidates[0]
        if fallback_candidates:
            return fallback_candidates[0]
        return None

    for part_idx, part in enumerate(parts):
        part_off = part.get('offset')
        if offset_counts.get(part_off, 0) <= 1:
            continue
        bc_raw = str(part.get('bytecode_raw') or '')
        first_op = bc_raw[:2] if len(bc_raw) >= 2 else ''
        if first_op not in ('07', '08', '09'):
            continue
        alias_index = find_alias_index(part_idx, part_off)
        if alias_index is None:
            continue
        phantom_indices.add(part_idx)
        phantom_aliases[part_idx] = alias_index

    unit_raw_parts: List[List[int]] = []
    unit_line_indices: List[int] = []
    part_to_unit: List[int] = [-1] * len(parts)
    previous_line_index: Optional[int] = None
    current_unit = -1
    for part_idx, line_index in enumerate(normalized_map):
        if part_idx in phantom_indices:
            continue
        if previous_line_index is None or line_index != previous_line_index:
            current_unit += 1
            unit_raw_parts.append([])
            unit_line_indices.append(line_index)
        unit_raw_parts[current_unit].append(part_idx)
        part_to_unit[part_idx] = current_unit
        previous_line_index = line_index

    for phantom_index, alias_index in phantom_aliases.items():
        if not (0 <= alias_index < len(part_to_unit)):
            return None
        alias_unit = part_to_unit[alias_index]
        if alias_unit < 0:
            return None
        unit_raw_parts[alias_unit].append(phantom_index)
        part_to_unit[phantom_index] = alias_unit

    if any(unit_id < 0 for unit_id in part_to_unit):
        return None

    page_blocks: List[List[Dict[str, object]]] = []
    seen_units: Set[int] = set()
    for page in pages:
        if not isinstance(page, dict):
            return None
        part_start = page.get('part_start')
        part_count = page.get('part_count')
        if (
            not isinstance(part_start, int)
            or isinstance(part_start, bool)
            or not isinstance(part_count, int)
            or isinstance(part_count, bool)
            or part_start < 0
            or part_count <= 0
            or part_start + part_count > len(parts)
        ):
            return None

        page_unit_ids: List[int] = []
        for part_idx in range(part_start, part_start + part_count):
            if part_idx in phantom_indices:
                continue
            unit_id = part_to_unit[part_idx]
            if not page_unit_ids or page_unit_ids[-1] != unit_id:
                page_unit_ids.append(unit_id)

        blocks: List[Dict[str, object]] = []
        unit_cursor = 0
        while unit_cursor < len(page_unit_ids):
            unit_id = page_unit_ids[unit_cursor]
            if unit_id in seen_units:
                unit_cursor += 1
                continue

            line_index = unit_line_indices[unit_id]
            role = roles[line_index]
            if role == 'speaker':
                blocks.append({'kind': 'speaker', 'units': [unit_id]})
                seen_units.add(unit_id)
                unit_cursor += 1
                continue

            text_units = [unit_id]
            seen_units.add(unit_id)
            unit_cursor += 1
            while unit_cursor < len(page_unit_ids):
                next_unit = page_unit_ids[unit_cursor]
                if next_unit in seen_units:
                    unit_cursor += 1
                    continue
                next_line_index = unit_line_indices[next_unit]
                if roles[next_line_index] != 'text':
                    break
                text_units.append(next_unit)
                seen_units.add(next_unit)
                unit_cursor += 1
            blocks.append({'kind': 'text', 'units': text_units})

        page_blocks.append(blocks)

    visible_lines = extract_eve_body_lines(text, storage_jp_lines, storage_line_roles)
    if visible_lines is None:
        return None
    page_min_counts: List[int] = []
    page_max_counts: List[int] = []
    for blocks in page_blocks:
        min_count = 0
        max_count = 0
        for block in blocks:
            units = block.get('units') or []
            if block.get('kind') == 'speaker':
                continue
            unit_count = len(units)
            if unit_count <= 0:
                return None
            max_count += unit_count
        page_min_counts.append(min_count)
        page_max_counts.append(max_count)

    def score_solution(assignments: Sequence[Optional[str]]) -> Tuple[int, Tuple[int, ...]]:
        page_body_counts: List[int] = []
        prev_last_text: Optional[str] = None
        cost = 0

        for blocks in page_blocks:
            page_body_lines: List[str] = []
            for block in blocks:
                if block.get('kind') != 'text':
                    continue
                for unit_id in [int(unit) for unit in block.get('units') or []]:
                    rendered = str(assignments[unit_id] or '').strip(" \t\u3000")
                    if rendered:
                        page_body_lines.append(rendered)

            page_body_counts.append(len(page_body_lines))
            if page_body_lines:
                if prev_last_text is not None:
                    cost += eve_page_boundary_cost(prev_last_text, page_body_lines[0])
                prev_last_text = page_body_lines[-1]

        tie_break = tuple(-count for count in page_body_counts)
        return cost, tie_break

    def search_with_page_min_counts(
        current_page_min_counts: Sequence[int],
    ) -> Optional[List[Optional[str]]]:
        suffix_min = [0] * (len(page_blocks) + 1)
        suffix_max = [0] * (len(page_blocks) + 1)
        for page_idx in range(len(page_blocks) - 1, -1, -1):
            suffix_min[page_idx] = suffix_min[page_idx + 1] + int(current_page_min_counts[page_idx])
            suffix_max[page_idx] = suffix_max[page_idx + 1] + page_max_counts[page_idx]

        unit_assignments: List[Optional[str]] = [None] * len(unit_raw_parts)
        best_solution: Optional[List[Optional[str]]] = None
        best_score: Optional[Tuple[int, Tuple[int, ...]]] = None

        def search_page(page_idx: int, line_pos: int) -> None:
            nonlocal best_solution, best_score
            remaining = len(visible_lines) - line_pos
            if remaining < suffix_min[page_idx] or remaining > suffix_max[page_idx]:
                return
            if page_idx >= len(page_blocks):
                if line_pos == len(visible_lines):
                    candidate = list(unit_assignments)
                    candidate_score = score_solution(candidate)
                    if best_score is None or candidate_score < best_score:
                        best_solution = candidate
                        best_score = candidate_score
                return

            blocks = page_blocks[page_idx]

            def search_block(block_idx: int, current_pos: int, page_taken: int) -> None:
                if block_idx >= len(blocks):
                    if page_taken < int(current_page_min_counts[page_idx]):
                        return
                    search_page(page_idx + 1, current_pos)
                    return

                remaining_in_blocks_max = 0
                for next_block in blocks[block_idx + 1:]:
                    units = next_block.get('units') or []
                    if next_block.get('kind') == 'speaker':
                        continue
                    remaining_in_blocks_max += len(units)

                block = blocks[block_idx]
                units = [int(unit) for unit in block.get('units') or []]
                kind = str(block.get('kind') or '')

                if kind == 'speaker':
                    previous_values = [unit_assignments[unit_id] for unit_id in units]
                    for unit_id in units:
                        line_index = unit_line_indices[unit_id]
                        unit_assignments[unit_id] = SPEAKER_NAME_TABLE.get(
                            str(storage_jp_lines[line_index] or ''),
                            str(storage_jp_lines[line_index] or ''),
                        )
                    remaining_body = len(visible_lines) - current_pos
                    if (
                        remaining_body >= max(0, int(current_page_min_counts[page_idx]) - page_taken) + suffix_min[page_idx + 1]
                        and remaining_body <= remaining_in_blocks_max + suffix_max[page_idx + 1]
                    ):
                        search_block(block_idx + 1, current_pos, page_taken)
                    for unit_id, previous_value in zip(units, previous_values):
                        unit_assignments[unit_id] = previous_value
                    return

                unit_count = len(units)
                if unit_count <= 0:
                    return
                min_take = max(0, int(current_page_min_counts[page_idx]) - page_taken)
                if min_take > unit_count:
                    min_take = unit_count
                for take_count in range(min_take, unit_count + 1):
                    end_pos = current_pos + take_count
                    if end_pos > len(visible_lines):
                        break
                    next_remaining = len(visible_lines) - end_pos
                    next_page_taken = page_taken + take_count
                    if (
                        next_remaining < max(0, int(current_page_min_counts[page_idx]) - next_page_taken) + suffix_min[page_idx + 1]
                        or next_remaining > remaining_in_blocks_max + suffix_max[page_idx + 1]
                    ):
                        continue

                    previous_values = [unit_assignments[unit_id] for unit_id in units]
                    for idx, unit_id in enumerate(units):
                        unit_assignments[unit_id] = visible_lines[current_pos + idx] if idx < take_count else ""
                    search_block(block_idx + 1, end_pos, next_page_taken)
                    for unit_id, previous_value in zip(units, previous_values):
                        unit_assignments[unit_id] = previous_value

            search_block(0, line_pos, 0)

        search_page(0, 0)
        return best_solution

    preferred_page_min_counts = [
        1 if max_count > 0 else 0
        for max_count in page_max_counts
    ]
    resolved_units = None
    if len(visible_lines) >= sum(preferred_page_min_counts):
        resolved_units = search_with_page_min_counts(preferred_page_min_counts)
    if resolved_units is None:
        resolved_units = search_with_page_min_counts(page_min_counts)
    if resolved_units is None:
        return None

    raw_part_lines = ["" for _ in range(len(parts))]
    for unit_id, part_indices in enumerate(unit_raw_parts):
        line = resolved_units[unit_id]
        if line is None:
            return None
        for part_idx in part_indices:
            raw_part_lines[part_idx] = line
    return raw_part_lines


def build_eve_role_aligned_part_lines(
    text: str,
    storage_jp_lines: object,
    storage_line_roles: object,
) -> Optional[List[str]]:
    if not isinstance(storage_jp_lines, list) or not isinstance(storage_line_roles, list):
        return None
    if not storage_jp_lines or len(storage_jp_lines) != len(storage_line_roles):
        return None

    roles: List[str] = []
    for raw_role in storage_line_roles:
        role = str(raw_role or '')
        if role not in ('speaker', 'text'):
            return None
        roles.append(role)

    visible_lines = split_text_to_lines(text)
    if len(visible_lines) == len(roles):
        return visible_lines

    text_role_count = sum(1 for role in roles if role != 'speaker')
    if len(visible_lines) != text_role_count:
        return None

    rebuilt_lines: List[str] = []
    text_index = 0
    for jp_line, role in zip(storage_jp_lines, roles):
        if role == 'speaker':
            speaker_jp = str(jp_line or '')
            rebuilt_lines.append(SPEAKER_NAME_TABLE.get(speaker_jp, speaker_jp))
            continue
        rebuilt_lines.append(visible_lines[text_index])
        text_index += 1

    if text_index != len(visible_lines):
        return None
    return rebuilt_lines


def build_mgp_part_segments(
    parts: Sequence[dict],
    pages: Sequence[dict],
) -> Optional[List[List[int]]]:
    if not isinstance(parts, list) or not parts:
        return None

    if not isinstance(pages, list) or not pages:
        return [[idx] for idx in range(len(parts))]

    segments: List[List[int]] = []
    for page in pages:
        if not isinstance(page, dict):
            return None
        part_start = page.get('part_start')
        part_count = page.get('part_count')
        if (
            not isinstance(part_start, int)
            or isinstance(part_start, bool)
            or not isinstance(part_count, int)
            or isinstance(part_count, bool)
            or part_start < 0
            or part_count <= 0
            or part_start + part_count > len(parts)
        ):
            return None

        page_end = part_start + part_count
        idx = part_start
        while idx < page_end:
            if _part_uses_speaker_slot(parts[idx]):
                segments.append([idx])
                idx += 1
                continue

            segment = [idx]
            idx += 1
            while idx < page_end and not _part_uses_speaker_slot(parts[idx]):
                segment.append(idx)
                idx += 1
            segments.append(segment)

    covered = [part_idx for segment in segments for part_idx in segment]
    if covered != list(range(len(parts))):
        return None
    return segments


def expand_segment_part_lines_to_raw_parts(
    part_lines: Optional[List[object]],
    parts: Sequence[dict],
    pages: Sequence[dict],
) -> Optional[List[object]]:
    if not isinstance(part_lines, list):
        return None
    if len(part_lines) == len(parts):
        return list(part_lines)

    segments = build_mgp_part_segments(parts, pages)
    if not segments or len(part_lines) != len(segments):
        return None

    expanded: List[object] = ["" for _ in range(len(parts))]
    for raw_line, segment in zip(part_lines, segments):
        if not segment:
            return None
        expanded[segment[0]] = raw_line
        for part_idx in segment[1:]:
            expanded[part_idx] = ""
    return expanded


def build_page_used_part_counts(
    lines_tokens: List[List[Tuple[str, object]]],
    pages: Sequence[dict],
) -> Optional[List[int]]:
    if not isinstance(pages, list) or not pages:
        return None

    counts: List[int] = []
    for page in pages:
        if not isinstance(page, dict):
            return None
        part_start = page.get('part_start')
        part_count = page.get('part_count')
        if (
            not isinstance(part_start, int)
            or isinstance(part_start, bool)
            or not isinstance(part_count, int)
            or isinstance(part_count, bool)
            or part_start < 0
            or part_count <= 0
            or part_start + part_count > len(lines_tokens)
        ):
            return None
        page_lines = lines_tokens[part_start:part_start + part_count]
        used_count = 0
        for idx in range(len(page_lines) - 1, -1, -1):
            rendered = stringify_tokens(page_lines[idx], normalize_visible=False).strip(" \t\u3000")
            if rendered:
                used_count = idx + 1
                break
        counts.append(used_count)
    return counts


def build_page_part_visibility(
    parts: Sequence[dict],
    pages: Sequence[dict],
    used_page_part_counts: Sequence[int],
) -> Optional[List[bool]]:
    if not isinstance(pages, list) or not pages:
        return None
    if len(used_page_part_counts) != len(pages):
        return None

    visible = [False] * len(parts)
    for page_idx, page in enumerate(pages):
        if not isinstance(page, dict):
            return None
        part_start = page.get('part_start')
        part_count = page.get('part_count')
        if (
            not isinstance(part_start, int)
            or isinstance(part_start, bool)
            or not isinstance(part_count, int)
            or isinstance(part_count, bool)
            or part_start < 0
            or part_count <= 0
            or part_start + part_count > len(parts)
        ):
            return None
        used_count = int(used_page_part_counts[page_idx])
        if used_count < 0 or used_count > part_count:
            return None
        for part_idx in range(part_start, part_start + used_count):
            visible[part_idx] = True
    return visible


RL_INLINE_CTRL_RE = re.compile(r'<[0-9A-Fa-f]{2}>')


def normalize_rl_alignment_text(text: str) -> str:
    text = RL_INLINE_CTRL_RE.sub('', text or "")
    return text.replace('　', '').strip()


def decode_cp932_slot_text(slot_bytes: bytes) -> str:
    raw = slot_bytes.split(b'\x00', 1)[0]
    return raw.decode('cp932', errors='replace').strip('　').strip()


def normalize_mgp_local_text_compare(text: str) -> str:
    normalized = (text or "").replace('〜', '～')
    return normalized.strip('　').strip()


def allow_opaque_mgp_raw_match(
    raw_part: Optional[bytes],
    local_idx: Optional[int],
    raw_to_local_indices: Dict[bytes, List[int]],
    local_idx_to_text: Dict[int, str],
) -> bool:
    if raw_part is None or local_idx is None or not raw_part.startswith(b'\xff'):
        return False
    if local_idx not in raw_to_local_indices.get(raw_part, []):
        return False
    return local_idx_to_text.get(local_idx, "") == ""


def find_mgp_local_index_sequence(
    expected_lines: List[str],
    local_texts: List[Dict[str, object]],
    anchor_offset: int,
) -> List[int]:
    matches = find_mgp_local_index_sequence_matches(expected_lines, local_texts, anchor_offset)
    if not matches:
        return []
    return matches[0][2]


def find_mgp_local_index_sequence_matches(
    expected_lines: List[str],
    local_texts: List[Dict[str, object]],
    anchor_offset: int,
) -> List[Tuple[int, int, List[int]]]:
    normalized_expected = [normalize_mgp_local_text_compare(line) for line in expected_lines if line is not None]
    if not normalized_expected:
        return []

    ordered = [
        (
            int(local_text["local_idx"]),
            int(local_text["offset"]),
            normalize_mgp_local_text_compare(str(local_text.get("decoded_text") or "")),
        )
        for local_text in local_texts
    ]

    matches: List[Tuple[int, int, List[int]]] = []
    for start_pos, (_, start_offset, start_text) in enumerate(ordered):
        if start_text != normalized_expected[0]:
            continue
        seq = [ordered[start_pos][0]]
        pos = start_pos + 1
        gap_cost = 0
        ok = True
        for expected in normalized_expected[1:]:
            found = False
            while pos < len(ordered):
                local_idx, _, local_text = ordered[pos]
                if local_text == expected:
                    seq.append(local_idx)
                    found = True
                    pos += 1
                    break
                gap_cost += 1
                pos += 1
            if not found:
                ok = False
                break
        if ok:
            score = abs(start_offset - anchor_offset) + gap_cost
            matches.append((score, start_offset, seq))

    if not matches:
        return []

    matches.sort(key=lambda item: (item[0], item[1], item[2]))
    return matches


def lookup_rl_exact_slot_translation(jp_text: str) -> str:
    return load_rl_exact_translation_memory().get(jp_text.strip(), "")


def encode_rl_exact_slot_text(text: str, char_map: Dict[str, bytes]) -> bytes:
    tokens = tokenize_line(text)
    return encode_tokens(tokens, char_map)


def apply_translation_rl_entry_reflow(
    data: bytearray,
    backup_data: bytes,
    offset: int,
    length: int,
    english: str,
    char_map: Dict[str, bytes],
    original_text: str = "",
    parts: Optional[List[dict]] = None,
    part_lines: Optional[List[object]] = None,
) -> Tuple[bool, str]:
    """
    RL fallback: preserve the logical Chinese lines, but allow one line to span
    multiple original spans inside the same entry.

    This is for entries like:
      バラキ「<FF><02>、秋葉原にある
    where the extractor stored one logical line, but the binary stores it across
    multiple short spans.
    """
    if english == original_text:
        return True, ""

    raw_region = backup_data[offset:offset + length]
    region = bytearray(raw_region)
    spans = build_text_spans(offset, length, parts, backup_data)
    if not spans:
        return False, "无文本槽位"
    if not parts and 0xFF in raw_region and spans_contain_ff(raw_region, spans):
        return False, "复杂条目: 缺少parts"

    lines, line_error = resolve_storage_lines(english, part_lines)
    if lines is None:
        return False, line_error

    lines_tokens = [tokenize_line(line) for line in lines]
    lines_tokens = merge_original_control_tokens(original_text, lines_tokens)
    lines_tokens = compact_orphan_tail_lines(lines_tokens, RL_STREAM_LINE_WIDTH)
    lines_tokens = compact_rl_stream_lines(lines_tokens, RL_STREAM_LINE_WIDTH)
    success, wrapped_lines, error = reflow_rl_lines_across_spans(spans, lines_tokens, char_map)
    if not success:
        return False, error

    clear_spans(region, spans)
    for idx, tokens in enumerate(wrapped_lines):
        if not tokens:
            continue
        span_start, span_end = spans[idx]
        try:
            encoded = encode_tokens(tokens, char_map)
        except KeyError as exc:
            return False, f"缺失字符: {exc.args[0]}"
        if len(encoded) > (span_end - span_start):
            return False, "空间不足: RL行过长"
        region[span_start:span_start + len(encoded)] = encoded

    if region.count(0xFF) != raw_region.count(0xFF):
        return False, "控制码数量变化"

    data[offset:offset + length] = bytes(region)
    return True, ""


def apply_translation_rl_region_pack(
    data: bytearray,
    backup_data: bytes,
    offset: int,
    length: int,
    english: str,
    char_map: Dict[str, bytes],
    original_text: str = "",
    part_lines: Optional[List[object]] = None,
) -> Tuple[bool, str]:
    """
    RL uses sequential NUL-terminated visible strings inside an entry region.
    Writing each original span separately creates fake extra separators and
    garbage tail lines like "呢。". Pack the translated lines as one compact
    string pool inside the whole entry region instead.
    """
    if english == original_text:
        return True, ""

    raw_region = backup_data[offset:offset + length]
    visible_ctrl_count = sum(
        1
        for line in original_text.split('\n')
        for kind, _ in tokenize_line(line)
        if kind == "ctrl"
    )
    if raw_region.count(0xFF) > visible_ctrl_count:
        return False, "复杂条目: RL区域含隐藏控制码"

    lines, line_error = resolve_storage_lines(english, part_lines)
    if lines is None:
        return False, line_error

    lines_tokens = [tokenize_line(line) for line in lines]
    lines_tokens = merge_original_control_tokens(original_text, lines_tokens)
    lines_tokens = compact_orphan_tail_lines(lines_tokens, RL_STREAM_LINE_WIDTH)
    lines_tokens = compact_rl_stream_lines(lines_tokens, RL_STREAM_LINE_WIDTH)
    success, wrapped_lines, error = rewrap_rl_lines_to_width(lines_tokens, RL_STREAM_LINE_WIDTH)
    if not success:
        return False, error

    encoded_lines: List[bytes] = []
    total_size = 0
    for idx, tokens in enumerate(wrapped_lines):
        try:
            encoded = encode_tokens(tokens, char_map)
        except KeyError as exc:
            return False, f"缺失字符: {exc.args[0]}"
        encoded_lines.append(encoded)
        total_size += len(encoded)
        if idx < len(wrapped_lines) - 1:
            total_size += 1

    if encoded_lines and total_size > length:
        return False, "空间不足: RL区域总长度不足"

    region = bytearray(b"\x00" * length)
    cursor = 0
    for idx, encoded in enumerate(encoded_lines):
        end = cursor + len(encoded)
        region[cursor:end] = encoded
        cursor = end
        if idx < len(encoded_lines) - 1:
            cursor += 1

    if region.count(0xFF) != raw_region.count(0xFF):
        return False, "控制码数量变化"

    data[offset:offset + length] = bytes(region)
    return True, ""


def patch_rl_exact_untranslated_slots(
    data: bytearray,
    backup_data: bytes,
    entries: Sequence[dict],
    char_map: Dict[str, bytes],
) -> int:
    """
    Some RL visible slots were never extracted into JSON at all. If a span is
    still byte-for-byte original after normal write-back, patch it from exact
    JP->CN memory instead of leaving Japanese on screen.
    """
    patched = 0
    original_decode_map = resolve_original_decode_map(char_map)
    seen: Set[Tuple[int, int]] = set()
    for slot_start, slot_end, is_control_only in parse_region_slots(backup_data):
        if is_control_only:
            continue
        key = (slot_start, slot_end)
        if key in seen:
            continue
        seen.add(key)

        raw_slot = backup_data[slot_start:slot_end]
        current_slot = bytes(data[slot_start:slot_end])
        if current_slot != raw_slot:
            continue
        jp_text = decode_entry_bytes(raw_slot, original_decode_map).strip('　').strip()
        if not jp_text:
            continue

        cn_text = lookup_rl_exact_slot_translation(jp_text)
        if not cn_text:
            continue

        try:
            encoded = encode_rl_exact_slot_text(cn_text, char_map)
        except KeyError:
            continue
        if len(encoded) > (slot_end - slot_start):
            continue

        patched_slot = b'\x00' * (slot_end - slot_start)
        patched_slot = bytearray(patched_slot)
        patched_slot[:len(encoded)] = encoded
        patched_slot = bytes(patched_slot)
        data[slot_start:slot_end] = patched_slot
        patched += 1
    return patched


def patch_rl_prefix_preserved_slots(
    data: bytearray,
    backup_data: bytes,
    char_map: Dict[str, bytes],
) -> int:
    patched = 0
    slot_map = {
        slot_start: (slot_end, is_control_only)
        for slot_start, slot_end, is_control_only in parse_region_slots(backup_data)
    }

    for slot_start, visible_text in RL_PREFIX_PRESERVED_SLOT_OVERRIDES.items():
        slot_info = slot_map.get(slot_start)
        if slot_info is None:
            continue
        slot_end, is_control_only = slot_info
        if is_control_only:
            continue

        raw_slot = backup_data[slot_start:slot_end]
        prefix_len = 0
        while prefix_len < len(raw_slot) and raw_slot[prefix_len] < 0x80:
            prefix_len += 1
        if prefix_len >= len(raw_slot):
            continue

        try:
            encoded_suffix = encode_writeback_text(visible_text, char_map)
        except KeyError:
            continue

        if prefix_len + len(encoded_suffix) > (slot_end - slot_start):
            continue

        patched_slot = bytearray(b'\x00' * (slot_end - slot_start))
        patched_slot[:prefix_len] = raw_slot[:prefix_len]
        patched_slot[prefix_len:prefix_len + len(encoded_suffix)] = encoded_suffix
        patched_slot = bytes(patched_slot)
        if bytes(data[slot_start:slot_end]) == patched_slot:
            continue
        data[slot_start:slot_end] = patched_slot
        patched += 1

    return patched


def rl_visible_text(text: str) -> str:
    return RL_INLINE_CTRL_RE.sub('', text or '').replace('　', '').strip()


def should_merge_rl_dialogue_lines(prev: str, current: str) -> bool:
    prev_vis = rl_visible_text(prev)
    cur_vis = rl_visible_text(current)
    if not prev_vis or not cur_vis:
        return False
    if len(prev_vis) + len(cur_vis) > RL_STREAM_LINE_WIDTH:
        return False
    if cur_vis in RL_DIALOGUE_BREAK_LINES:
        return False
    if prev_vis in RL_DIALOGUE_BREAK_LINES:
        return False
    if any(cur_vis.startswith(prefix) for prefix in SPEAKER_PREFIXES):
        return False
    if prev_vis.endswith(('，', '、', '：', '；', '（', '「', '『', '《')):
        return True
    if len(cur_vis) <= 2 and cur_vis[-1] in '。！？?!…」』）】':
        return True
    if prev_vis[-1] not in '。！？?!…」』）】':
        return True
    return False


def compact_rl_dialogue_group_lines(lines: List[str]) -> List[str]:
    compacted: List[str] = []
    for raw_line in lines:
        line = sanitize_translation_text(raw_line)
        if not line:
            continue
        if compacted and should_merge_rl_dialogue_lines(compacted[-1], line):
            compacted[-1] += line
        else:
            compacted.append(line)
    return compacted


def build_rl_dialogue_group(
    group: List[Tuple[int, dict]],
) -> Tuple[int, int, List[str]]:
    start = group[0][0]
    end = group[-1][0] + int(group[-1][1].get('length') or 0)
    lines: List[str] = []
    for _, trans_info in group:
        english = sanitize_translation_text(trans_info.get('english') or "")
        chosen = english
        lines.extend(part for part in chosen.split('\n') if sanitize_translation_text(part))
    return start, end, compact_rl_dialogue_group_lines(lines)


def rl_entry_is_dialogue_candidate(trans_info: dict) -> bool:
    text = str(trans_info.get('text') or "")
    english = sanitize_translation_text(trans_info.get('english') or "")
    chosen = english
    if not chosen:
        return False
    if RL_INLINE_CTRL_RE.search(text) or RL_INLINE_CTRL_RE.search(chosen):
        return False
    lines = [rl_visible_text(part) for part in chosen.split('\n') if rl_visible_text(part)]
    if not lines:
        return False
    if any(line in RL_DIALOGUE_BREAK_LINES for line in lines):
        return False
    return True


def repack_rl_dialogue_runs(
    data: bytearray,
    backup_data: bytes,
    offset_map: Dict[int, dict],
    char_map: Dict[str, bytes],
) -> int:
    items = [(offset, info) for offset, info in sorted(offset_map.items()) if rl_entry_is_dialogue_candidate(info)]
    patched = 0
    idx = 0

    while idx < len(items):
        group = [items[idx]]
        next_idx = idx + 1
        expected_next = items[idx][0] + int(items[idx][1].get('length') or 0)
        while next_idx < len(items) and items[next_idx][0] == expected_next:
            group.append(items[next_idx])
            expected_next = items[next_idx][0] + int(items[next_idx][1].get('length') or 0)
            next_idx += 1

        idx = next_idx
        if len(group) < 2:
            continue

        start, end, lines = build_rl_dialogue_group(group)
        if not lines:
            continue

        encoded_lines: List[bytes] = []
        total_size = 0
        for line in lines:
            try:
                encoded = encode_writeback_text(line, char_map)
            except KeyError:
                encoded_lines = []
                break
            encoded_lines.append(encoded)
            total_size += len(encoded) + 1
        if not encoded_lines:
            continue

        region_len = end - start
        if total_size > region_len:
            continue

        region = bytearray(b'\x00' * region_len)
        cursor = 0
        for encoded in encoded_lines:
            region[cursor:cursor + len(encoded)] = encoded
            cursor += len(encoded) + 1

        raw_region = backup_data[start:end]
        if region.count(0xFF) != raw_region.count(0xFF):
            continue
        if bytes(data[start:end]) == bytes(region):
            continue
        data[start:end] = bytes(region)
        patched += 1

    return patched


def merge_original_control_tokens(
    original_text: str,
    translated_lines_tokens: List[List[Tuple[str, object]]],
) -> List[List[Tuple[str, object]]]:
    """
    Re-inject visible control tokens from the extracted original text.

    Translators routinely drop <FF><XX> markers because they are not natural text.
    For write-back, those markers must survive. We keep translated control tokens if
    they already exist; otherwise we restore the original controls at roughly the
    same visible-character boundaries within each line.
    """
    original_lines = original_text.split('\n') if original_text else []
    original_control_values = [
        value
        for line in original_lines
        for kind, value in tokenize_line(line)
        if kind == "ctrl"
    ]
    translated_control_values = [
        value
        for line_tokens in translated_lines_tokens
        for kind, value in line_tokens
        if kind == "ctrl"
    ]
    if translated_control_values == original_control_values:
        return translated_lines_tokens

    stripped_translated_lines_tokens: List[List[Tuple[str, object]]] = [
        [token for token in line_tokens if token[0] != "ctrl"]
        for line_tokens in translated_lines_tokens
    ]

    merged: List[List[Tuple[str, object]]] = []

    for line_idx, translated_tokens in enumerate(stripped_translated_lines_tokens):
        if line_idx >= len(original_lines):
            merged.append(translated_tokens)
            continue

        original_tokens = tokenize_line(original_lines[line_idx])
        control_points: List[Tuple[int, Tuple[str, object]]] = []
        visible_count = 0
        for token in original_tokens:
            if token[0] == "ctrl":
                control_points.append((visible_count, token))
            else:
                visible_count += 1

        rebuilt: List[Tuple[str, object]] = []
        visible_count = 0
        control_idx = 0

        while control_idx < len(control_points) and control_points[control_idx][0] == 0:
            rebuilt.append(control_points[control_idx][1])
            control_idx += 1

        for token in translated_tokens:
            while control_idx < len(control_points) and control_points[control_idx][0] == visible_count:
                rebuilt.append(control_points[control_idx][1])
                control_idx += 1

            rebuilt.append(token)
            if token[0] != "ctrl":
                visible_count += 1

        while control_idx < len(control_points):
            rebuilt.append(control_points[control_idx][1])
            control_idx += 1

        merged.append(rebuilt)

    if len(stripped_translated_lines_tokens) < len(original_lines):
        trailing_controls: List[Tuple[str, object]] = []
        for original_line in original_lines[len(stripped_translated_lines_tokens):]:
            for token in tokenize_line(original_line):
                if token[0] == "ctrl":
                    trailing_controls.append(token)
        if trailing_controls:
            if merged:
                merged[-1].extend(trailing_controls)
            else:
                merged.append(trailing_controls)

    return merged


def build_decode_map(char_map: Dict[str, bytes]) -> Dict[bytes, str]:
    """Build a best-effort reverse map for decoding original SJIS entries."""
    decode_map: Dict[bytes, str] = {}
    for char, code_bytes in char_map.items():
        if len(code_bytes) == 2:
            decode_map.setdefault(code_bytes, char)
    for char, code_bytes in ORIGINAL_GLYPH_BYTES.items():
        decode_map.setdefault(code_bytes, char)
    return decode_map


def load_binary_decode_map(tbl_path: Path) -> Dict[bytes, str]:
    """Load the original binary sysfont.tbl as a decode-only map."""
    data = tbl_path.read_bytes()
    if len(data) < 4:
        return {}

    offset2 = struct.unpack('<I', data[:4])[0]
    decode_map: Dict[bytes, str] = {}

    i = 4
    while i + 1 < min(offset2, len(data)):
        pair = data[i:i + 2]
        if pair != b'\x00\x00':
            try:
                decode_map.setdefault(pair, pair.decode('cp932'))
            except Exception:
                pass
        i += 2

    i = offset2 + 8
    while i + 1 < len(data):
        pair = data[i:i + 2]
        if pair != b'\x00\x00':
            try:
                decode_map.setdefault(pair, pair.decode('cp932'))
            except Exception:
                pass
        i += 2

    for char, code_bytes in ORIGINAL_GLYPH_BYTES.items():
        decode_map.setdefault(code_bytes, char)
    return decode_map


def resolve_original_decode_map(char_map: Dict[str, bytes]) -> Dict[bytes, str]:
    """Prefer the original binary sysfont decode map; fall back to the write-back table."""
    for candidate in ORIGINAL_BINARY_TBL_CANDIDATES:
        if candidate.exists():
            decode_map = load_binary_decode_map(candidate)
            if decode_map:
                return decode_map
    return build_decode_map(char_map)


def decode_entry_bytes(entry_bytes: bytes, decode_map: Dict[bytes, str]) -> str:
    """Decode one null-terminated script entry to the extractor text form."""
    result: List[str] = []
    i = 0
    while i < len(entry_bytes):
        b1 = entry_bytes[i]
        if b1 == 0x00:
            break
        if b1 == 0xFF:
            if i + 1 < len(entry_bytes):
                result.append(f"<FF><{entry_bytes[i + 1]:02X}>")
                i += 2
            else:
                result.append("<FF>")
                i += 1
            continue
        if (0x81 <= b1 <= 0x9F) or (0xE0 <= b1 <= 0xFC):
            if i + 1 < len(entry_bytes):
                pair = entry_bytes[i:i + 2]
                char = decode_map.get(pair)
                if char is None:
                    try:
                        char = pair.decode('cp932')
                    except Exception:
                        char = f'[{pair.hex().upper()}]'
                result.append(char)
                i += 2
                continue
        if 0x20 <= b1 <= 0x7E:
            result.append(chr(b1))
            i += 1
            continue
        if b1 == 0x0A:
            result.append('\n')
            i += 1
            continue
        if b1 == 0x0D:
            i += 1
            continue
        result.append(f"<{b1:02X}>")
        i += 1
    return ''.join(result)


def strip_matching_boundary_text(text: str, prefix: str, suffix: str) -> str:
    """Remove exact extracted wrapper text that sits outside MGS sequential entries."""
    out = text
    if prefix and out.startswith(prefix):
        out = out[len(prefix):]
        out = out.lstrip('\n')
    if suffix and out.endswith(suffix):
        out = out[:-len(suffix)]
        out = out.rstrip('\n')
    return out


def get_mgs_entry_context(
    backup_data: bytes,
    offset: int,
    orig_length: int,
    indices: Sequence[int],
    layout: Dict[str, object],
    decode_map: Dict[bytes, str],
) -> Tuple[List[str], str, str]:
    """Return entry-owned lines plus wrapper text sitting outside sequential entries."""
    entries = layout['entries']  # type: ignore[assignment]
    entry_lines = [
        decode_entry_bytes(backup_data[entries[idx]['offset']:entries[idx]['end']], decode_map)
        for idx in indices
    ]
    prefix = ""
    suffix = ""
    if indices == sorted(indices):
        first_entry = entries[indices[0]]
        last_entry = entries[indices[-1]]
        covered_start = first_entry['offset']
        covered_end = last_entry['end']
        logical_end = offset + orig_length
        if offset < covered_start:
            prefix = decode_entry_bytes(backup_data[offset:covered_start], decode_map)
        if covered_end < logical_end:
            suffix = decode_entry_bytes(backup_data[covered_end:logical_end], decode_map)
    return entry_lines, prefix, suffix


def normalize_mgs_candidate_lines(
    orig_text: str,
    candidate_lines: List[str],
    entry_orig_lines: Sequence[str],
) -> List[str]:
    """
    Normalize candidate lines against extractor-visible MGS lines.

    The extractor can expose one real entry as multiple visual lines around
    embedded control bytes (for example `お礼に<FF>\nを` where the underlying
    entry is actually `お礼に<FF><0A>を`). Preserve those opcode lines and fold
    the candidate back to the real entry count before reflow.
    """
    orig_lines = orig_text.split('\n') if orig_text else []
    normalized = candidate_lines[:]

    def _merge_orig_group(lines: Sequence[str]) -> str:
        merged = ""
        prev = ""
        for line in lines:
            if merged and prev.strip().endswith('<FF>'):
                merged += '<0A>'
            merged += line
            prev = line
        return merged

    def _derive_group_sizes(
        source_lines: Sequence[str],
        target_lines: Sequence[str],
    ) -> Optional[List[int]]:
        if not source_lines or not target_lines:
            return None
        sizes: List[int] = []
        pos = 0
        for target in target_lines:
            matched = False
            for end in range(pos + 1, len(source_lines) + 1):
                merged = _merge_orig_group(source_lines[pos:end])
                if merged == target:
                    sizes.append(end - pos)
                    pos = end
                    matched = True
                    break
            if not matched:
                return None
        if pos != len(source_lines):
            return None
        return sizes

    def _apply_group_sizes(lines: Sequence[str], sizes: Sequence[int]) -> List[str]:
        grouped: List[str] = []
        pos = 0
        for size in sizes:
            grouped.append(''.join(lines[pos:pos + size]))
            pos += size
        return grouped if pos == len(lines) else list(lines)

    if orig_lines and len(candidate_lines) == len(orig_lines) and len(entry_orig_lines) != len(orig_lines):
        group_sizes = _derive_group_sizes(orig_lines, entry_orig_lines)
        if group_sizes is not None:
            normalized = _apply_group_sizes(candidate_lines, group_sizes)

    if orig_lines and len(normalized) == len(orig_lines) == len(entry_orig_lines):
        normalized = []
        for orig_line, candidate_line, target_line in zip(orig_lines, candidate_lines, entry_orig_lines):
            adjusted = candidate_line
            if target_line and orig_line != target_line:
                if orig_line.endswith(target_line):
                    prefix = orig_line[:-len(target_line)]
                    if prefix and adjusted.startswith(prefix):
                        adjusted = adjusted[len(prefix):]
                if orig_line.startswith(target_line):
                    suffix = orig_line[len(target_line):]
                    if suffix and adjusted.endswith(suffix):
                        adjusted = adjusted[:-len(suffix)]
            normalized.append(adjusted)
    return [line.strip(" \t") for line in normalized]


def find_first_sjis_text(data: bytes, search_start: int, search_end: int) -> Optional[int]:
    """Find the first valid SJIS-looking text entry in a region."""
    i = search_start
    while i < search_end - 1:
        b1 = data[i]
        if (0x82 <= b1 <= 0x84) or (0x88 <= b1 <= 0x9F) or (0xE0 <= b1 <= 0xEA):
            b2 = data[i + 1]
            if (0x40 <= b2 <= 0x7E) or (0x80 <= b2 <= 0xFC):
                return i
        i += 1
    return None


def find_sequential_text_entries(data: bytes, text_start: int, text_end: int) -> List[Dict[str, int]]:
    """Build the VM-visible sequential text-entry list used by MGS bytecode."""
    entries: List[Dict[str, int]] = []
    i = text_start
    while i < text_end - 1:
        b1 = data[i]
        if b1 == 0x00:
            i += 1
            continue
        if b1 == 0xFF:
            start = i
            end = i
            while end < text_end and data[end] != 0x00:
                end += 1

            has_sjis_text = False
            probe = start
            while probe < end - 1:
                p1 = data[probe]
                if (0x81 <= p1 <= 0x9F) or (0xE0 <= p1 <= 0xFC):
                    p2 = data[probe + 1]
                    if (0x40 <= p2 <= 0x7E) or (0x80 <= p2 <= 0xFC):
                        has_sjis_text = True
                        break
                probe += 1

            if has_sjis_text:
                entries.append({'offset': start, 'end': end})
                i = end
                continue

            i += 2
            continue
        if (0x81 <= b1 <= 0x9F) or (0xE0 <= b1 <= 0xFC):
            b2 = data[i + 1]
            if (0x40 <= b2 <= 0x7E) or (0x80 <= b2 <= 0xFC):
                start = i
                end = i
                while end < text_end and data[end] != 0x00:
                    end += 1
                entries.append({'offset': start, 'end': end})
                i = end
                continue
        i += 1
    return entries


def build_mgs_layout(backup_data: bytes, decode_map: Dict[bytes, str]) -> Optional[Dict[str, object]]:
    """Parse the minimal MGS layout needed for text-region repacking."""
    if len(backup_data) < 0x16 or backup_data[:2] != b'\x7e\x00':
        return None

    sections = list(struct.unpack_from('<5I', backup_data, 2))
    s1, s2, s3 = sections[1], sections[2], sections[3]
    if not (0 <= s1 < s2 <= len(backup_data)):
        return None

    text_start = find_first_sjis_text(backup_data, s1, s2)
    if text_start is None:
        return None

    entries = find_sequential_text_entries(backup_data, text_start, s2)
    if not entries:
        return None

    if any(backup_data[s2:]):
        return None

    gaps: List[bytes] = []
    decoded_entries: List[str] = []
    offset_to_index: Dict[int, int] = {}
    for idx, entry in enumerate(entries):
        next_offset = entries[idx + 1]['offset'] if idx + 1 < len(entries) else s2
        gaps.append(backup_data[entry['end']:next_offset])
        decoded_entries.append(
            decode_entry_bytes(backup_data[entry['offset']:entry['end']], decode_map)
        )
        offset_to_index[entry['offset']] = idx

    return {
        'sections': sections,
        's1': s1,
        's2': s2,
        's3': s3,
        'text_start': text_start,
        'entries': entries,
        'entry_offsets': [entry['offset'] for entry in entries],
        'gaps': gaps,
        'tail': backup_data[s2:],
        'decoded_entries': decoded_entries,
        'offset_to_index': offset_to_index,
        'orig_entry_count': len(entries),
        'orig_ff_count': backup_data.count(0xFF),
        'text_ff_count': backup_data[text_start:s2].count(0xFF),
    }


def build_mgs_atomic_layout(backup_data: bytes, decode_map: Dict[bytes, str]) -> Optional[Dict[str, object]]:
    """Parse the raw null-terminated local_text stream as the atomic MGS authority."""
    if len(backup_data) < 0x16 or backup_data[:2] != b'\x7e\x00':
        return None

    sections = list(struct.unpack_from('<5I', backup_data, 2))
    s1, s2, s3 = sections[1], sections[2], sections[3]
    if not (0 <= s1 < s2 <= len(backup_data)):
        return None
    if any(backup_data[s2:]):
        return None

    chunks = iter_nonempty_null_chunks(backup_data, s1, s2)
    if not chunks:
        return None

    entries: List[Dict[str, int]] = []
    gaps: List[bytes] = []
    decoded_entries: List[str] = []
    offset_to_index: Dict[int, int] = {}

    text_start = chunks[0][0]
    for idx, (start, end, raw) in enumerate(chunks):
        next_offset = chunks[idx + 1][0] if idx + 1 < len(chunks) else s2
        entries.append({"offset": start, "end": end})
        gaps.append(backup_data[end:next_offset])
        decoded_entries.append(decode_entry_bytes(raw, decode_map))
        offset_to_index[start] = idx

    return {
        'sections': sections,
        's1': s1,
        's2': s2,
        's3': s3,
        'text_start': text_start,
        'entries': entries,
        'entry_offsets': [entry['offset'] for entry in entries],
        'gaps': gaps,
        'tail': backup_data[s2:],
        'decoded_entries': decoded_entries,
        'offset_to_index': offset_to_index,
        'orig_entry_count': len(entries),
        'orig_ff_count': backup_data.count(0xFF),
        'text_ff_count': backup_data[text_start:s2].count(0xFF),
    }


def iter_nonempty_null_chunks(data: bytes, text_start: int, text_end: int) -> List[Tuple[int, int, bytes]]:
    chunks: List[Tuple[int, int, bytes]] = []
    pos = text_start
    while pos < text_end:
        while pos < text_end and data[pos] == 0x00:
            pos += 1
        if pos >= text_end:
            break
        start = pos
        while pos < text_end and data[pos] != 0x00:
            pos += 1
        chunks.append((start, pos, bytes(data[start:pos])))
    return chunks


def mgs_raw_chunk_has_vm_visible_text(raw: bytes) -> bool:
    pos = 0
    while pos < len(raw):
        b1 = raw[pos]
        if b1 == 0xFF:
            if pos + 1 < len(raw) and 0x01 <= raw[pos + 1] <= 0x0B:
                return True
            pos += 2
            continue
        if pos + 1 < len(raw) and ((0x81 <= b1 <= 0x9F) or (0xE0 <= b1 <= 0xFC)):
            b2 = raw[pos + 1]
            if (0x40 <= b2 <= 0x7E) or (0x80 <= b2 <= 0xFC):
                return True
        pos += 1
    return False


def validate_mgs_vm_entry_shape(
    backup_data: bytes,
    rebuilt_data: bytes,
    decode_map: Dict[bytes, str],
) -> Optional[str]:
    if len(backup_data) < 0x16 or len(rebuilt_data) < 0x16:
        return "MGS结构校验失败: 文件头过短"
    if backup_data[:2] != b'\x7e\x00' or rebuilt_data[:2] != b'\x7e\x00':
        return "MGS结构校验失败: 文件头非法"

    old_sections = list(struct.unpack_from('<5I', backup_data, 2))
    new_sections = list(struct.unpack_from('<5I', rebuilt_data, 2))
    old_chunks = iter_nonempty_null_chunks(backup_data, old_sections[1], old_sections[2])
    new_chunks = iter_nonempty_null_chunks(rebuilt_data, new_sections[1], new_sections[2])
    if len(old_chunks) != len(new_chunks):
        return f"MGS顺序条目结构变化: raw chunk 数量 {len(old_chunks)} -> {len(new_chunks)}"

    for idx, (old_chunk, new_chunk) in enumerate(zip(old_chunks, new_chunks)):
        old_visible = mgs_raw_chunk_has_vm_visible_text(old_chunk[2])
        new_visible = mgs_raw_chunk_has_vm_visible_text(new_chunk[2])
        if old_visible == new_visible:
            continue
        old_text = decode_entry_bytes(old_chunk[2], decode_map)
        new_text = decode_entry_bytes(new_chunk[2], decode_map)
        return (
            "MGS顺序条目结构变化: "
            f"chunk#{idx} 0x{old_chunk[0]:X} "
            f"{old_text!r} -> {new_text!r}"
        )

    return None


def strip_control_markup(text: str) -> str:
    """Remove extractor-style <XX> control markup for fuzzy line matching."""
    out: List[str] = []
    i = 0
    while i < len(text):
        if text[i] == '<' and i + 3 < len(text) and text[i + 3] == '>':
            hex_part = text[i + 1:i + 3]
            if all(c in "0123456789abcdefABCDEF" for c in hex_part):
                i += 4
                continue
        out.append(text[i])
        i += 1
    return ''.join(out)


def normalize_mgs_match_text(text: str) -> str:
    """Normalize visible text so MGS entry matching ignores extractor-only markup."""
    return strip_control_markup(text).replace('\r', '').replace('\n', '')


def find_mgs_match_paths(candidate_lines: List[str], original_lines: List[str], max_matches: int = 16) -> List[List[int]]:
    """
    Find ordered candidate-entry paths that match the extracted text.

    One VM entry can cover multiple extracted lines, and extract ranges can include
    unrelated extra entries before/inside the logical text block. So the matcher
    allows:
      1. skipping unrelated candidate entries
      2. merging multiple extracted lines into one candidate entry
    """
    normalized_candidates = [normalize_mgs_match_text(line) for line in candidate_lines]
    normalized_original = [normalize_mgs_match_text(line) for line in original_lines]
    if not normalized_original:
        return []

    matches: List[List[int]] = []

    def dfs(candidate_start: int, original_start: int, path: List[int]) -> None:
        if len(matches) >= max_matches:
            return
        if original_start >= len(normalized_original):
            if path:
                matches.append(list(path))
            return
        if candidate_start >= len(normalized_candidates):
            return

        for candidate_idx in range(candidate_start, len(normalized_candidates)):
            candidate_text = normalized_candidates[candidate_idx]
            if not candidate_text:
                continue

            merged = ""
            for original_end in range(original_start, len(normalized_original)):
                merged += normalized_original[original_end]
                if merged == candidate_text:
                    path.append(candidate_idx)
                    dfs(candidate_idx + 1, original_end + 1, path)
                    path.pop()
                    if len(matches) >= max_matches:
                        return
                if len(merged) >= len(candidate_text) and merged != candidate_text:
                    break
                if not candidate_text.startswith(merged):
                    break

    dfs(0, 0, [])
    return matches


def resolve_mgs_entry_indices(
    offset: int,
    length: int,
    original_text: str,
    parts: Optional[List[dict]],
    layout: Dict[str, object],
    preferred_scene_entry_index: Optional[int] = None,
) -> Tuple[Optional[List[int]], str]:
    """Resolve one extracted JSON item to the exact sequential MGS entry indices."""
    entries: List[Dict[str, int]] = layout['entries']  # type: ignore[assignment]
    entry_offsets: List[int] = layout['entry_offsets']  # type: ignore[assignment]
    offset_to_index: Dict[int, int] = layout['offset_to_index']  # type: ignore[assignment]
    part_error = ""
    preferred_start_offset = offset
    original_lines = original_text.split('\n') if original_text else []

    if parts:
        indices: List[int] = []
        parts_ok = True
        for part_idx, part in enumerate(parts):
            part_offset = int(part.get('offset', offset))
            if not indices:
                preferred_start_offset = part_offset
            idx = offset_to_index.get(part_offset)
            if idx is None:
                container_idx = None
                for maybe_idx, entry in enumerate(entries):
                    entry_start = int(entry['offset'])
                    entry_end = int(entry['end'])
                    if entry_start < part_offset < entry_end:
                        container_idx = maybe_idx
                        break
                if container_idx is not None and (not indices or container_idx > indices[-1]):
                    idx = container_idx
            if idx is None:
                nearby: List[Tuple[float, int]] = []
                expected = original_lines[min(part_idx, len(original_lines) - 1)] if original_lines else ""
                expected_norm = normalize_mgs_match_text(expected)
                for delta in (-2, -1, 1, 2):
                    nearby_idx = offset_to_index.get(part_offset + delta)
                    if nearby_idx is None:
                        continue
                    if indices and nearby_idx <= indices[-1]:
                        continue
                    score = float(abs(delta))
                    if expected_norm:
                        actual_norm = normalize_mgs_match_text(layout['decoded_entries'][nearby_idx])  # type: ignore[index]
                        ratio = SequenceMatcher(None, expected_norm, actual_norm).ratio()
                        if ratio < 0.45:
                            continue
                        score -= ratio
                    nearby.append((score, nearby_idx))
                if nearby:
                    idx = min(nearby)[1]
                else:
                    part_error = f"MGS条目映射失败: 未找到part offset 0x{part_offset:X}"
                    parts_ok = False
                    break
            indices.append(idx)
        if parts_ok:
            mapped_lines = [
                normalize_mgs_match_text(layout['decoded_entries'][idx])  # type: ignore[index]
                for idx in indices
            ]
            expected_lines = [
                normalize_mgs_match_text(line)
                for line in original_lines[:len(indices)]
            ]
            if expected_lines and len(expected_lines) == len(mapped_lines) and mapped_lines == expected_lines:
                return indices, ""
            if indices == sorted(indices):
                return indices, ""
            part_error = "MGS条目映射失败: part顺序异常"

    range_end = offset + length
    insert_pos = bisect_left(entry_offsets, offset)
    if insert_pos >= len(entries) and not entries:
        return None, part_error or "MGS条目映射失败: 范围内无顺序文本条目"
    if not entries:
        return None, part_error or "MGS条目映射失败: 范围内无顺序文本条目"

    if (
        isinstance(preferred_scene_entry_index, int)
        and not isinstance(preferred_scene_entry_index, bool)
        and 0 <= int(preferred_scene_entry_index) < len(entries)
    ):
        anchor_idx = int(preferred_scene_entry_index)
    elif insert_pos >= len(entries):
        anchor_idx = len(entries) - 1
    elif entry_offsets[insert_pos] == offset:
        anchor_idx = insert_pos
    elif insert_pos == 0:
        anchor_idx = 0
    else:
        anchor_idx = insert_pos - 1

    start_idx = max(0, anchor_idx - 2)
    end_idx = min(len(entries), start_idx + 40)
    candidate_indices: List[int] = list(range(start_idx, end_idx))
    if not candidate_indices:
        return None, "MGS条目映射失败: 范围内无顺序文本条目"

    if not original_lines:
        if len(candidate_indices) == 1:
            return [candidate_indices[0]], ""
        return None, part_error or "MGS条目映射失败: 缺少原文行"

    candidate_lines = [layout['decoded_entries'][idx] for idx in candidate_indices]  # type: ignore[index]
    matches = find_mgs_match_paths(candidate_lines, original_lines)

    if matches:
        best = min(
            matches,
            key=lambda path: (
                abs(entries[candidate_indices[path[0]]]['offset'] - preferred_start_offset),
                (path[-1] - path[0] + 1) - len(path),
                path[-1] - path[0],
                path[0],
                len(path),
            ),
        )
        return [candidate_indices[pos] for pos in best], ""

    if len(original_lines) == 1:
        target = normalize_mgs_match_text(original_lines[0])
        scored = []
        for pos, candidate_line in enumerate(candidate_lines):
            candidate_text = normalize_mgs_match_text(candidate_line)
            if not candidate_text:
                continue
            ratio = SequenceMatcher(None, target, candidate_text).ratio()
            if ratio >= 0.55:
                scored.append((
                    -ratio,
                    abs(entries[candidate_indices[pos]]['offset'] - preferred_start_offset),
                    pos,
                ))
        if scored:
            scored.sort()
            if len(scored) == 1 or (-scored[0][0]) - (-scored[1][0]) >= 0.08:
                return [candidate_indices[scored[0][2]]], ""

    if part_error:
        return None, part_error
    if len(candidate_indices) == len(original_lines):
        return candidate_indices, ""
    return None, "MGS条目映射失败: 无法推断原文对应的顺序条目"


def count_visible_tokens(tokens: List[Tuple[str, object]]) -> int:
    return sum(1 for kind, _ in tokens if kind != "ctrl")


def split_tokens_into_visible_units(tokens: List[Tuple[str, object]]) -> List[List[Tuple[str, object]]]:
    """
    Attach control tokens to adjacent visible characters so repacked entries never
    start with raw control bytes.
    """
    units: List[List[Tuple[str, object]]] = []
    pending_controls: List[Tuple[str, object]] = []
    for token in tokens:
        if token[0] == "ctrl":
            pending_controls.append(token)
            continue
        unit: List[Tuple[str, object]] = []
        if pending_controls:
            unit.extend(pending_controls)
            pending_controls.clear()
        unit.append(token)
        units.append(unit)

    if pending_controls:
        if units:
            units[-1].extend(pending_controls)
        else:
            units.append(list(pending_controls))
    return units


def allocate_visible_units(total_units: int, weights: List[int]) -> List[int]:
    """Distribute visible characters across a fixed number of original MGS entries."""
    count = len(weights)
    if count <= 0:
        return []
    if total_units < count:
        raise ValueError("not_enough_visible_units")

    safe_weights = [max(weight, 1) for weight in weights]
    sizes = [1] * count
    remaining = total_units - count
    if remaining == 0:
        return sizes

    total_weight = sum(safe_weights)
    fractions: List[Tuple[float, int]] = []
    used = 0
    for idx, weight in enumerate(safe_weights):
        raw = remaining * weight / total_weight
        extra = int(raw)
        sizes[idx] += extra
        used += extra
        fractions.append((raw - extra, idx))

    leftover = remaining - used
    for _, idx in sorted(fractions, reverse=True)[:leftover]:
        sizes[idx] += 1
    return sizes


def reflow_mgs_tokens(
    lines_tokens: List[List[Tuple[str, object]]],
    entry_count: int,
    original_lines: List[str],
) -> Tuple[bool, List[List[Tuple[str, object]]], str]:
    """
    Repack translated text into the fixed sequential-entry count used by MGS.

    Storage is no longer the limit; the hard limit is the original entry count.
    """
    if entry_count <= 0:
        return False, [], "MGS条目映射失败: 条目数为0"

    if len(lines_tokens) == entry_count and all(count_visible_tokens(tokens) > 0 for tokens in lines_tokens):
        return True, lines_tokens, ""

    units: List[List[Tuple[str, object]]] = []
    for tokens in lines_tokens:
        units.extend(split_tokens_into_visible_units(tokens))

    if len(units) < entry_count:
        return False, [], "空间不足: 译文可见字符少于原始条目数"

    original_weights = [max(len(strip_control_markup(line)), 1) for line in original_lines]
    if len(original_weights) != entry_count:
        original_weights = [1] * entry_count

    try:
        group_sizes = allocate_visible_units(len(units), original_weights)
    except ValueError:
        return False, [], "空间不足: 译文可见字符少于原始条目数"

    groups: List[List[Tuple[str, object]]] = []
    pos = 0
    for size in group_sizes:
        group_tokens: List[Tuple[str, object]] = []
        for unit in units[pos:pos + size]:
            group_tokens.extend(unit)
        groups.append(group_tokens)
        pos += size

    if pos != len(units):
        return False, [], "MGS重排失败: 单位分配不完整"

    return True, groups, ""


def encode_tokens(tokens: List[Tuple[str, object]], char_map: Dict[str, bytes]) -> bytes:
    """Encode one token list as script bytes."""
    out = bytearray()
    for token in tokens:
        out.extend(encode_token(token, char_map))
    return bytes(out)


def build_exact_cache_slot_bytes(
    original_text: str,
    original_raw: bytes,
    cached_english: str,
    char_map: Dict[str, bytes],
) -> Optional[bytes]:
    lines, line_error = resolve_storage_lines(cached_english)
    if lines is None or line_error or len(lines) != 1:
        return None

    line_tokens = [tokenize_line(lines[0])]
    line_tokens = merge_original_control_tokens(original_text, line_tokens)
    try:
        encoded = encode_tokens(line_tokens[0], char_map)
    except KeyError:
        return None

    original_ff = original_raw.count(0xFF)
    if encoded.count(0xFF) != original_ff:
        return None
    return encoded


def contains_strict_kana(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if 0x3041 <= code <= 0x3096:
            return True
        if 0x30A1 <= code <= 0x30FA:
            return True
        if code in (0x309D, 0x309E, 0x30FD, 0x30FE, 0x30FF):
            return True
    return False


def patch_generic_exact_mgs_slots(
    replacements: Dict[int, bytes],
    layout: Dict[str, object],
    backup_data: bytes,
    char_map: Dict[str, bytes],
    decode_map: Dict[bytes, str],
) -> int:
    exact_memory = load_generic_exact_translation_memory()
    if not exact_memory:
        return 0

    patched = 0
    for idx, entry in enumerate(layout['entries']):  # type: ignore[assignment]
        original_text = decode_entry_bytes(
            backup_data[entry['offset']:entry['end']],
            decode_map,
        )
        original_raw = backup_data[entry['offset']:entry['end']]
        cached = exact_memory.get(original_text) or exact_memory.get(original_text.strip())
        if not cached:
            continue
        encoded = build_exact_cache_slot_bytes(original_text, original_raw, cached, char_map)
        if encoded is None:
            continue
        current_encoded = replacements.get(idx)
        if current_encoded == encoded:
            continue
        if current_encoded is not None:
            if current_encoded.count(0xFF) != encoded.count(0xFF):
                continue
            current_text = decode_entry_bytes(current_encoded, decode_map)
            if not contains_strict_kana(current_text):
                continue
        replacements[idx] = encoded
        patched += 1
    return patched


def patch_generic_exact_mgp_slots(
    replacements: Dict[int, bytes],
    local_texts: Sequence[Dict[str, object]],
    char_map: Dict[str, bytes],
    decode_map: Dict[bytes, str],
) -> int:
    exact_memory = load_generic_exact_translation_memory()
    if not exact_memory:
        return 0

    patched = 0
    for local_text in local_texts:
        local_idx = int(local_text['local_idx'])
        original_raw = bytes(local_text['raw'])
        original_text = decode_entry_bytes(original_raw, decode_map)
        cached = exact_memory.get(original_text) or exact_memory.get(original_text.strip())
        if not cached:
            continue
        encoded = build_exact_cache_slot_bytes(original_text, original_raw, cached, char_map)
        if encoded is None:
            continue
        current_encoded = replacements.get(local_idx)
        if current_encoded == encoded:
            continue
        if current_encoded is not None:
            continue
        replacements[local_idx] = encoded
        patched += 1
    return patched


def apply_json_to_mgs(
    backup_path: Path,
    offset_map: Dict[int, Dict[str, object]],
    char_map: Dict[str, bytes],
) -> Tuple[bytes, int, int, int, list]:
    """Repack an MGS text region using sequential entry order instead of in-place spans."""
    backup_data = backup_path.read_bytes()
    decode_map = resolve_original_decode_map(char_map)
    layout = build_mgs_layout(backup_data, decode_map)
    if layout is None:
        if not offset_map:
            return backup_data, 0, 0, 0, []
        raise_writeback_failure(backup_path.name, 'MGS布局解析失败')

    replacements: Dict[int, bytes] = {}
    applied = 0
    preserved = 0
    skipped = 0
    overflow_items = []

    for offset, trans_info in sorted(offset_map.items()):
        current_english = str(trans_info['english'])
        candidates = [current_english]
        orig_length = int(trans_info['length'])
        orig_text = str(trans_info.get('text') or "")
        parts = trans_info.get('parts') or []
        preferred_part_lines = trans_info.get('part_lines')
        last_error = ""
        used_english = current_english
        applied_entry = False

        for english in candidates:
            used_english = english
            indices, map_error = resolve_mgs_entry_indices(
                offset,
                orig_length,
                orig_text,
                parts,
                layout,
                preferred_scene_entry_index=trans_info.get('scene_entry_index'),
            )
            if indices is None:
                last_error = map_error
                continue

            entry_orig_lines, entry_prefix, entry_suffix = get_mgs_entry_context(
                backup_data,
                offset,
                orig_length,
                indices,
                layout,
                decode_map,
            )
            english = strip_matching_boundary_text(english, entry_prefix, entry_suffix)

            storage_part_lines = preferred_part_lines if english == current_english else None
            lines, line_error = resolve_storage_lines(english, storage_part_lines)
            if lines is None:
                last_error = line_error
                continue
            lines = normalize_mgs_candidate_lines(orig_text, lines, entry_orig_lines)
            lines_tokens = [tokenize_line(line) for line in lines]

            success, entry_tokens, error = reflow_mgs_tokens(
                lines_tokens,
                len(indices),
                entry_orig_lines,
            )
            if not success:
                last_error = error
                continue

            entry_tokens = merge_original_control_tokens(
                '\n'.join(entry_orig_lines),
                entry_tokens,
            )

            try:
                encoded_entries = [encode_tokens(tokens, char_map) for tokens in entry_tokens]
            except KeyError as exc:
                last_error = f"缺失字符: {exc.args[0]}"
                continue

            orig_ff = 0
            for idx in indices:
                entry = layout['entries'][idx]  # type: ignore[index]
                orig_ff += backup_data[entry['offset']:entry['end']].count(0xFF)
            new_ff = sum(chunk.count(0xFF) for chunk in encoded_entries)
            if orig_ff != new_ff:
                last_error = '控制码数量变化'
                continue

            conflict = next(
                (
                    idx for idx, encoded in zip(indices, encoded_entries)
                    if idx in replacements and replacements[idx] != encoded
                ),
                None,
            )
            if conflict is not None:
                last_error = f'MGS条目冲突: 顺序条目 {conflict} 已被占用'
                continue

            for idx, encoded in zip(indices, encoded_entries):
                replacements.setdefault(idx, encoded)
            applied += 1
            applied_entry = True
            break

        if applied_entry:
            continue

        raise_writeback_failure(
            backup_path.name,
            last_error or '所有候选写回失败',
            offset=offset,
            japanese=orig_text,
            english=current_english,
            attempted_candidate=used_english,
        )

    patch_generic_exact_mgs_slots(
        replacements,
        layout,
        backup_data,
        char_map,
        decode_map,
    )

    new_text_region = bytearray()
    for idx, entry in enumerate(layout['entries']):  # type: ignore[assignment]
        chunk = replacements.get(
            idx,
            backup_data[entry['offset']:entry['end']],
        )
        new_text_region.extend(chunk)
        new_text_region.extend(layout['gaps'][idx])  # type: ignore[index]

    original_region_len = layout['s2'] - layout['text_start']  # type: ignore[operator]
    delta = len(new_text_region) - original_region_len
    rebuilt = bytearray()
    rebuilt.extend(backup_data[:layout['text_start']])  # type: ignore[index]
    rebuilt.extend(new_text_region)
    rebuilt.extend(layout['tail'])  # type: ignore[arg-type]

    new_s2 = layout['s2'] + delta  # type: ignore[operator]
    new_s3 = layout['s3'] + delta  # type: ignore[operator]
    struct.pack_into('<I', rebuilt, 2 + 4 * 2, new_s2)
    struct.pack_into('<I', rebuilt, 2 + 4 * 3, new_s3)

    expected_text_len = sum(
        len(replacements.get(idx, backup_data[entry['offset']:entry['end']])) + len(layout['gaps'][idx])  # type: ignore[index]
        for idx, entry in enumerate(layout['entries'])  # type: ignore[assignment]
    )
    if expected_text_len != len(new_text_region):
        raise_writeback_failure(backup_path.name, 'MGS重建后文本区长度校验失败')

    if (new_s2 - layout['text_start']) != len(new_text_region):  # type: ignore[operator]
        raise_writeback_failure(backup_path.name, 'MGS重建后S2边界校验失败')

    if new_text_region.count(0xFF) != layout['text_ff_count']:
        raise_writeback_failure(backup_path.name, 'MGS重建后FF控制码总数变化')

    shape_error = validate_mgs_vm_entry_shape(backup_data, bytes(rebuilt), decode_map)
    if shape_error:
        raise_writeback_failure(backup_path.name, shape_error)

    return bytes(rebuilt), applied, preserved, skipped, overflow_items


def build_mgp_layout(backup_data: bytes) -> Dict[str, object]:
    if len(backup_data) < 4:
        raise_writeback_failure("", "MGP文件头过短")

    scene_count = struct.unpack_from('<H', backup_data, 2)[0]
    if scene_count <= 0:
        raise_writeback_failure("", "MGP scene 数量非法")

    header_end = 4 + scene_count * 4
    if header_end > len(backup_data):
        raise_writeback_failure("", "MGP scene 偏移表越界")

    raw_scene_offsets = [
        struct.unpack_from('<I', backup_data, 4 + idx * 4)[0]
        for idx in range(scene_count)
    ]
    scene_offsets: List[int] = []
    scene_table_indices: List[int] = []
    seen_scene_offsets: Set[int] = set()
    for idx, value in enumerate(raw_scene_offsets):
        if not (header_end <= value < len(backup_data)):
            continue
        if value in seen_scene_offsets:
            continue
        seen_scene_offsets.add(value)
        scene_offsets.append(value)
        scene_table_indices.append(idx)
    if not scene_offsets or scene_offsets[0] != header_end:
        raise_writeback_failure("", "MGP 首 scene 偏移异常")
    if any(
        scene_offsets[idx + 1] <= scene_offsets[idx]
        for idx in range(len(scene_offsets) - 1)
    ):
        raise_writeback_failure("", "MGP 有效 scene 偏移表未严格递增")

    scenes: List[Dict[str, object]] = []
    for scene_idx, scene_start in enumerate(scene_offsets):
        scene_end = scene_offsets[scene_idx + 1] if scene_idx + 1 < len(scene_offsets) else len(backup_data)
        scene = backup_data[scene_start:scene_end]
        if not scene:
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue

        scene_name_span = scene[0]
        nested_offset = 1 + scene_name_span
        if scene_name_span <= 0 or nested_offset + 0x12 > len(scene):
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue

        nested = scene[nested_offset:]
        if nested[:2] != b'\x7e\x00':
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue

        sections = list(struct.unpack_from('<4I', nested, 2))
        code_end = sections[0]
        meta_start = sections[0]
        meta_end = sections[1]
        text_start = sections[1]
        text_end = sections[2]
        if not (0 < code_end <= meta_end <= text_start <= text_end <= sections[3] <= len(nested)):
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue
        if text_start + 4 > text_end:
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue

        text_count = struct.unpack_from('<H', nested, text_start)[0]
        if text_count <= 0:
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue
        lengths_start = text_start + 2
        lengths_end = lengths_start + text_count
        if lengths_end + 2 > text_end:
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue

        total_bytes = struct.unpack_from('<H', nested, lengths_end)[0]
        records_start = lengths_end + 2
        if records_start + total_bytes != text_end:
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue

        local_texts: List[Dict[str, object]] = []
        offset_to_local_idx: Dict[int, int] = {}
        cursor = records_start
        for local_idx in range(text_count):
            record_size = nested[lengths_start + local_idx]
            if record_size <= 0 or cursor + record_size > text_end:
                local_texts = []
                offset_to_local_idx = {}
                break
            text_len = record_size - 1
            absolute_offset = scene_start + nested_offset + cursor
            raw = bytes(nested[cursor:cursor + text_len])
            local_texts.append({
                'local_idx': local_idx,
                'offset': absolute_offset,
                'raw': raw,
            })
            offset_to_local_idx[absolute_offset] = local_idx
            cursor += record_size

        if not local_texts or cursor != text_end:
            scenes.append({
                'scene_idx': scene_idx,
                'scene_start': scene_start,
                'scene_end': scene_end,
                'parsed': False,
                'raw_scene': scene,
            })
            continue

        scenes.append({
            'scene_idx': scene_idx,
            'scene_start': scene_start,
            'scene_end': scene_end,
            'parsed': True,
            'scene_prefix': scene[:nested_offset],
            'nested': nested,
            'nested_offset': nested_offset,
            'sections': sections,
            'text_start': text_start,
            'text_end': text_end,
            'local_texts': local_texts,
            'offset_to_local_idx': offset_to_local_idx,
        })

    return {
        'scene_count': scene_count,
        'header_end': header_end,
        'scene_offsets': scene_offsets,
        'scene_table_indices': scene_table_indices,
        'raw_scene_offsets': raw_scene_offsets,
        'header_bytes': backup_data[:header_end],
        'scenes': scenes,
    }


def extract_control_values_from_tokens(
    lines_tokens: List[List[Tuple[str, object]]],
) -> List[int]:
    return [
        int(value)
        for line_tokens in lines_tokens
        for kind, value in line_tokens
        if kind == "ctrl"
    ]


def prepare_mgp_entry_payloads(
    english: str,
    original_text: str,
    part_count: int,
    char_map: Dict[str, bytes],
    part_lines: Optional[List[object]],
) -> Tuple[Optional[List[bytes]], int, str]:
    lines, line_error = resolve_storage_lines(english, part_lines)
    if lines is None:
        return None, 0, line_error

    lines_tokens = [tokenize_line(line) for line in lines]
    lines_tokens = merge_original_control_tokens(original_text, lines_tokens)
    if len(lines_tokens) > part_count:
        remaining = len(lines_tokens) - part_count
        return None, 0, f"空间不足: 还有 {remaining} 行未写入"

    original_control_values = extract_control_values_from_tokens(
        [tokenize_line(line) for line in original_text.split('\n') if line or original_text == ""]
    )
    translated_control_values = extract_control_values_from_tokens(lines_tokens)
    if translated_control_values != original_control_values:
        return None, 0, "控制码序列变化"

    encoded_lines: List[bytes] = []
    for tokens in lines_tokens:
        try:
            encoded = encode_tokens(tokens, char_map)
        except KeyError as exc:
            return None, 0, f"缺失字符: {exc.args[0]}"
        if len(encoded) + 1 > 0xFF:
            return None, 0, "空间不足: 单条文本记录超过255字节"
        encoded_lines.append(encoded)

    while len(encoded_lines) < part_count:
        encoded_lines.append(b"")

    return encoded_lines, len(lines_tokens), ""


def localize_mgp_parts(parts: Sequence[dict], scene_start: int) -> List[dict]:
    localized: List[dict] = []
    for part in parts:
        cloned = dict(part)
        if cloned.get('bytecode_offset') is not None:
            cloned['bytecode_offset'] = int(cloned['bytecode_offset']) - scene_start
        localized.append(cloned)
    return localized


def localize_mgp_pages(pages: Sequence[dict], scene_start: int) -> List[dict]:
    localized: List[dict] = []
    for page in pages:
        cloned = dict(page)
        if cloned.get('marker_offset') is not None:
            cloned['marker_offset'] = int(cloned['marker_offset']) - scene_start
        localized.append(cloned)
    return localized


def patch_mgp_event_local_idx(
    scene_data: bytearray,
    scene_start: int,
    part: dict,
    new_local_idx: int,
) -> bool:
    if new_local_idx < 0 or new_local_idx > 0xFFFF:
        return False
    bytecode_offset = part.get('bytecode_offset')
    bytecode_length = part.get('bytecode_length')
    if (
        not isinstance(bytecode_offset, int)
        or isinstance(bytecode_offset, bool)
        or not isinstance(bytecode_length, int)
        or isinstance(bytecode_length, bool)
        or bytecode_length <= 0
    ):
        return False

    rel_offset = int(bytecode_offset) - scene_start
    if rel_offset < 0 or rel_offset + int(bytecode_length) > len(scene_data):
        return False

    event_raw = bytes(scene_data[rel_offset:rel_offset + int(bytecode_length)])
    if (
        len(event_raw) >= 7
        and event_raw[0] == 0x01
        and event_raw[1] in (0x02, 0x07, 0x08, 0x09)
        and event_raw[2] == 0x00
    ):
        struct.pack_into('<H', scene_data, rel_offset + 3, new_local_idx)
        return True
    if (
        len(event_raw) >= 4
        and event_raw[0] in (0x07, 0x08, 0x09)
        and event_raw[1] == 0x00
    ):
        struct.pack_into('<H', scene_data, rel_offset + 2, new_local_idx)
        return True
    if len(event_raw) >= 3 and event_raw[0] in (0x02, 0x55, 0x72):
        struct.pack_into('<H', scene_data, rel_offset + 1, new_local_idx)
        return True
    return False


def relocate_mgp_task_to_current_scene(
    scene_data: bytearray,
    task: Dict[str, object],
) -> Dict[str, object]:
    region_start = int(task['bytecode_region_start'])
    region_end = int(task['bytecode_region_end'])
    if region_start < 0 or region_end > len(scene_data) or region_end <= region_start:
        return task

    region = bytes(scene_data[region_start:region_end])
    relocated_parts: List[dict] = []
    cursor = 0
    for part in task['parts']:  # type: ignore[index]
        raw = _decode_event_raw(
            part.get('bytecode_raw'),
            int(part.get('bytecode_length', 0) or 0),
        )
        if not raw:
            return task
        found = region.find(raw, cursor)
        if found < 0:
            return task
        cloned = dict(part)
        cloned['bytecode_offset'] = region_start + found
        relocated_parts.append(cloned)
        cursor = found + len(raw)

    relocated_pages: List[dict] = []
    for page in task['pages']:  # type: ignore[index]
        last_part_idx = int(page['part_start']) + int(page['part_count']) - 1
        if last_part_idx < 0 or last_part_idx >= len(relocated_parts):
            return task
        marker_raw = _decode_event_raw(
            page.get('marker_raw'),
            int(page.get('marker_length', 0) or 0),
        ) or b'\x04\x00\x00\x80\xbf'
        part_end = int(relocated_parts[last_part_idx]['bytecode_offset']) + int(
            relocated_parts[last_part_idx].get('bytecode_length', 0) or 0
        )
        if part_end + len(marker_raw) <= len(scene_data) and bytes(
            scene_data[part_end:part_end + len(marker_raw)]
        ) == marker_raw:
            marker_offset = part_end
        else:
            found = bytes(scene_data[part_end:region_end]).find(marker_raw)
            if found < 0:
                return task
            marker_offset = part_end + found
        cloned = dict(page)
        cloned['marker_offset'] = marker_offset
        relocated_pages.append(cloned)

    relocated = dict(task)
    relocated['parts'] = relocated_parts
    relocated['pages'] = relocated_pages
    return relocated


def infer_hidden_mgp_page_groups(
    backup_data: bytes,
    parts: Sequence[dict],
    pages: Sequence[dict],
    bytecode_region_end: Optional[int],
) -> List[dict]:
    """
    Recover page groups from hidden 5-byte `0x04xxxxxx` separators.

    Some ordinary-MGP windows still have no explicit `marker_offset` metadata in
    active JSON even though the bytecode clearly contains fixed 5-byte `0x04`
    blocks between consecutive visible text refs. When Chinese uses fewer lines
    than the original part count, those hidden separators keep advancing through
    padded empty records and produce long blank tails in game.

    Only infer these groups conservatively:
    - no explicit marker metadata is already present
    - the extractor did not already split the window into multiple pages
    - the separator is an exact 5-byte gap that starts with `0x04`
    """
    existing_pages = [dict(page) for page in pages if isinstance(page, dict)]
    if not parts or len(existing_pages) > 1:
        return existing_pages
    if any(page.get('marker_offset') is not None for page in existing_pages):
        return existing_pages
    if (
        not isinstance(bytecode_region_end, int)
        or isinstance(bytecode_region_end, bool)
        or bytecode_region_end <= 0
    ):
        return existing_pages

    hidden_boundaries: List[Tuple[int, int, str]] = []
    for idx, part in enumerate(parts):
        bytecode_offset = part.get('bytecode_offset')
        bytecode_length = part.get('bytecode_length')
        if (
            not isinstance(bytecode_offset, int)
            or isinstance(bytecode_offset, bool)
            or not isinstance(bytecode_length, int)
            or isinstance(bytecode_length, bool)
            or bytecode_length <= 0
        ):
            return existing_pages

        gap_start = int(bytecode_offset) + int(bytecode_length)
        if idx + 1 < len(parts):
            next_offset = parts[idx + 1].get('bytecode_offset')
            if not isinstance(next_offset, int) or isinstance(next_offset, bool):
                return existing_pages
            gap_end = int(next_offset)
        else:
            gap_end = int(bytecode_region_end)

        if gap_end <= gap_start:
            continue
        gap = backup_data[gap_start:gap_end]
        if len(gap) >= 5 and gap[0] == 0x04:
            hidden_boundaries.append((idx + 1, gap_start, gap[:5].hex()))

    if not hidden_boundaries:
        return existing_pages

    inferred_pages: List[dict] = []
    current_part_start = 0
    for split_after, marker_offset, marker_raw in hidden_boundaries:
        if split_after <= current_part_start or split_after > len(parts):
            continue
        inferred_pages.append({
            'part_start': current_part_start,
            'part_count': split_after - current_part_start,
            'marker_offset': marker_offset,
            'marker_length': 5,
            'marker_raw': marker_raw,
        })
        current_part_start = split_after

    if current_part_start < len(parts):
        inferred_pages.append({
            'part_start': current_part_start,
            'part_count': len(parts) - current_part_start,
        })

    return inferred_pages or existing_pages


def apply_json_to_mgp(
    backup_path: Path,
    offset_map: Dict[int, Dict[str, object]],
    char_map: Dict[str, bytes],
) -> Tuple[bytes, int, int, int, list]:
    backup_data = backup_path.read_bytes()
    decode_map = resolve_original_decode_map(char_map)
    layout = build_mgp_layout(backup_data)
    scene_offsets: List[int] = layout['scene_offsets']  # type: ignore[assignment]
    scene_table_indices: List[int] = layout['scene_table_indices']  # type: ignore[assignment]
    raw_scene_offsets: List[int] = list(layout['raw_scene_offsets'])  # type: ignore[assignment]
    scenes: List[Dict[str, object]] = layout['scenes']  # type: ignore[assignment]
    header_bytes: bytes = layout['header_bytes']  # type: ignore[assignment]
    header_end: int = int(layout['header_end'])

    scene_search_infos: List[Dict[str, object]] = []
    scene_search_info_by_idx: Dict[int, Dict[str, object]] = {}
    for scene in scenes:
        if not bool(scene.get('parsed')):
            continue
        local_texts: List[Dict[str, object]] = scene['local_texts']  # type: ignore[assignment]
        local_idx_to_offset: Dict[int, int] = {}
        raw_to_local_indices: Dict[bytes, List[int]] = {}
        text_to_local_indices: Dict[str, List[int]] = {}
        local_idx_to_text: Dict[int, str] = {}
        offset_to_local_idx: Dict[int, int] = scene['offset_to_local_idx']  # type: ignore[assignment]
        for local_text in local_texts:
            decoded_local_text = normalize_mgp_local_text_compare(
                decode_entry_bytes(bytes(local_text['raw']), decode_map)
            )
            local_text['decoded_text'] = decoded_local_text
            local_idx = int(local_text['local_idx'])
            local_idx_to_offset[local_idx] = int(local_text['offset'])
            raw_to_local_indices.setdefault(bytes(local_text['raw']), []).append(local_idx)
            text_to_local_indices.setdefault(decoded_local_text, []).append(local_idx)
            local_idx_to_text[local_idx] = decoded_local_text
        scene_info = {
            'scene_idx': int(scene['scene_idx']),
            'scene_start': int(scene['scene_start']),
            'local_texts': local_texts,
            'local_idx_to_offset': local_idx_to_offset,
            'offset_to_local_idx': offset_to_local_idx,
            'raw_to_local_indices': raw_to_local_indices,
            'text_to_local_indices': text_to_local_indices,
            'local_idx_to_text': local_idx_to_text,
        }
        scene_search_infos.append(scene_info)
        scene_search_info_by_idx[int(scene['scene_idx'])] = scene_info

    def try_bind_entry_in_scene(
        info: Dict[str, object],
        offset: int,
        trans_info: Dict[str, object],
        require_offset_match: bool,
    ) -> Optional[Tuple[List[int], int]]:
        if not require_offset_match:
            return None

        parts = trans_info.get('parts') or []
        if parts:
            local_offsets = [int(part.get('offset', offset)) for part in parts]
        else:
            local_offsets = [int(offset)]

        original_offset = trans_info.get('original_offset')
        original_lines = split_text_to_lines(str(trans_info.get('text') or ""))
        expected_part_lines: Optional[List[str]] = None
        if backup_path.name.upper() == 'EVE.MGP' and parts:
            decoded_part_lines: List[str] = []
            for part in parts:
                raw_hex = part.get('raw_hex')
                length = int(part.get('length', 0) or 0)
                raw = _decode_event_raw(raw_hex, length)
                if raw is None:
                    decoded_part_lines = []
                    break
                decoded_part_lines.append(
                    normalize_mgp_local_text_compare(decode_entry_bytes(raw, decode_map))
                )
            if len(decoded_part_lines) == len(parts):
                expected_part_lines = decoded_part_lines
        local_indices: List[int] = []
        leading_control_prefix_bytes = 0
        raw_to_local_indices = info['raw_to_local_indices']  # type: ignore[assignment]
        text_to_local_indices = info['text_to_local_indices']  # type: ignore[assignment]
        local_idx_to_text = info['local_idx_to_text']  # type: ignore[assignment]
        offset_to_local_idx = info['offset_to_local_idx']  # type: ignore[assignment]

        for part_index, local_offset in enumerate(local_offsets):
            if expected_part_lines is not None and part_index < len(expected_part_lines):
                expected_line_text = expected_part_lines[part_index]
            else:
                expected_line_text = original_lines[part_index] if part_index < len(original_lines) else None
            local_idx: Optional[int] = None
            raw_part: Optional[bytes] = None
            if parts and part_index < len(parts):
                part = parts[part_index]
                raw_part = _decode_event_raw(
                    part.get('raw_hex'),
                    int(part.get('length', 0) or 0),
                )

            if require_offset_match:
                local_idx = offset_to_local_idx.get(local_offset)
                if (
                    local_idx is None
                    and part_index == 0
                    and isinstance(original_offset, int)
                    and int(original_offset) > local_offset
                ):
                    local_idx = offset_to_local_idx.get(int(original_offset))
                    if local_idx is not None:
                        leading_control_prefix_bytes = int(original_offset) - local_offset
                        if expected_line_text is not None:
                            expected_line_text = strip_leading_control_tags_from_first_line(
                                expected_line_text,
                                leading_control_prefix_bytes,
                            )
            if expected_line_text is not None:
                expected_line_text = normalize_mgp_local_text_compare(expected_line_text)
            if (
                local_idx is not None
                and expected_line_text is not None
                and local_idx_to_text.get(local_idx) != expected_line_text
                and not allow_opaque_mgp_raw_match(
                    raw_part,
                    local_idx,
                    raw_to_local_indices,
                    local_idx_to_text,
                )
            ):
                local_idx = None

            if local_idx is None:
                return None
            local_indices.append(local_idx)

        return local_indices, leading_control_prefix_bytes

    scene_entries: Dict[int, List[Tuple[int, int, Dict[str, object]]]] = {}
    for offset, trans_info in sorted(offset_map.items()):
        raw_scene_idx = trans_info.get('scene_idx')
        raw_scene_entry_index = trans_info.get('scene_entry_index')
        if not isinstance(raw_scene_idx, int) or isinstance(raw_scene_idx, bool):
            raise_writeback_failure(
                backup_path.name,
                "MGP条目缺少scene_idx，拒绝猜测绑定",
                offset=offset,
                japanese=str(trans_info.get('text') or ""),
                english=str(trans_info.get('english') or ""),
            )
        if not isinstance(raw_scene_entry_index, int) or isinstance(raw_scene_entry_index, bool):
            raise_writeback_failure(
                backup_path.name,
                "MGP条目缺少scene_entry_index，拒绝猜测绑定",
                offset=offset,
                japanese=str(trans_info.get('text') or ""),
                english=str(trans_info.get('english') or ""),
            )
        scene_idx = int(raw_scene_idx)
        if scene_idx < 0 or scene_idx >= len(scenes):
            raise_writeback_failure(
                backup_path.name,
                "MGP条目scene_idx越界",
                offset=offset,
                japanese=str(trans_info.get('text') or ""),
                english=str(trans_info.get('english') or ""),
            )
        offset_scene_idx = bisect_right(scene_offsets, offset) - 1
        if offset_scene_idx != scene_idx:
            raise_writeback_failure(
                backup_path.name,
                "MGP条目scene_idx与offset不一致",
                offset=offset,
                japanese=str(trans_info.get('text') or ""),
                english=str(trans_info.get('english') or ""),
            )
        scene_entries.setdefault(scene_idx, []).append((int(raw_scene_entry_index), offset, trans_info))

    rebuilt_scenes: List[bytes] = []
    applied = 0
    preserved = 0
    skipped = 0
    overflow_items: List[object] = []

    for scene in scenes:
        scene_idx = int(scene['scene_idx'])
        scene_start = int(scene['scene_start'])
        if not bool(scene.get('parsed')):
            if scene_entries.get(scene_idx):
                first_offset, first_info = scene_entries[scene_idx][0]
                raise_writeback_failure(
                    backup_path.name,
                    "MGP scene 结构未解析，无法安全写回",
                    offset=first_offset,
                    japanese=str(first_info.get('text') or ""),
                    english=str(first_info.get('english') or ""),
                )
            rebuilt_scenes.append(bytes(scene['raw_scene']))
            continue
        scene_prefix: bytes = scene['scene_prefix']  # type: ignore[assignment]
        nested: bytes = scene['nested']  # type: ignore[assignment]
        sections: List[int] = list(scene['sections'])  # type: ignore[assignment]
        text_start = int(scene['text_start'])
        text_end = int(scene['text_end'])
        local_texts: List[Dict[str, object]] = scene['local_texts']  # type: ignore[assignment]
        offset_to_local_idx: Dict[int, int] = scene['offset_to_local_idx']  # type: ignore[assignment]
        raw_to_local_indices: Dict[bytes, List[int]] = {}
        text_to_local_indices: Dict[str, List[int]] = {}
        local_idx_to_text: Dict[int, str] = {}
        for local_text in local_texts:
            decoded_local_text = normalize_mgp_local_text_compare(
                decode_entry_bytes(bytes(local_text['raw']), decode_map)
            )
            local_text['decoded_text'] = decoded_local_text
            raw_to_local_indices.setdefault(bytes(local_text['raw']), []).append(int(local_text['local_idx']))
            text_to_local_indices.setdefault(decoded_local_text, []).append(int(local_text['local_idx']))
            local_idx_to_text[int(local_text['local_idx'])] = decoded_local_text

        replacements: Dict[int, bytes] = {}
        replacement_sources: Dict[int, int] = {}
        replacement_visibility: Dict[int, bool] = {}
        duplicate_local_records: List[bytes] = []
        duplicate_record_indices: Dict[Tuple[int, bytes], int] = {}
        duplicate_retarget_tasks: List[Dict[str, object]] = []
        repagination_tasks: List[Dict[str, object]] = []
        raw_scene_entry_group = list(scene_entries.get(scene_idx, []))
        raw_scene_entry_group.sort(key=lambda item: (item[0], item[1]))
        scene_entry_group_source: List[Tuple[int, Dict[str, object]]] = []
        seen_scene_entry_indices: Set[int] = set()
        for scene_entry_index, entry_offset, entry_info in raw_scene_entry_group:
            if scene_entry_index in seen_scene_entry_indices:
                raise_writeback_failure(
                    backup_path.name,
                    "MGP同一scene内scene_entry_index重复",
                    offset=entry_offset,
                    japanese=str(entry_info.get('text') or ""),
                    english=str(entry_info.get('english') or ""),
                )
            seen_scene_entry_indices.add(scene_entry_index)
            scene_entry_group_source.append((entry_offset, entry_info))
        region_next_visible_offset: Dict[int, int] = {}

        region_entry_groups: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
        for entry_offset, entry_info in scene_entry_group_source:
            entry_parts = entry_info.get('parts') or []
            if not entry_parts:
                continue
            region_start = entry_info.get('bytecode_region_start')
            region_end = entry_info.get('bytecode_region_end')
            first_part_offset = entry_parts[0].get('bytecode_offset')
            if (
                not isinstance(region_start, int)
                or isinstance(region_start, bool)
                or not isinstance(region_end, int)
                or isinstance(region_end, bool)
                or not isinstance(first_part_offset, int)
                or isinstance(first_part_offset, bool)
            ):
                continue
            region_entry_groups.setdefault((int(region_start), int(region_end)), []).append(
                (int(first_part_offset), int(entry_offset))
            )
        for grouped_entries in region_entry_groups.values():
            grouped_entries.sort(key=lambda item: (item[0], item[1]))
            for idx, (_, entry_offset) in enumerate(grouped_entries[:-1]):
                region_next_visible_offset[entry_offset] = grouped_entries[idx + 1][0]

        for offset, trans_info in scene_entry_group_source:
            parts = trans_info.get('parts') or []
            if parts:
                local_offsets = [int(part.get('offset', offset)) for part in parts]
            else:
                local_offsets = [int(offset)]

            scene_info = scene_search_info_by_idx.get(scene_idx)
            if scene_info is None:
                raise_writeback_failure(
                    backup_path.name,
                    "MGP scene 缺少精确绑定信息",
                    offset=offset,
                    japanese=str(trans_info.get('text') or ""),
                    english=str(trans_info.get('english') or ""),
                )
            bound = try_bind_entry_in_scene(
                scene_info,
                int(offset),
                trans_info,
                require_offset_match=True,
            )
            if bound is None:
                raise_writeback_failure(
                    backup_path.name,
                    "MGP local_text 精确映射失败",
                    offset=offset,
                    japanese=str(trans_info.get('text') or ""),
                    english=str(trans_info.get('english') or ""),
                )
            local_indices, leading_control_prefix_bytes = bound

            english = str(trans_info['english'])
            original_text = str(trans_info.get('text') or "")
            storage_english = english
            storage_original_text = original_text
            entry_parts = trans_info.get('parts') or []
            entry_pages = trans_info.get('pages') or []
            body_english = str(trans_info.get('body_english') or english)
            if leading_control_prefix_bytes > 0:
                storage_english = strip_leading_control_tags_from_first_line(
                    storage_english,
                    leading_control_prefix_bytes,
                )
                body_english = strip_leading_control_tags_from_first_line(
                    body_english,
                    leading_control_prefix_bytes,
                )
                storage_original_text = strip_leading_control_tags_from_first_line(
                    storage_original_text,
                    leading_control_prefix_bytes,
                )
            preferred_part_lines = trans_info.get('part_lines')
            exact_part_line_map = trans_info.get('part_line_map')
            normalized_part_line_map = normalize_part_line_map(exact_part_line_map, entry_parts)
            storage_jp_lines = trans_info.get('storage_jp_lines')
            storage_line_roles = trans_info.get('storage_line_roles')
            page_used_part_counts = None
            if backup_path.name.upper() == 'EVE.MGP':
                if len(entry_parts) > 1 and normalized_part_line_map is None:
                    raise_writeback_failure(
                        backup_path.name,
                        "EVE条目缺少精确part_line_map，拒绝猜测写回",
                        offset=offset,
                        japanese=original_text,
                        english=english,
                    )
                if entry_parts and normalized_part_line_map is not None:
                    if isinstance(preferred_part_lines, list):
                        expanded_part_lines = expand_mapped_part_lines_to_raw_parts(
                            preferred_part_lines,
                            entry_parts,
                            normalized_part_line_map,
                        )
                        if expanded_part_lines is None:
                            raise_writeback_failure(
                                backup_path.name,
                                "EVE条目part_lines与精确storage布局不一致",
                                offset=offset,
                                japanese=original_text,
                                english=english,
                            )
                        preferred_part_lines = expanded_part_lines
                    else:
                        expanded_part_lines = None
                        auto_storage_lines = build_eve_role_aligned_part_lines(
                            body_english,
                            storage_jp_lines,
                            storage_line_roles,
                        )
                        if auto_storage_lines is not None:
                            expanded_part_lines = expand_mapped_part_lines_to_raw_parts(
                                auto_storage_lines,
                                entry_parts,
                                normalized_part_line_map,
                            )
                        if expanded_part_lines is None:
                            expanded_part_lines = resolve_eve_page_layout_part_lines(
                                body_english,
                                entry_parts,
                                entry_pages,
                                normalized_part_line_map,
                                storage_jp_lines,
                                storage_line_roles,
                            )
                        if expanded_part_lines is None:
                            raise_writeback_failure(
                                backup_path.name,
                                "EVE条目缺少精确part_lines，当前中文行数不匹配精确页面布局",
                                offset=offset,
                                japanese=original_text,
                                english=english,
                            )
                        preferred_part_lines = expanded_part_lines
            encoded_lines, used_line_count, error = prepare_mgp_entry_payloads(
                storage_english,
                storage_original_text,
                len(local_indices),
                char_map,
                preferred_part_lines,
            )
            if encoded_lines is None:
                raise_writeback_failure(
                    backup_path.name,
                    error or 'MGP条目准备失败',
                    offset=offset,
                    japanese=original_text,
                    english=english,
                )

            resolved_lines, line_error = resolve_storage_lines(storage_english, preferred_part_lines)
            if resolved_lines is None:
                raise_writeback_failure(
                    backup_path.name,
                    line_error or 'MGP条目分行失败',
                    offset=offset,
                    japanese=original_text,
                    english=english,
                )
            lines_tokens = [tokenize_line(line) for line in resolved_lines]
            if (
                backup_path.name.upper() == 'EVE.MGP'
                and isinstance(preferred_part_lines, list)
                and len(preferred_part_lines) == len(entry_parts)
                and entry_pages
            ):
                page_used_part_counts = build_page_used_part_counts(lines_tokens, entry_pages)
            part_visibility = (
                build_page_part_visibility(entry_parts, entry_pages, page_used_part_counts)
                if page_used_part_counts is not None
                else None
            )

            for part_index, (local_idx, encoded) in enumerate(zip(local_indices, encoded_lines)):
                current_visible = True
                if part_visibility is not None and part_index < len(part_visibility):
                    current_visible = bool(part_visibility[part_index])
                source = replacement_sources.get(local_idx)
                if source is None or source == offset:
                    existing = replacements.get(local_idx)
                    if (
                        source == offset
                        and existing is not None
                        and existing != encoded
                    ):
                        existing_visible = replacement_visibility.get(local_idx, True)
                        if not current_visible and existing_visible:
                            continue
                        if current_visible and not existing_visible:
                            replacements[local_idx] = encoded
                            replacement_sources[local_idx] = offset
                            replacement_visibility[local_idx] = True
                            continue
                        if not current_visible and not existing_visible:
                            continue
                        current_part = (
                            entry_parts[part_index]
                            if isinstance(entry_parts, list) and part_index < len(entry_parts)
                            else None
                        )
                        if isinstance(current_part, dict):
                            duplicate_key = (int(local_idx), bytes(encoded))
                            duplicate_local_idx = duplicate_record_indices.get(duplicate_key)
                            if duplicate_local_idx is None:
                                duplicate_local_idx = len(local_texts) + len(duplicate_local_records)
                                duplicate_local_records.append(bytes(encoded))
                                duplicate_record_indices[duplicate_key] = duplicate_local_idx
                            duplicate_retarget_tasks.append({
                                'part': dict(current_part),
                                'new_local_idx': duplicate_local_idx,
                                'entry_offset': int(offset),
                                'japanese': original_text,
                                'english': english,
                            })
                            continue
                        raise_writeback_failure(
                            backup_path.name,
                            "同一local_text被同条目写成不同内容",
                            offset=offset,
                            japanese=original_text,
                            english=english,
                        )
                    replacements[local_idx] = encoded
                    replacement_sources[local_idx] = offset
                    replacement_visibility[local_idx] = current_visible

            bytecode_region_start = trans_info.get('bytecode_region_start')
            bytecode_region_end = trans_info.get('bytecode_region_end')
            needs_repagination = used_line_count < len(local_indices)
            if (
                isinstance(page_used_part_counts, list)
                and isinstance(entry_pages, list)
                and len(page_used_part_counts) == len(entry_pages)
            ):
                for page_idx, page in enumerate(entry_pages):
                    if not isinstance(page, dict):
                        continue
                    part_count = page.get('part_count')
                    if (
                        isinstance(part_count, int)
                        and not isinstance(part_count, bool)
                        and 0 <= int(page_used_part_counts[page_idx]) < part_count
                    ):
                        needs_repagination = True
                        break

            repagination_pages = entry_pages
            if needs_repagination and used_line_count < len(local_indices):
                repagination_pages = infer_hidden_mgp_page_groups(
                    backup_data,
                    entry_parts,
                    entry_pages,
                    bytecode_region_end,
                )
            if (
                needs_repagination
                and entry_parts
                and repagination_pages
                and isinstance(bytecode_region_start, int)
                and not isinstance(bytecode_region_start, bool)
                and isinstance(bytecode_region_end, int)
                and not isinstance(bytecode_region_end, bool)
            ):
                repagination_tasks.append({
                    'entry_offset': int(offset),
                    'parts': localize_mgp_parts(entry_parts, scene_start),
                    'pages': localize_mgp_pages(repagination_pages, scene_start),
                    'bytecode_region_start': int(bytecode_region_start) - scene_start,
                    'bytecode_region_end': int(bytecode_region_end) - scene_start,
                    'window_limit_end': (
                        int(region_next_visible_offset[int(offset)]) - scene_start
                        if int(offset) in region_next_visible_offset
                        else None
                    ),
                    'used_line_count': used_line_count,
                    'used_page_part_counts': page_used_part_counts,
                })

            applied += 1

        # Translate speaker name records by content matching
        for local_text in local_texts:
            local_idx = int(local_text['local_idx'])
            if local_idx in replacements:
                continue
            raw = bytes(local_text['raw'])
            cn_text = _SPEAKER_RAW_TO_CN.get(raw)
            if cn_text is None:
                continue
            try:
                encoded = encode_writeback_text(cn_text, char_map)
            except KeyError:
                continue
            if len(encoded) + 1 <= 0xFF:
                replacements[local_idx] = encoded

        if backup_path.name.upper() != 'EVE.MGP':
            patch_generic_exact_mgp_slots(
                replacements,
                local_texts,
                char_map,
                decode_map,
            )

        new_records: List[bytes] = []
        for local_text in local_texts:
            local_idx = int(local_text['local_idx'])
            new_records.append(replacements.get(local_idx, bytes(local_text['raw'])))
        new_records.extend(duplicate_local_records)

        lengths: List[int] = []
        total_bytes = 0
        for record in new_records:
            record_size = len(record) + 1
            if record_size > 0xFF:
                raise_writeback_failure(
                    backup_path.name,
                    "MGP文本记录超过255字节",
                    offset=scene_start,
                )
            lengths.append(record_size)
            total_bytes += record_size

        new_text_section = bytearray()
        new_text_section.extend(struct.pack('<H', len(new_records)))
        new_text_section.extend(bytes(lengths))
        new_text_section.extend(struct.pack('<H', total_bytes))
        for record in new_records:
            new_text_section.extend(record)
            new_text_section.append(0x00)

        new_nested = bytearray()
        new_nested.extend(nested[:text_start])
        new_nested.extend(new_text_section)
        new_nested.extend(nested[text_end:])
        text_size_delta = len(new_text_section) - (text_end - text_start)
        sections[2] = text_start + len(new_text_section)
        sections[3] += text_size_delta
        struct.pack_into('<4I', new_nested, 2, *sections)

        scene_data = bytearray()
        scene_data.extend(scene_prefix)
        scene_data.extend(new_nested)

        for task in duplicate_retarget_tasks:
            if patch_mgp_event_local_idx(
                scene_data,
                scene_start,
                task['part'],  # type: ignore[arg-type]
                int(task['new_local_idx']),
            ):
                continue
            raise_writeback_failure(
                backup_path.name,
                "重复local_text改写失败：无法重定向bytecode引用",
                offset=int(task['entry_offset']),
                japanese=str(task.get('japanese') or ""),
                english=str(task.get('english') or ""),
            )

        planned_rewrites: List[Dict[str, object]] = []
        label_defs: List[Tuple[int, bytes]] = []
        planning_scene = bytearray(scene_data)
        sorted_tasks = sorted(
            repagination_tasks,
            key=lambda task: (
                int(task['bytecode_region_start']),
                int(task['parts'][0].get('bytecode_offset', task['bytecode_region_start']))
                if task['parts']  # type: ignore[index]
                else int(task['bytecode_region_start']),
                int(task['entry_offset']),
            ),
        )
        for task in sorted_tasks:
            current_task = relocate_mgp_task_to_current_scene(planning_scene, task)
            window_limit_end = (
                int(current_task['window_limit_end'])
                if isinstance(current_task.get('window_limit_end'), int)
                and not isinstance(current_task.get('window_limit_end'), bool)
                else None
            )
            used_page_part_counts = task.get('used_page_part_counts')
            plan = None
            if isinstance(used_page_part_counts, list) and used_page_part_counts:
                plan = plan_mgp_controlflow_rewrite_by_page_counts(
                    planning_scene,
                    current_task['parts'],  # type: ignore[arg-type]
                    current_task['pages'],  # type: ignore[arg-type]
                    int(current_task['bytecode_region_start']),
                    int(current_task['bytecode_region_end']),
                    [int(value) for value in used_page_part_counts],
                    window_limit_end=window_limit_end,
                )
            if not plan:
                plan = plan_mgp_controlflow_rewrite(
                    planning_scene,
                    current_task['parts'],  # type: ignore[arg-type]
                    current_task['pages'],  # type: ignore[arg-type]
                    int(current_task['bytecode_region_start']),
                    int(current_task['bytecode_region_end']),
                    int(task['used_line_count']),
                    window_limit_end=window_limit_end,
                )
            if not plan:
                continue
            task_plan = dict(task)
            task_plan['plan'] = plan
            jump_source = plan.get('jump_source')
            jump_target = plan.get('jump_target')
            direct_terminal_jump = False
            if (
                isinstance(jump_source, int)
                and not isinstance(jump_source, bool)
                and isinstance(jump_target, int)
                and not isinstance(jump_target, bool)
                and 0 <= int(jump_target)
                and int(jump_target) + 3 <= len(planning_scene)
                and bytes(planning_scene[int(jump_target):int(jump_target) + 3]) == b'\x03\xff\xff'
            ):
                direct_terminal_jump = True
                task_plan['direct_terminal_jump'] = True
            elif jump_source is not None and jump_target is not None:
                target_nested_offset = int(jump_target) - len(scene_prefix)
                if target_nested_offset >= 0:
                    label_name = f"__AUTO_SKIP_{int(task['entry_offset'])}__".encode('ascii')
                    task_plan['label_def_index'] = len(label_defs)
                    label_defs.append((target_nested_offset, label_name))
            planned_rewrites.append(task_plan)
            planning_scene[int(plan['window_start']):int(plan['window_end'])] = bytes(plan['rewritten'])
            if isinstance(jump_source, int) and not isinstance(jump_source, bool):
                if direct_terminal_jump:
                    planning_scene[jump_source:jump_source + 3] = b'\x03\xff\xff'
                else:
                    planning_scene[jump_source:jump_source + 3] = b'\x11\xff\xff'

        if label_defs:
            scene_data, sections, label_indices = append_mgp_scene_labels(
                scene_data,
                len(scene_prefix),
                sections,
                label_defs,
            )
            for task_plan in planned_rewrites:
                label_def_index = task_plan.get('label_def_index')
                if isinstance(label_def_index, int) and 0 <= label_def_index < len(label_indices):
                    task_plan['label_idx'] = label_indices[label_def_index]
                elif isinstance(label_def_index, int):
                    task_plan['skip_rewrite'] = True

        for task_plan in planned_rewrites:
            if bool(task_plan.get('skip_rewrite')):
                continue
            plan = task_plan.get('plan')
            if not isinstance(plan, dict):
                continue
            window_start = int(plan['window_start'])
            window_end = int(plan['window_end'])
            scene_data[window_start:window_end] = bytes(plan['rewritten'])
            jump_source = plan.get('jump_source')
            label_idx = task_plan.get('label_idx')
            if (
                isinstance(jump_source, int)
                and not isinstance(jump_source, bool)
            ):
                if bool(task_plan.get('direct_terminal_jump')):
                    scene_data[jump_source:jump_source + 3] = b'\x03\xff\xff'
                elif isinstance(label_idx, int) and not isinstance(label_idx, bool):
                    scene_data[jump_source:jump_source + 3] = b'\x11' + struct.pack('<H', label_idx)

        rebuilt_scenes.append(bytes(scene_data))

    rebuilt = bytearray(header_bytes)
    updated_scene_offsets = list(raw_scene_offsets)
    cursor = header_end
    for scene_idx, scene_bytes in enumerate(rebuilt_scenes):
        table_idx = scene_table_indices[scene_idx]
        updated_scene_offsets[table_idx] = cursor
        struct.pack_into('<I', rebuilt, 4 + table_idx * 4, cursor)
        rebuilt.extend(scene_bytes)
        cursor += len(scene_bytes)

    return bytes(rebuilt), applied, preserved, skipped, overflow_items


def _jp_uses_rl_speaker_indent(japanese: str) -> bool:
    if '\n' not in japanese:
        return False
    lines = japanese.split('\n')
    return any(line.startswith('\u3000') for line in lines[1:] if line)


def _add_rl_speaker_indent(english: str, japanese: str) -> str:
    """Add fullwidth space indentation to RL continuation lines.

    RL.mgp text uses the format 「speaker「dialogue」where continuation lines
    after \\n must be indented with fullwidth spaces matching the speaker
    prefix width (speaker name + 「).  The original binary has these spaces
    but extraction strips them; this function restores them at write-back time.
    """
    if '「' not in english or '\n' not in english:
        return english
    if not _jp_uses_rl_speaker_indent(japanese):
        return english
    first_bracket = english.index('「')
    speaker_width = first_bracket + 1  # includes the 「
    if speaker_width < 2 or speaker_width > 8:
        return english
    spaces = '\u3000' * speaker_width
    lines = english.split('\n')
    result = [lines[0]]
    for line in lines[1:]:
        if line and not line.startswith('\u3000'):
            result.append(spaces + line)
        else:
            result.append(line)
    return '\n'.join(result)


def apply_json_to_rl_mgp(
    backup_path: Path,
    offset_map: Dict[int, Dict[str, object]],
    char_map: Dict[str, bytes],
) -> Tuple[bytes, int, int, int, list]:
    """
    Apply translations to RL.mgp using scene-based text region rebuild.

    Unlike the old grouped-entry approach (which wrote CN text as a sequential
    blob ignoring per-record boundaries), this function rebuilds each scene's
    text section record-by-record, matching the length table the game uses to
    read text entries.
    """
    backup_data = backup_path.read_bytes()
    layout = build_mgp_layout(backup_data)
    scene_offsets: List[int] = layout['scene_offsets']  # type: ignore[assignment]
    scene_table_indices: List[int] = layout['scene_table_indices']  # type: ignore[assignment]
    raw_scene_offsets: List[int] = list(layout['raw_scene_offsets'])  # type: ignore[assignment]
    scenes: List[Dict[str, object]] = layout['scenes']  # type: ignore[assignment]
    header_bytes: bytes = layout['header_bytes']  # type: ignore[assignment]
    header_end: int = int(layout['header_end'])
    decode_map = resolve_original_decode_map(char_map)

    # Build per-scene entry lists keyed by scene index
    scene_entries: Dict[int, List[Tuple[int, Dict[str, object]]]] = {}
    for offset, trans_info in sorted(offset_map.items()):
        scene_idx = bisect_right(scene_offsets, offset) - 1
        if scene_idx < 0 or scene_idx >= len(scenes):
            raise_writeback_failure(
                backup_path.name,
                "RL条目未命中任何scene",
                offset=offset,
                japanese=str(trans_info.get('text') or ""),
                english=str(trans_info.get('english') or ""),
            )
        scene_entries.setdefault(scene_idx, []).append((offset, trans_info))

    rebuilt_scenes: List[bytes] = []
    applied = 0
    preserved = 0
    skipped = 0
    overflow_items: List[object] = []

    for scene in scenes:
        scene_idx = int(scene['scene_idx'])
        scene_start = int(scene['scene_start'])
        if not bool(scene.get('parsed')):
            if scene_entries.get(scene_idx):
                first_offset, first_info = scene_entries[scene_idx][0]
                raise_writeback_failure(
                    backup_path.name,
                    "RL scene未解析，无法安全写回",
                    offset=first_offset,
                    japanese=str(first_info.get('text') or ""),
                    english=str(first_info.get('english') or ""),
                )
            rebuilt_scenes.append(bytes(scene['raw_scene']))
            continue

        scene_prefix: bytes = scene['scene_prefix']  # type: ignore[assignment]
        nested: bytes = scene['nested']  # type: ignore[assignment]
        sections: List[int] = list(scene['sections'])  # type: ignore[assignment]
        text_start = int(scene['text_start'])
        text_end = int(scene['text_end'])
        local_texts: List[Dict[str, object]] = scene['local_texts']  # type: ignore[assignment]

        replacements: Dict[int, bytes] = {}

        for offset, trans_info in scene_entries.get(scene_idx, []):
            original_text = str(trans_info.get('text') or "")
            english = _add_rl_speaker_indent(str(trans_info['english']), original_text)
            part_lines = trans_info.get('part_lines')
            entry_length = int(trans_info.get('length') or 0)

            if english == original_text:
                applied += 1
                continue

            # Find which records this entry spans.
            # Entry offset may be *inside* a record due to 0x81XX prefix bytes
            # that were skipped during extraction. Use overlap detection.
            entry_start = offset
            entry_end = offset + entry_length if entry_length > 0 else offset + 1
            entry_records: List[Dict[str, object]] = []
            first_record_prefix: bytes = b""
            for lt in local_texts:
                lt_offset = int(lt['offset'])
                lt_raw_len = len(lt['raw'])
                lt_record_end = lt_offset + lt_raw_len + 1  # +1 for null terminator
                # Check overlap: record range [lt_offset, lt_record_end) vs entry range [entry_start, entry_end)
                if lt_offset < entry_end and lt_record_end > entry_start:
                    if lt_offset < entry_start and not entry_records:
                        # This record starts before the entry — it has a prefix
                        # (e.g. 0x81XX chars like … 「 etc.)
                        prefix_len = entry_start - lt_offset
                        first_record_prefix = bytes(lt['raw'][:prefix_len])
                    entry_records.append(lt)

            if not entry_records:
                raise_writeback_failure(
                    backup_path.name,
                    "RL条目未匹配到任何scene record",
                    offset=offset,
                    japanese=original_text,
                    english=english,
                )

            record_count = len(entry_records)

            # Resolve storage lines
            lines, line_error = resolve_storage_lines(english, part_lines)
            if lines is None:
                raise_writeback_failure(
                    backup_path.name,
                    line_error or "RL行解析失败",
                    offset=offset,
                    japanese=original_text,
                    english=english,
                )

            # Tokenize and merge control tokens
            lines_tokens = [tokenize_line(line) for line in lines]
            lines_tokens = merge_original_control_tokens(original_text, lines_tokens)

            # Encode each line
            encoded_lines: List[bytes] = []
            for tokens in lines_tokens:
                try:
                    encoded = encode_tokens(tokens, char_map)
                except KeyError as exc:
                    raise_writeback_failure(
                        backup_path.name,
                        f"缺失字符: {exc.args[0]}",
                        offset=offset,
                        japanese=original_text,
                        english=english,
                    )
                encoded_lines.append(encoded)

            # Prepend preserved prefix bytes to the first encoded line
            if first_record_prefix and encoded_lines:
                encoded_lines[0] = first_record_prefix + encoded_lines[0]

            # Map encoded lines to records
            if len(encoded_lines) > record_count:
                # More lines than records: merge extra lines into last record
                merged_last = encoded_lines[record_count - 1]
                for extra in encoded_lines[record_count:]:
                    merged_last = merged_last + b'\x00' + extra
                encoded_lines = encoded_lines[:record_count - 1] + [merged_last]

            # Pad with empty content (null terminator only) if fewer lines than records.
            while len(encoded_lines) < record_count:
                encoded_lines.append(b"")

            # Check each record fits in 255 bytes
            for idx, encoded in enumerate(encoded_lines):
                record_size = len(encoded) + 1  # +1 for null terminator
                if record_size > 0xFF:
                    raise_writeback_failure(
                        backup_path.name,
                        "RL单条记录超过255字节",
                        offset=offset,
                        japanese=original_text,
                        english=english,
                    )

            # Store replacements keyed by local_idx
            for idx, record in enumerate(entry_records):
                local_idx = int(record['local_idx'])
                replacements[local_idx] = encoded_lines[idx]

            applied += 1

        patch_rl_scene_exact_groups(replacements, local_texts, char_map, decode_map)

        # Apply fallback translations for uncovered standalone labels
        for local_text in local_texts:
            local_idx = int(local_text['local_idx'])
            if local_idx in replacements:
                continue
            raw = bytes(local_text['raw'])
            try:
                jp_text = raw.decode('cp932')
            except (UnicodeDecodeError, ValueError):
                continue
            cn_text = RL_RECORD_LABEL_TRANSLATIONS.get(jp_text)
            if cn_text is None:
                continue
            try:
                encoded = encode_writeback_text(cn_text, char_map)
            except KeyError:
                continue
            if len(encoded) + 1 <= 0xFF:
                replacements[local_idx] = encoded

        # Translate speaker name records by content matching
        for local_text in local_texts:
            local_idx = int(local_text['local_idx'])
            if local_idx in replacements:
                continue
            raw = bytes(local_text['raw'])
            cn_text = _SPEAKER_RAW_TO_CN.get(raw)
            if cn_text is None:
                continue
            try:
                encoded = encode_writeback_text(cn_text, char_map)
            except KeyError:
                continue
            if len(encoded) + 1 <= 0xFF:
                replacements[local_idx] = encoded

        # Rebuild text section (same logic as apply_json_to_mgp)
        new_records: List[bytes] = []
        for local_text in local_texts:
            local_idx = int(local_text['local_idx'])
            new_records.append(replacements.get(local_idx, bytes(local_text['raw'])))

        lengths: List[int] = []
        total_bytes = 0
        for record in new_records:
            record_size = len(record) + 1
            if record_size > 0xFF:
                raise_writeback_failure(
                    backup_path.name,
                    "RL文本记录超过255字节",
                    offset=scene_start,
                )
            lengths.append(record_size)
            total_bytes += record_size

        new_text_section = bytearray()
        new_text_section.extend(struct.pack('<H', len(new_records)))
        new_text_section.extend(bytes(lengths))
        new_text_section.extend(struct.pack('<H', total_bytes))
        for record in new_records:
            new_text_section.extend(record)
            new_text_section.append(0x00)

        new_nested = bytearray()
        new_nested.extend(nested[:text_start])
        new_nested.extend(new_text_section)
        new_nested.extend(nested[text_end:])
        text_size_delta = len(new_text_section) - (text_end - text_start)
        sections[2] = text_start + len(new_text_section)
        sections[3] += text_size_delta
        struct.pack_into('<4I', new_nested, 2, *sections)

        scene_data = bytearray()
        scene_data.extend(scene_prefix)
        scene_data.extend(new_nested)

        rebuilt_scenes.append(bytes(scene_data))

    # Reassemble file with updated pointer table
    rebuilt = bytearray(header_bytes)
    cursor = header_end
    for scene_idx, scene_bytes in enumerate(rebuilt_scenes):
        table_idx = scene_table_indices[scene_idx]
        struct.pack_into('<I', rebuilt, 4 + table_idx * 4, cursor)
        rebuilt.extend(scene_bytes)
        cursor += len(scene_bytes)

    # Apply RL-specific post-patches on the final data
    data = bytearray(rebuilt)
    patch_rl_hidden_labels(data, char_map)

    return bytes(data), applied, preserved, skipped, overflow_items


def slot_has_sjis_text(slot_bytes: bytes) -> bool:
    """粗略判断槽位是否包含SJIS文本"""
    i = 0
    while i < len(slot_bytes) - 1:
        b1 = slot_bytes[i]
        b2 = slot_bytes[i + 1]
        if ((0x81 <= b1 <= 0x9F) or (0xE0 <= b1 <= 0xFC)) and (
            (0x40 <= b2 <= 0x7E) or (0x80 <= b2 <= 0xFC)
        ):
            return True
        i += 1
    return False


def parse_region_slots(region: bytes) -> List[Tuple[int, int, bool]]:
    """
    解析区域结构，按 0x00 和 FF 控制码分割文本槽位。

    对于缺少 `parts` 的复杂条目，FF 控制码必须留在 gap 里，不能混进
    可写文本 span；否则写回时只能整段跳过。
    """
    slots: List[Tuple[int, int, bool]] = []
    i = 0
    slot_start: Optional[int] = None

    def flush(end: int) -> None:
        nonlocal slot_start
        if slot_start is None or end <= slot_start:
            return
        slot_bytes = region[slot_start:end]
        is_control_only = not slot_has_sjis_text(slot_bytes)
        slots.append((slot_start, end, is_control_only))
        slot_start = None

    while i < len(region):
        if region[i] == 0x00:
            flush(i)
            i += 1
            continue
        if region[i] == 0xFF and i + 1 < len(region):
            flush(i)
            i += 2
            continue
        if slot_start is None:
            slot_start = i
        i += 1
    flush(len(region))
    return slots


def calc_length_from_parts(parts: List[dict]) -> int:
    """Derive the merged entry length from extractor-provided text parts."""
    if not parts:
        return 0
    first = parts[0]
    last = parts[-1]
    first_offset = int(first.get('offset', 0))
    last_offset = int(last.get('offset', 0))
    last_length = int(last.get('length', 0))
    if last_offset < first_offset or last_length <= 0:
        return 0
    return last_offset + last_length - first_offset


def build_text_spans(
    offset: int,
    length: int,
    parts: Optional[List[dict]],
    backup_data: bytes,
) -> List[Tuple[int, int]]:
    """
    Build relative writable text spans for an entry.

    The extractor's `parts` already describe text-only chunks. Using them avoids
    corrupting separator/control bytes that live between chunks.
    """
    if parts:
        spans: List[Tuple[int, int]] = []
        for part in parts:
            part_offset = int(part.get('offset', offset))
            part_length = int(part.get('length', 0))
            if part_length <= 0:
                continue
            rel_start = part_offset - offset
            rel_end = rel_start + part_length
            if rel_start < 0 or rel_end > length:
                continue
            spans.append((rel_start, rel_end))
        if spans:
            return spans

    region = backup_data[offset:offset + length]
    slots = parse_region_slots(region)
    return [(start, end) for start, end, is_control in slots if not is_control]


def extend_part_end_over_zero_padding(
    backup_data: bytes,
    part_end: int,
    next_boundary: int,
) -> int:
    """
    Extend a part through trailing zero padding.

    Extracted `part.length` is often just the visible text byte length. The real
    writable slot can continue through consecutive 0x00 padding up to the next
    part or the next non-zero byte.
    """
    end = part_end
    limit = min(max(next_boundary, part_end), len(backup_data))
    while end < limit and backup_data[end] == 0x00:
        end += 1
    return end


def build_absolute_text_spans(
    offset: int,
    length: int,
    parts: Optional[List[dict]],
    backup_data: bytes,
) -> List[Tuple[int, int]]:
    if parts:
        spans: List[Tuple[int, int]] = []
        for idx, part in enumerate(parts):
            part_offset = int(part.get('offset', offset))
            part_length = int(part.get('length', 0))
            if part_length <= 0:
                continue
            part_end = part_offset + part_length
            if idx + 1 < len(parts):
                next_boundary = int(parts[idx + 1].get('offset', part_end))
            else:
                next_boundary = len(backup_data)
            span_end = extend_part_end_over_zero_padding(
                backup_data,
                part_end,
                next_boundary,
            )
            spans.append((part_offset, span_end))
        if spans:
            return spans

    return [
        (offset + rel_start, offset + rel_end)
        for rel_start, rel_end in build_text_spans(offset, length, None, backup_data)
    ]


def build_page_span_groups(
    spans: List[Tuple[int, int]],
    pages: Optional[List[dict]],
) -> Optional[List[List[Tuple[int, int]]]]:
    """
    Build page-level span groups from extractor metadata.

    One extracted entry is one logical window block. `spans` are the physical
    writable line slots; `pages` says which spans belong to each page inside
    that window. Keeping this explicit prevents future code from treating page
    gaps as ordinary line gaps.
    """
    if not pages:
        return None

    grouped: List[List[Tuple[int, int]]] = []
    for page in pages:
        if not isinstance(page, dict):
            return None
        part_start = page.get('part_start')
        part_count = page.get('part_count')
        if (
            not isinstance(part_start, int)
            or isinstance(part_start, bool)
            or not isinstance(part_count, int)
            or isinstance(part_count, bool)
            or part_start < 0
            or part_count <= 0
            or part_start + part_count > len(spans)
        ):
            return None
        grouped.append(spans[part_start:part_start + part_count])

    flat_len = sum(len(group) for group in grouped)
    if flat_len != len(spans):
        return None
    return grouped


def encode_token(token: Tuple[str, object], char_map: Dict[str, bytes]) -> bytes:
    """Encode one token as bytes, preserving <XX> controls as raw bytes."""
    kind, val = token
    if kind == "ctrl":
        return bytes([int(val) & 0xFF])

    ch = normalize_char(str(val))
    encoded = char_map.get(ch, b'')
    if not encoded:
        raise KeyError(ch)
    return encoded


def clear_spans(region: bytearray, spans: List[Tuple[int, int]]) -> None:
    for span_start, span_end in spans:
        for idx in range(span_start, span_end):
            region[idx] = 0x00


def spans_contain_ff(raw_region: bytes, spans: List[Tuple[int, int]]) -> bool:
    for span_start, span_end in spans:
        if 0xFF in raw_region[span_start:span_end]:
            return True
    return False


def stringify_tokens(tokens: List[Tuple[str, object]], normalize_visible: bool = False) -> str:
    out: List[str] = []
    for kind, val in tokens:
        if kind == "ctrl":
            out.append(f"<{int(val) & 0xFF:02X}>")
        else:
            ch = str(val)
            out.append(normalize_char(ch) if normalize_visible else ch)
    return ''.join(out)


def visible_token_len(tokens: List[Tuple[str, object]]) -> int:
    return sum(1 for kind, _ in tokens if kind != "ctrl")


def is_short_ui_label(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    if ORPHAN_TAIL_PARTICLE_RE.fullmatch(stripped):
        return False
    if RL_SPEAKER_LINE_RE.match(stripped):
        return False
    if any(ch in stripped for ch in "「」？！?!。．…，、；：:"):
        return False
    return len(stripped) <= 6


def can_merge_orphan_tail_line(
    left_tokens: List[Tuple[str, object]],
    right_tokens: List[Tuple[str, object]],
    width: int,
) -> bool:
    left_text = stringify_tokens(left_tokens, normalize_visible=False).strip()
    right_text = stringify_tokens(right_tokens, normalize_visible=False).strip()
    if not left_text or not right_text:
        return False
    if not ORPHAN_TAIL_PARTICLE_RE.fullmatch(right_text):
        return False
    if visible_token_len(left_tokens) <= 2:
        return False
    return visible_token_len(left_tokens) + visible_token_len(right_tokens) <= width


def compact_orphan_tail_lines(
    lines_tokens: List[List[Tuple[str, object]]],
    width: int,
) -> List[List[Tuple[str, object]]]:
    if len(lines_tokens) <= 1:
        return lines_tokens

    compacted: List[List[Tuple[str, object]]] = []
    for tokens in lines_tokens:
        if compacted and can_merge_orphan_tail_line(compacted[-1], tokens, width):
            compacted[-1].extend(tokens)
            continue
        compacted.append(list(tokens))
    return compacted


def compact_orphan_tail_lines_by_pages(
    lines_tokens: List[List[Tuple[str, object]]],
    page_span_groups: Optional[List[List[Tuple[int, int]]]],
    width: int,
) -> List[List[Tuple[str, object]]]:
    """
    Keep orphan-tail compaction inside one page only.

    Once extractor metadata tells us where page boundaries are, merging a short
    tail line backward across two pages is garbage: it rewrites visible page flow
    into a single longer page. If the translator did not provide explicit
    per-part layout, the only safe default is to stop compaction at page edges.
    """
    if not page_span_groups:
        return compact_orphan_tail_lines(lines_tokens, width)

    compacted: List[List[Tuple[str, object]]] = []
    line_idx = 0
    for group in page_span_groups:
        page_line_count = len(group)
        if page_line_count <= 0:
            continue
        page_lines = lines_tokens[line_idx:line_idx + page_line_count]
        if page_lines:
            compacted.extend(compact_orphan_tail_lines(page_lines, width))
        line_idx += page_line_count

    if line_idx < len(lines_tokens):
        compacted.extend(compact_orphan_tail_lines(lines_tokens[line_idx:], width))
    return compacted


def used_storage_line_count(lines_tokens: List[List[Tuple[str, object]]]) -> int:
    """
    Count storage lines up to the last non-empty translated line.

    Trailing empty lines only exist to pad unused original parts. Treating them
    as real visible lines would keep garbage tail pages alive.
    """
    for idx in range(len(lines_tokens) - 1, -1, -1):
        if stringify_tokens(lines_tokens[idx], normalize_visible=False).strip(" \t\u3000"):
            return idx + 1
    return 0


def _decode_event_raw(raw_hex: object, expected_length: int) -> Optional[bytes]:
    if not isinstance(raw_hex, str) or not raw_hex:
        return None
    try:
        raw = bytes.fromhex(raw_hex)
    except ValueError:
        return None
    if len(raw) != expected_length:
        return None
    return raw


def _build_mgp_bytecode_layout(
    data: bytearray,
    parts: Sequence[dict],
    pages: Sequence[dict],
    bytecode_region_start: Optional[int],
    bytecode_region_end: Optional[int],
    window_limit_end: Optional[int] = None,
) -> Optional[dict]:
    if not parts or not pages:
        return None

    covered_parts: List[int] = []
    for page in pages:
        if not isinstance(page, dict):
            return None
        part_start = page.get('part_start')
        part_count = page.get('part_count')
        if (
            not isinstance(part_start, int)
            or isinstance(part_start, bool)
            or not isinstance(part_count, int)
            or isinstance(part_count, bool)
            or part_start < 0
            or part_count <= 0
            or part_start + part_count > len(parts)
        ):
            return None
        covered_parts.extend(range(part_start, part_start + part_count))
    if covered_parts != list(range(len(parts))):
        return None

    events: List[dict] = []
    for part_idx, part in enumerate(parts):
        bytecode_offset = part.get('bytecode_offset')
        bytecode_length = part.get('bytecode_length')
        bytecode_kind = part.get('bytecode_kind')
        bytecode_raw = _decode_event_raw(part.get('bytecode_raw'), int(bytecode_length or 0))
        if (
            not isinstance(bytecode_offset, int)
            or isinstance(bytecode_offset, bool)
            or not isinstance(bytecode_length, int)
            or isinstance(bytecode_length, bool)
            or bytecode_length <= 0
            or bytecode_kind not in ('text', 'speaker')
            or bytecode_raw is None
        ):
            return None
        events.append({
            'kind': 'part',
            'part_index': part_idx,
            'offset': bytecode_offset,
            'length': bytecode_length,
            'event_raw': bytecode_raw,
        })

    total_pages = len(pages)
    for page_idx, page in enumerate(pages):
        marker_offset = page.get('marker_offset')
        if marker_offset is None:
            continue

        marker_length = page.get('marker_length', 5)
        marker_raw = _decode_event_raw(page.get('marker_raw'), int(marker_length or 0))
        if (
            not isinstance(marker_offset, int)
            or isinstance(marker_offset, bool)
            or not isinstance(marker_length, int)
            or isinstance(marker_length, bool)
            or marker_length <= 0
            or marker_raw is None
        ):
            return None

        events.append({
            'kind': 'marker',
            'page_index': page_idx,
            'offset': marker_offset,
            'length': marker_length,
            'event_raw': marker_raw,
            'is_tail': page_idx == total_pages - 1,
        })

    if not events:
        return None

    events.sort(key=lambda event: int(event['offset']))
    window_start = int(events[0]['offset'])
    last_event_end = max(int(event['offset']) + int(event['length']) for event in events)

    if bytecode_region_start is not None:
        if (
            not isinstance(bytecode_region_start, int)
            or isinstance(bytecode_region_start, bool)
            or bytecode_region_start > window_start
        ):
            return None
    effective_region_end = bytecode_region_end
    if (
        window_limit_end is not None
        and isinstance(window_limit_end, int)
        and not isinstance(window_limit_end, bool)
    ):
        if window_limit_end < last_event_end:
            return None
        if effective_region_end is None or window_limit_end < effective_region_end:
            effective_region_end = int(window_limit_end)

    if effective_region_end is not None:
        if (
            not isinstance(effective_region_end, int)
            or isinstance(effective_region_end, bool)
            or effective_region_end < last_event_end
        ):
            return None
    window_end = last_event_end

    blocks: List[dict] = []
    for idx, event in enumerate(events):
        next_offset = int(events[idx + 1]['offset']) if idx + 1 < len(events) else window_end
        event_offset = int(event['offset'])
        event_end = event_offset + int(event['length'])
        if next_offset < event_end:
            return None
        raw_block = bytes(data[event_offset:next_offset])
        if len(raw_block) < int(event['length']):
            return None
        if raw_block[:int(event['length'])] != event['event_raw']:
            return None
        block = dict(event)
        block['raw'] = raw_block
        blocks.append(block)

    part_blocks = [block for block in blocks if block['kind'] == 'part']
    marker_blocks = [block for block in blocks if block['kind'] == 'marker']
    if [int(block['part_index']) for block in part_blocks] != list(range(len(parts))):
        return None

    return {
        'window_start': window_start,
        'window_end': window_end,
        'part_blocks': part_blocks,
        'marker_blocks': marker_blocks,
    }


def parse_mgp_scene_label_meta(nested: bytes, sections: Sequence[int]) -> Optional[dict]:
    meta_start = int(sections[0])
    meta_end = int(sections[1])
    if meta_end < meta_start or meta_end > len(nested):
        return None
    meta = nested[meta_start:meta_end]
    if len(meta) < 6:
        return None

    label_count = struct.unpack_from('<H', meta, 0)[0]
    table_span = struct.unpack_from('<H', meta, 2)[0]
    if table_span != label_count * 4:
        return None

    offsets_start = 4
    lengths_start = offsets_start + table_span
    lengths_end = lengths_start + label_count
    if lengths_end + 2 > len(meta):
        return None

    label_bytes = struct.unpack_from('<H', meta, lengths_end)[0]
    labels_start = lengths_end + 2
    if labels_start + label_bytes != len(meta):
        return None

    label_offsets = [
        struct.unpack_from('<I', meta, offsets_start + idx * 4)[0]
        for idx in range(label_count)
    ]
    label_lengths = list(meta[lengths_start:lengths_end])
    raw_labels = bytes(meta[labels_start:])
    return {
        'label_offsets': label_offsets,
        'label_lengths': label_lengths,
        'raw_labels': raw_labels,
    }


def build_mgp_scene_label_meta(label_meta: dict) -> bytes:
    label_offsets = list(label_meta['label_offsets'])
    label_lengths = bytes(label_meta['label_lengths'])
    raw_labels = bytes(label_meta['raw_labels'])
    meta = bytearray()
    meta.extend(struct.pack('<H', len(label_offsets)))
    meta.extend(struct.pack('<H', len(label_offsets) * 4))
    for label_offset in label_offsets:
        meta.extend(struct.pack('<I', int(label_offset)))
    meta.extend(label_lengths)
    meta.extend(struct.pack('<H', len(raw_labels)))
    meta.extend(raw_labels)
    return bytes(meta)


def append_mgp_scene_labels(
    scene_data: bytearray,
    nested_offset: int,
    sections: List[int],
    label_defs: Sequence[Tuple[int, bytes]],
) -> Tuple[bytearray, List[int], List[int]]:
    if not label_defs:
        return scene_data, sections, []

    nested = bytes(scene_data[nested_offset:])
    label_meta = parse_mgp_scene_label_meta(nested, sections)
    if label_meta is None:
        return scene_data, sections, []

    meta_start = int(sections[0])
    meta_end = int(sections[1])
    label_offsets = list(label_meta['label_offsets'])
    label_lengths = list(label_meta['label_lengths'])
    raw_labels = bytearray(label_meta['raw_labels'])
    label_indices: List[int] = []

    for target_offset, raw_name in label_defs:
        label_indices.append(len(label_offsets))
        label_offsets.append(int(target_offset))
        label_lengths.append(len(raw_name))
        raw_labels.extend(raw_name)

    new_meta = build_mgp_scene_label_meta({
        'label_offsets': label_offsets,
        'label_lengths': label_lengths,
        'raw_labels': bytes(raw_labels),
    })
    meta_delta = len(new_meta) - (meta_end - meta_start)

    new_sections = list(sections)
    new_sections[1] += meta_delta
    new_sections[2] += meta_delta
    new_sections[3] += meta_delta

    new_nested = bytearray()
    new_nested.extend(nested[:meta_start])
    new_nested.extend(new_meta)
    new_nested.extend(nested[meta_end:])
    struct.pack_into('<4I', new_nested, 2, *new_sections)

    new_scene = bytearray()
    new_scene.extend(scene_data[:nested_offset])
    new_scene.extend(new_nested)
    return new_scene, new_sections, label_indices


def _assign_mgp_marker_batches(
    marker_blocks: Sequence[dict],
    marker_positions: Sequence[int],
    used_part_count: int,
    reserve_terminal_marker: bool,
    target_internal_markers: int,
) -> Optional[Dict[int, List[dict]]]:
    if not marker_blocks or len(marker_positions) != len(marker_blocks):
        return None

    markers_by_position: Dict[int, List[dict]] = {}
    if not reserve_terminal_marker:
        for position, block in zip(marker_positions, marker_blocks):
            markers_by_position.setdefault(position, []).append(block)
        tail_batch = markers_by_position.get(max(marker_positions, default=0))
        if tail_batch and len(tail_batch) > 1:
            tail_block = next((block for block in tail_batch if bool(block.get('is_tail'))), None)
            if tail_block is not None:
                markers_by_position[max(marker_positions)] = [tail_block] + [
                    block for block in tail_batch if block is not tail_block
                ]
        return markers_by_position

    tail_block = next((block for block in marker_blocks if bool(block.get('is_tail'))), None)
    if tail_block is None:
        return None

    remaining_blocks = [block for block in marker_blocks if block is not tail_block]
    internal_positions = list(marker_positions[:target_internal_markers])
    terminal_position = int(marker_positions[target_internal_markers])
    tail_positions = list(marker_positions[target_internal_markers + 1:])

    if len(remaining_blocks) < len(internal_positions):
        return None

    internal_blocks = remaining_blocks[:len(internal_positions)]
    tail_blocks = remaining_blocks[len(internal_positions):]
    if len(tail_blocks) != len(tail_positions):
        return None

    for position, block in zip(internal_positions, internal_blocks):
        markers_by_position.setdefault(position, []).append(block)
    markers_by_position.setdefault(terminal_position, []).append(tail_block)
    for position, block in zip(tail_positions, tail_blocks):
        markers_by_position.setdefault(position, []).append(block)
    return markers_by_position


def _try_split_single_tail_mgp_rewrite(
    part_block_by_index: Dict[int, dict],
    markers_by_position: Dict[int, List[dict]],
    used_part_count: int,
    part_count: int,
    total_markers: int,
    window_start: int,
    current_length: int,
) -> Optional[Tuple[bytes, int, int]]:
    if total_markers != 1:
        return None

    terminal_batch = markers_by_position.get(used_part_count)
    if not terminal_batch or len(terminal_batch) != 1:
        return None

    tail_block = terminal_batch[0]
    event_raw = bytes(tail_block.get('event_raw') or b'')
    raw = bytes(tail_block.get('raw') or b'')
    if (
        not bool(tail_block.get('is_tail'))
        or len(event_raw) == 0
        or len(raw) <= len(event_raw)
        or not raw.startswith(event_raw)
    ):
        return None

    rewritten = bytearray()
    for part_idx in range(used_part_count):
        rewritten.extend(part_block_by_index[part_idx]['raw'])
    rewritten.extend(event_raw)

    jump_source = window_start + len(rewritten)
    for part_idx in range(used_part_count, part_count):
        rewritten.extend(part_block_by_index[part_idx]['raw'])
    jump_target = window_start + len(rewritten)

    rewritten.extend(raw[len(event_raw):])
    if len(rewritten) != current_length or jump_target < jump_source + 3:
        return None
    return bytes(rewritten), jump_source, jump_target


def plan_mgp_controlflow_rewrite(
    data: bytearray,
    parts: Sequence[dict],
    pages: Sequence[dict],
    bytecode_region_start: Optional[int],
    bytecode_region_end: Optional[int],
    used_part_count: int,
    max_lines_per_page: int = DEFAULT_MGP_PAGE_LINE_LIMIT,
    window_limit_end: Optional[int] = None,
) -> Optional[dict]:
    if used_part_count <= 0 or used_part_count > len(parts) or max_lines_per_page <= 0:
        return None

    layout = _build_mgp_bytecode_layout(
        data,
        parts,
        pages,
        bytecode_region_start,
        bytecode_region_end,
        window_limit_end,
    )
    if not layout:
        return None

    marker_blocks = list(layout['marker_blocks'])
    if not marker_blocks:
        return None

    total_markers = len(marker_blocks)
    target_pages = max(1, (used_part_count + max_lines_per_page - 1) // max_lines_per_page)
    target_internal_markers = max(0, target_pages - 1)
    reserve_terminal_marker = used_part_count < len(parts)
    required_markers = target_internal_markers + (1 if reserve_terminal_marker else 0)
    if required_markers > total_markers:
        return None

    marker_positions: List[int] = []
    for split_idx in range(1, target_internal_markers + 1):
        after_part = split_idx * max_lines_per_page
        if after_part >= len(parts):
            return None
        marker_positions.append(after_part)
    if reserve_terminal_marker:
        marker_positions.append(used_part_count)
    while len(marker_positions) < total_markers:
        marker_positions.append(len(parts))

    markers_by_position = _assign_mgp_marker_batches(
        marker_blocks,
        marker_positions,
        used_part_count,
        reserve_terminal_marker,
        target_internal_markers,
    )
    if markers_by_position is None:
        return None

    ordered_blocks = sorted(layout['part_blocks'] + marker_blocks, key=lambda block: int(block['offset']))
    expected_bytes = b''.join(block['raw'] for block in ordered_blocks)
    window_start = int(layout['window_start'])
    window_end = int(layout['window_end'])
    current_bytes = bytes(data[window_start:window_end])
    if current_bytes != expected_bytes:
        return None

    part_block_by_index = {
        int(block['part_index']): block
        for block in layout['part_blocks']
    }
    if sorted(part_block_by_index.keys()) != list(range(len(parts))):
        return None

    rewritten = bytearray()
    split_terminal_tail = False
    split_terminal_tail_target: Optional[int] = None
    split_terminal_tail_remainder: Optional[bytes] = None
    has_post_terminal_batches = any(
        isinstance(position, int) and position > used_part_count
        for position in markers_by_position
    )
    surplus_source_offset: Optional[int] = None
    surplus_event_raw: Optional[bytes] = None
    for part_idx in range(len(parts)):
        block = part_block_by_index[part_idx]
        if reserve_terminal_marker and part_idx == used_part_count:
            surplus_source_offset = window_start + len(rewritten)
            surplus_event_raw = bytes(block['event_raw'])
        rewritten.extend(block['raw'])
        marker_batch = markers_by_position.get(part_idx + 1)
        if marker_batch is not None:
            if (
                reserve_terminal_marker
                and not has_post_terminal_batches
                and part_idx + 1 == used_part_count
                and len(marker_batch) == 1
            ):
                tail_block = marker_batch[0]
                event_raw = bytes(tail_block.get('event_raw') or b'')
                raw = bytes(tail_block.get('raw') or b'')
                if (
                    bool(tail_block.get('is_tail'))
                    and len(event_raw) > 0
                    and len(raw) > len(event_raw)
                    and raw.startswith(event_raw)
                ):
                    rewritten.extend(event_raw)
                    split_terminal_tail = True
                    split_terminal_tail_remainder = raw[len(event_raw):]
                    continue
            for marker_block in marker_batch:
                rewritten.extend(marker_block['raw'])

    if split_terminal_tail_remainder:
        split_terminal_tail_target = window_start + len(rewritten)
        rewritten.extend(split_terminal_tail_remainder)

    if len(rewritten) != len(current_bytes):
        return None

    jump_source = None
    jump_target = None
    if reserve_terminal_marker:
        if surplus_source_offset is None or not surplus_event_raw:
            return None
        if len(surplus_event_raw) != 3 or surplus_event_raw[0] not in MGP_VISIBLE_TEXT_OPCODES:
            return None
        jump_source = surplus_source_offset
        jump_target = (
            split_terminal_tail_target
            if split_terminal_tail and isinstance(split_terminal_tail_target, int)
            else window_end
        )
        if jump_target <= jump_source + 3:
            split_plan = _try_split_single_tail_mgp_rewrite(
                part_block_by_index,
                markers_by_position,
                used_part_count,
                len(parts),
                total_markers,
                window_start,
                len(current_bytes),
            )
            if split_plan is not None:
                rewritten_bytes, jump_source, jump_target = split_plan
                rewritten = bytearray(rewritten_bytes)
            elif jump_target < jump_source + 3:
                return None

    return {
        'window_start': window_start,
        'window_end': window_end,
        'rewritten': bytes(rewritten),
        'jump_source': jump_source,
        'jump_target': jump_target,
    }


def plan_mgp_controlflow_rewrite_by_page_counts(
    data: bytearray,
    parts: Sequence[dict],
    pages: Sequence[dict],
    bytecode_region_start: Optional[int],
    bytecode_region_end: Optional[int],
    used_page_part_counts: Sequence[int],
    window_limit_end: Optional[int] = None,
) -> Optional[dict]:
    if not isinstance(pages, list) or not pages:
        return None
    if len(used_page_part_counts) != len(pages):
        return None

    layout = _build_mgp_bytecode_layout(
        data,
        parts,
        pages,
        bytecode_region_start,
        bytecode_region_end,
        window_limit_end,
    )
    if not layout:
        return None

    part_block_by_index = {
        int(block['part_index']): block
        for block in layout['part_blocks']
    }
    if sorted(part_block_by_index.keys()) != list(range(len(parts))):
        return None

    marker_block_by_page = {
        int(block['page_index']): block
        for block in layout['marker_blocks']
    }

    visible_pages = [idx for idx, count in enumerate(used_page_part_counts) if int(count) > 0]
    if not visible_pages:
        return None
    last_visible_page = visible_pages[-1]

    kept_part_indices: Set[int] = set()
    kept_marker_pages: Set[int] = set()
    kept_blocks: List[dict] = []

    for page_idx, page in enumerate(pages):
        part_start = page.get('part_start')
        part_count = page.get('part_count')
        if (
            not isinstance(part_start, int)
            or isinstance(part_start, bool)
            or not isinstance(part_count, int)
            or isinstance(part_count, bool)
            or part_start < 0
            or part_count <= 0
            or part_start + part_count > len(parts)
        ):
            return None

        used_count = int(used_page_part_counts[page_idx])
        if used_count < 0 or used_count > part_count:
            return None

        for part_idx in range(part_start, part_start + used_count):
            kept_part_indices.add(part_idx)
            kept_blocks.append(part_block_by_index[part_idx])

        marker_block = marker_block_by_page.get(page_idx)
        need_marker = (
            marker_block is not None
            and used_count > 0
        )
        if need_marker and marker_block is not None:
            kept_marker_pages.add(page_idx)
            kept_blocks.append(marker_block)

    dead_part_blocks = [
        block
        for block in layout['part_blocks']
        if int(block['part_index']) not in kept_part_indices
    ]
    dead_marker_blocks = [
        block
        for block in layout['marker_blocks']
        if int(block['page_index']) not in kept_marker_pages
    ]
    if not dead_part_blocks and not dead_marker_blocks:
        return None

    dead_text_blocks = [
        block for block in dead_part_blocks
        if bytes(block.get('event_raw') or b'')[:1] and bytes(block.get('event_raw') or b'')[0] in MGP_VISIBLE_TEXT_OPCODES
    ]
    if not dead_text_blocks:
        return None
    lead_dead_block = dead_text_blocks[0]
    ordered_dead_part_blocks = [lead_dead_block] + [
        block for block in dead_part_blocks if block is not lead_dead_block
    ]

    ordered_blocks = sorted(layout['part_blocks'] + layout['marker_blocks'], key=lambda block: int(block['offset']))
    expected_bytes = b''.join(block['raw'] for block in ordered_blocks)
    window_start = int(layout['window_start'])
    window_end = int(layout['window_end'])
    current_bytes = bytes(data[window_start:window_end])
    if current_bytes != expected_bytes:
        return None

    rewritten = bytearray()
    for block in kept_blocks:
        rewritten.extend(block['raw'])
    jump_source = window_start + len(rewritten)
    for block in ordered_dead_part_blocks:
        rewritten.extend(block['raw'])
    for block in dead_marker_blocks:
        rewritten.extend(block['raw'])

    if len(rewritten) != len(current_bytes):
        return None

    jump_target = window_end
    if jump_target < jump_source + 3:
        return None

    return {
        'window_start': window_start,
        'window_end': window_end,
        'rewritten': bytes(rewritten),
        'jump_source': jump_source,
        'jump_target': jump_target,
    }


def try_repaginate_mgp_bytecode(
    data: bytearray,
    parts: Sequence[dict],
    pages: Sequence[dict],
    bytecode_region_start: Optional[int],
    bytecode_region_end: Optional[int],
    used_part_count: int,
    max_lines_per_page: int = DEFAULT_MGP_PAGE_LINE_LIMIT,
    used_page_part_counts: Optional[Sequence[int]] = None,
) -> bool:
    plan = None
    if used_page_part_counts is not None:
        plan = plan_mgp_controlflow_rewrite_by_page_counts(
            data,
            parts,
            pages,
            bytecode_region_start,
            bytecode_region_end,
            used_page_part_counts,
        )
    if not plan:
        plan = plan_mgp_controlflow_rewrite(
            data,
            parts,
            pages,
            bytecode_region_start,
            bytecode_region_end,
            used_part_count,
            max_lines_per_page=max_lines_per_page,
        )
    if not plan:
        return False
    window_start = int(plan['window_start'])
    window_end = int(plan['window_end'])
    rewritten = bytes(plan['rewritten'])
    if bytes(data[window_start:window_end]) != rewritten:
        data[window_start:window_end] = rewritten
    return True


def can_compact_rl_lines(
    left_tokens: List[Tuple[str, object]],
    right_tokens: List[Tuple[str, object]],
    width: int = RL_STREAM_LINE_WIDTH,
) -> bool:
    left = stringify_tokens(left_tokens, normalize_visible=False).strip()
    right = stringify_tokens(right_tokens, normalize_visible=False).strip()
    if not left or not right:
        return False

    if visible_token_len(left_tokens) + visible_token_len(right_tokens) > width:
        return False

    if RL_SPEAKER_LINE_RE.match(right):
        return False

    # A new line that starts with an opening quote/bracket is usually a real
    # visual boundary in RL, not continuation text. Merging it backward is what
    # produced garbage like a trailing `『` at the end of the previous record.
    if right[0] in RL_PREFIX_TRANSFER_CHARS:
        return False

    if ORPHAN_TAIL_PARTICLE_RE.fullmatch(right):
        return True

    if left.endswith(("。", "！", "？", "!", "?", "…", "」", "』", "】")):
        return False

    if left.endswith(("，", "、", "；", "：", ":", "（", "「", "『", "【", "—", "－", "-", "…")):
        return True

    if RL_CONTINUATION_START_RE.match(right):
        return True

    return True


def compact_rl_stream_lines(
    lines_tokens: List[List[Tuple[str, object]]],
    width: int = RL_STREAM_LINE_WIDTH,
) -> List[List[Tuple[str, object]]]:
    if len(lines_tokens) <= 1:
        return lines_tokens

    compacted: List[List[Tuple[str, object]]] = []
    idx = 0
    while idx < len(lines_tokens):
        current = list(lines_tokens[idx])
        while idx + 1 < len(lines_tokens) and can_compact_rl_lines(current, lines_tokens[idx + 1], width):
            current.extend(lines_tokens[idx + 1])
            idx += 1
        compacted.append(current)
        idx += 1
    return compacted


def normalize_rl_linebreak_text(
    text: str,
    width: int = RL_STREAM_LINE_WIDTH,
) -> str:
    """
    Repack explicit RL line breaks into natural Chinese lines.

    This is deterministic post-processing, not translation. It exists because
    old RL JSON often keeps Japanese-style manual breaks even when the Chinese
    sentence fits naturally on fewer lines.
    """
    if not text or "\n" not in text:
        return text

    lines = [line for line in text.split("\n") if line.strip(" \t\u3000")]
    if len(lines) <= 1:
        return "\n".join(lines) if lines else text

    lines_tokens = [tokenize_line(line) for line in lines]
    lines_tokens = collapse_rl_repeated_speaker_lines(lines_tokens)
    lines_tokens = compact_orphan_tail_lines(lines_tokens, width)
    lines_tokens = compact_rl_stream_lines(lines_tokens, width)
    success, wrapped_lines, _ = rewrap_rl_lines_to_width(lines_tokens, width)
    if not success:
        return text

    normalized = [
        stringify_tokens(tokens, normalize_visible=False)
        for tokens in wrapped_lines
        if stringify_tokens(tokens, normalize_visible=False).strip(" \t\u3000")
    ]
    return "\n".join(normalized) if normalized else text


def collapse_rl_repeated_speaker_lines(
    lines_tokens: List[List[Tuple[str, object]]],
) -> List[List[Tuple[str, object]]]:
    """
    Collapse duplicated speaker prefixes inside one RL dialogue run.

    RL frequently stores one speaker's continued sentence as:
        妈妈「好像说，
        妈妈「不拿整理号，
        当天就进不去了。

    Keeping the second `妈妈「` is garbage on screen. Track the active speaker
    across the run and strip repeated prefixes; later compaction/reflow will
    merge the resulting natural Chinese fragments.
    """
    collapsed: List[List[Tuple[str, object]]] = []
    active_speaker = ""
    prev_tail = ""

    for tokens in lines_tokens:
        raw_text = stringify_tokens(tokens, normalize_visible=False)
        stripped = raw_text.strip(" \t\u3000")
        if not stripped:
            collapsed.append(list(tokens))
            continue

        match = RL_SPEAKER_CAPTURE_RE.match(stripped)
        if match:
            speaker, content = match.groups()
            prev_closed = bool(re.search(r"[。！？!?…」』】]$", prev_tail))
            if speaker == active_speaker and content and not prev_closed:
                collapsed.append(tokenize_line(content))
            else:
                active_speaker = speaker
                collapsed.append(list(tokens))
            prev_tail = content.rstrip(" \t\u3000") if content else ""
            continue

        collapsed.append(list(tokens))
        prev_tail = stripped.rstrip(" \t\u3000")
    return collapsed


def rl_nonempty_lines(text: str) -> List[str]:
    return [line for line in (text or "").split('\n') if line.strip(" \t\u3000")]


def rl_first_nonempty_line(text: str) -> str:
    lines = rl_nonempty_lines(text)
    return lines[0] if lines else ""


def rl_is_standalone_entry(text: str) -> bool:
    lines = rl_nonempty_lines(text)
    if len(lines) <= 1:
        return False
    if is_short_ui_label(lines[0]):
        return True
    return any(is_short_ui_label(line) for line in lines[1:])


def flatten_token_units(units: Sequence[List[Tuple[str, object]]]) -> List[Tuple[str, object]]:
    out: List[Tuple[str, object]] = []
    for unit in units:
        out.extend(unit)
    return out


def rl_unit_visible_char(unit: Sequence[Tuple[str, object]]) -> str:
    for kind, val in reversed(unit):
        if kind != "ctrl":
            return normalize_char(str(val))
    return ""


def rl_join_units(units: Sequence[List[Tuple[str, object]]]) -> str:
    return stringify_tokens(flatten_token_units(units), normalize_visible=False)


def rl_next_visible_prefix(units: Sequence[List[Tuple[str, object]]], start: int, size: int = 3) -> str:
    chars: List[str] = []
    for idx in range(start, min(len(units), start + size)):
        ch = rl_unit_visible_char(units[idx])
        if ch:
            chars.append(ch)
    return "".join(chars)


def rl_visible_boundary_context(
    units: Sequence[List[Tuple[str, object]]],
    end: int,
    left_size: int = 8,
    right_size: int = 8,
) -> Tuple[str, str]:
    left_chars: List[str] = []
    idx = end - 1
    while idx >= 0 and len(left_chars) < left_size:
        ch = rl_unit_visible_char(units[idx])
        if ch:
            left_chars.append(ch)
        idx -= 1
    right_chars: List[str] = []
    idx = end
    while idx < len(units) and len(right_chars) < right_size:
        ch = rl_unit_visible_char(units[idx])
        if ch:
            right_chars.append(ch)
        idx += 1
    return ''.join(reversed(left_chars)), ''.join(right_chars)


def rl_boundary_cost(units: Sequence[List[Tuple[str, object]]], end: int, visible_limit: int) -> int:
    seg_len = end
    slack = visible_limit - seg_len
    cost = slack * slack
    left_char = rl_unit_visible_char(units[end - 1])
    next_char = rl_unit_visible_char(units[end]) if end < len(units) else ""
    next_prefix = rl_next_visible_prefix(units, end)
    left_tail, right_head = rl_visible_boundary_context(units, end)

    if end == len(units):
        return cost - 1

    if left_char in RL_HARD_BREAK_AFTER:
        cost -= 18
    elif left_char in RL_SOFT_BREAK_AFTER:
        cost -= 18

    if any(next_prefix.startswith(prefix) for prefix in RL_CONNECTOR_PREFIXES):
        cost -= 5

    if any(next_prefix.startswith(prefix) for prefix in RL_BAD_TAIL_PREFIXES):
        cost += 10

    if any(next_prefix.startswith(prefix) for prefix in RL_BAD_NEXT_PREFIXES):
        cost += 6

    if left_char and next_char and left_char + next_char in RL_TWO_CHAR_WORDS:
        cost += 12

    boundary_text = left_tail + right_head
    split_point = len(left_tail)
    for term in RL_PROTECTED_TERMS:
        idx = boundary_text.find(term)
        if idx == -1:
            continue
        if idx < split_point < idx + len(term):
            cost += 18
            break

    if seg_len <= 2:
        cost += 5
    if slack > visible_limit // 2:
        cost += 2
    if left_char in RL_BAD_LINE_END:
        cost += 8
    if next_char in RL_BAD_LINE_START:
        cost += 8
    return cost


def split_rl_tokens_for_span(
    tokens: List[Tuple[str, object]],
    span_size: int,
    char_map: Dict[str, bytes],
) -> Tuple[bool, List[Tuple[str, object]], List[Tuple[str, object]], str]:
    units = split_tokens_into_visible_units(tokens)
    if not units:
        return True, [], [], ""

    candidates: List[Tuple[int, int]] = []
    used = 0
    for idx, unit in enumerate(units, start=1):
        try:
            unit_size = len(encode_tokens(unit, char_map))
        except KeyError as exc:
            return False, [], [], f"缺失字符: {exc.args[0]}"
        if used + unit_size > span_size:
            break
        used += unit_size
        candidates.append((idx, used))

    if not candidates:
        return False, [], [], "空间不足: 单个控制码/字符超过槽位大小"

    visible_limit = max(idx for idx, _ in candidates)
    best_idx: Optional[int] = None
    best_cost: Optional[int] = None
    for idx, _ in candidates:
        cost = rl_boundary_cost(units, idx, visible_limit)
        if best_cost is None or cost < best_cost:
            best_cost = cost
            best_idx = idx

    if best_idx is None:
        return False, [], [], "RL重排失败: 无法断句"

    prefix = flatten_token_units(units[:best_idx])
    rest = flatten_token_units(units[best_idx:])
    return True, prefix, rest, ""


def split_rl_tokens_for_visible_width(
    tokens: List[Tuple[str, object]],
    visible_width: int,
) -> Tuple[bool, List[Tuple[str, object]], List[Tuple[str, object]], str]:
    units = split_tokens_into_visible_units(tokens)
    if not units:
        return True, [], [], ""

    if len(units) <= visible_width:
        return True, list(tokens), [], ""

    best_idx: Optional[int] = None
    best_cost: Optional[int] = None
    for idx in range(1, min(len(units), visible_width) + 1):
        cost = rl_boundary_cost(units, idx, visible_width)
        if best_cost is None or cost < best_cost:
            best_cost = cost
            best_idx = idx

    if best_idx is None:
        return False, [], [], "RL重排失败: 无法按显示宽度断句"

    prefix = flatten_token_units(units[:best_idx])
    rest = flatten_token_units(units[best_idx:])
    return True, prefix, rest, ""


def rewrap_rl_lines_to_width(
    lines_tokens: List[List[Tuple[str, object]]],
    visible_width: int = RL_STREAM_LINE_WIDTH,
) -> Tuple[bool, List[List[Tuple[str, object]]], str]:
    wrapped: List[List[Tuple[str, object]]] = []

    for tokens in lines_tokens:
        current = list(tokens)
        while current:
            if visible_token_len(current) <= visible_width:
                wrapped.append(current)
                break

            success, prefix, rest, error = split_rl_tokens_for_visible_width(current, visible_width)
            if not success:
                return False, [], error
            wrapped.append(prefix)
            current = rest

    return True, wrapped, ""


def reflow_rl_lines_across_spans(
    spans: List[Tuple[int, int]],
    lines_tokens: List[List[Tuple[str, object]]],
    char_map: Dict[str, bytes],
) -> Tuple[bool, List[List[Tuple[str, object]]], str]:
    wrapped_lines: List[List[Tuple[str, object]]] = []
    line_idx = 0
    current: List[Tuple[str, object]] = list(lines_tokens[0]) if lines_tokens else []

    for span_start, span_end in spans:
        span_size = span_end - span_start

        while not current and line_idx + 1 < len(lines_tokens):
            line_idx += 1
            current = list(lines_tokens[line_idx])

        if not current:
            wrapped_lines.append([])
            continue

        try:
            current_size = len(encode_tokens(current, char_map))
        except KeyError as exc:
            return False, [], f"缺失字符: {exc.args[0]}"

        if current_size <= span_size:
            wrapped_lines.append(current)
            current = []
            continue

        success, prefix, rest, error = split_rl_tokens_for_span(current, span_size, char_map)
        if not success:
            return False, [], error
        wrapped_lines.append(prefix)
        current = rest

    while not current and line_idx + 1 < len(lines_tokens):
        line_idx += 1
        current = list(lines_tokens[line_idx])

    if current or line_idx + 1 < len(lines_tokens):
        return False, [], "空间不足: 行过长"

    return True, wrapped_lines, ""


def materialize_rl_contiguous_stream(
    region: bytearray,
    lines_tokens: List[List[Tuple[str, object]]],
    char_map: Dict[str, bytes],
) -> Tuple[bool, str]:
    encoded_lines: List[bytes] = []
    total_with_trailing_null = 0

    for tokens in lines_tokens:
        try:
            encoded = encode_tokens(tokens, char_map)
        except KeyError as exc:
            return False, f"缺失字符: {exc.args[0]}"
        encoded_lines.append(encoded)
        total_with_trailing_null += len(encoded) + 1

    omit_last_null = False
    if total_with_trailing_null > len(region):
        total_without_trailing_null = total_with_trailing_null - 1 if encoded_lines else 0
        if total_without_trailing_null <= len(region):
            omit_last_null = True
        else:
            return False, "空间不足: RL连续流超长"

    region[:] = b'\x00' * len(region)
    pos = 0
    for idx, encoded in enumerate(encoded_lines):
        region[pos:pos + len(encoded)] = encoded
        pos += len(encoded)
        is_last = idx == len(encoded_lines) - 1
        if is_last and omit_last_null:
            continue
        region[pos] = 0x00
        pos += 1

    return True, ""


def write_line_preserving(
    region: bytearray,
    spans: List[Tuple[int, int]],
    lines_tokens: List[List[Tuple[str, object]]],
    char_map: Dict[str, bytes],
) -> Tuple[bool, str]:
    """
    Preserve explicit translated line breaks when they already fit one span each.
    """
    if len(lines_tokens) > len(spans):
        remaining = len(lines_tokens) - len(spans)
        return False, f"空间不足: 还有 {remaining} 行未写入"

    clear_spans(region, spans)

    for line_idx, tokens in enumerate(lines_tokens):
        span_start, span_end = spans[line_idx]
        span_size = span_end - span_start
        write_pos = span_start
        used = 0

        for token in tokens:
            try:
                encoded = encode_token(token, char_map)
            except KeyError as exc:
                return False, f"缺失字符: {exc.args[0]}"

            if used + len(encoded) > span_size:
                return False, "空间不足: 行过长"
            region[write_pos:write_pos + len(encoded)] = encoded
            write_pos += len(encoded)
            used += len(encoded)

    return True, ""


def write_line_preserving_absolute(
    data: bytearray,
    spans: List[Tuple[int, int]],
    lines_tokens: List[List[Tuple[str, object]]],
    char_map: Dict[str, bytes],
) -> Tuple[bool, str]:
    if len(lines_tokens) > len(spans):
        remaining = len(lines_tokens) - len(spans)
        return False, f"空间不足: 还有 {remaining} 行未写入"

    for span_start, span_end in spans:
        if span_start < 0 or span_end < span_start or span_end > len(data):
            return False, "非法槽位"
        data[span_start:span_end] = b'\x00' * (span_end - span_start)

    for line_idx, tokens in enumerate(lines_tokens):
        span_start, span_end = spans[line_idx]
        span_size = span_end - span_start
        write_pos = span_start
        used = 0

        for token in tokens:
            try:
                encoded = encode_token(token, char_map)
            except KeyError as exc:
                return False, f"缺失字符: {exc.args[0]}"

            if used + len(encoded) > span_size:
                return False, "空间不足: 行过长"
            data[write_pos:write_pos + len(encoded)] = encoded
            write_pos += len(encoded)
            used += len(encoded)

    return True, ""


def write_soft_wrapped(
    spans: List[Tuple[int, int]],
    lines_tokens: List[List[Tuple[str, object]]],
    char_map: Dict[str, bytes],
) -> Tuple[bool, List[List[Tuple[str, object]]], str]:
    """
    Reflow all translated text across the available spans.

    This is the overflow fallback for entries whose manual line breaks no longer
    match the original per-line capacities, while still preserving inter-span
    control bytes in the untouched gaps.
    """
    flat_tokens: List[Tuple[str, object]] = []
    for tokens in lines_tokens:
        flat_tokens.extend(tokens)

    token_idx = 0
    wrapped_lines: List[List[Tuple[str, object]]] = []
    for span_start, span_end in spans:
        span_size = span_end - span_start
        used = 0
        current_line: List[Tuple[str, object]] = []

        while token_idx < len(flat_tokens):
            try:
                encoded = encode_token(flat_tokens[token_idx], char_map)
            except KeyError as exc:
                return False, [], f"缺失字符: {exc.args[0]}"

            if used + len(encoded) > span_size:
                break
            used += len(encoded)
            current_line.append(flat_tokens[token_idx])
            token_idx += 1

        if used == 0 and token_idx < len(flat_tokens):
            return False, [], "空间不足: 单个控制码/字符超过槽位大小"
        wrapped_lines.append(current_line)

    if token_idx < len(flat_tokens):
        return False, [], "空间不足: 行过长"

    return True, wrapped_lines, ""


def write_lines_across_spans(
    spans: List[Tuple[int, int]],
    lines_tokens: List[List[Tuple[str, object]]],
    char_map: Dict[str, bytes],
) -> Tuple[bool, List[List[Tuple[str, object]]], str]:
    """
    Allow one logical line to continue into following spans.

    This is only used for RL-style contiguous text streams where extractor entry
    boundaries are not real visual boundaries. It keeps explicit line order, but
    stops pretending every translated line must fit one original slot.
    """
    wrapped_lines: List[List[Tuple[str, object]]] = []
    span_idx = 0

    for line_tokens in lines_tokens:
        remaining = list(line_tokens)
        while True:
            if span_idx >= len(spans):
                return False, [], "空间不足: 行过长"

            span_start, span_end = spans[span_idx]
            span_size = span_end - span_start
            used = 0
            current: List[Tuple[str, object]] = []

            while remaining:
                try:
                    encoded = encode_token(remaining[0], char_map)
                except KeyError as exc:
                    return False, [], f"缺失字符: {exc.args[0]}"

                if used + len(encoded) > span_size:
                    break
                current.append(remaining.pop(0))
                used += len(encoded)

            if used == 0:
                return False, [], "空间不足: 单个控制码/字符超过槽位大小"

            wrapped_lines.append(current)
            span_idx += 1

            if not remaining:
                break

    while span_idx < len(spans):
        wrapped_lines.append([])
        span_idx += 1

    return True, wrapped_lines, ""


def assign_lines_to_spans(
    spans: List[Tuple[int, int]],
    lines_tokens: List[List[Tuple[str, object]]],
    char_map: Dict[str, bytes],
) -> Tuple[bool, List[List[Tuple[str, object]]], str]:
    """
    Assign each logical displayed line to exactly one physical span.

    RL contiguous runs are one visible line per span. The bug is that old
    entry-local writing treated entry boundaries as hard barriers; the fix is to
    reorder lines across the whole run, not to split one displayed line across
    multiple spans.
    """
    if not lines_tokens:
        return True, [[] for _ in spans], ""

    try:
        line_bytes = [len(encode_tokens(tokens, char_map)) for tokens in lines_tokens]
    except KeyError as exc:
        return False, [], f"缺失字符: {exc.args[0]}"

    span_sizes = [end - start for start, end in spans]
    if line_bytes and max(line_bytes) > max(span_sizes, default=0):
        return False, [], "空间不足: 行过长"

    @lru_cache(maxsize=None)
    def solve(line_idx: int, span_idx: int) -> Optional[Tuple[int, Tuple[int, ...]]]:
        if line_idx >= len(lines_tokens):
            remaining = len(spans) - span_idx
            return remaining, tuple(1 for _ in range(remaining))
        if span_idx >= len(spans):
            return None

        best: Optional[Tuple[int, Tuple[int, ...]]] = None

        skip_result = solve(line_idx, span_idx + 1)
        if skip_result is not None:
            skip_blanks, skip_path = skip_result
            best = (skip_blanks + 1, (1,) + skip_path)

        if line_bytes[line_idx] <= span_sizes[span_idx]:
            use_result = solve(line_idx + 1, span_idx + 1)
            if use_result is not None:
                use_blanks, use_path = use_result
                candidate = (use_blanks, (0,) + use_path)
                if best is None or candidate < best:
                    best = candidate

        return best

    solved = solve(0, 0)
    if solved is None:
        return False, [], "空间不足: 行过长"

    _, path = solved
    wrapped_lines: List[List[Tuple[str, object]]] = []
    line_idx = 0
    for decision in path:
        if decision == 0:
            wrapped_lines.append(lines_tokens[line_idx])
            line_idx += 1
        else:
            wrapped_lines.append([])

    if line_idx != len(lines_tokens):
        return False, [], "RL重排失败: 逻辑行未完全分配"

    if len(wrapped_lines) < len(spans):
        wrapped_lines.extend([[] for _ in range(len(spans) - len(wrapped_lines))])

    return True, wrapped_lines, ""


def materialize_wrapped_lines(
    region: bytearray,
    spans: List[Tuple[int, int]],
    wrapped_lines: List[List[Tuple[str, object]]],
    char_map: Dict[str, bytes],
) -> None:
    clear_spans(region, spans)
    for line_idx, tokens in enumerate(wrapped_lines):
        if line_idx >= len(spans):
            break
        span_start, _ = spans[line_idx]
        write_pos = span_start
        for token in tokens:
            encoded = encode_token(token, char_map)
            region[write_pos:write_pos + len(encoded)] = encoded
            write_pos += len(encoded)


def has_control_tokens(lines_tokens: List[List[Tuple[str, object]]]) -> bool:
    for tokens in lines_tokens:
        for kind, _ in tokens:
            if kind == "ctrl":
                return True
    return False


def apply_translation_v7(
    data: bytearray,
    backup_data: bytes,
    offset: int,
    length: int,
    english: str,
    char_map: Dict[str, bytes],
    original_text: str = "",
    parts: Optional[List[dict]] = None,
    pages: Optional[List[dict]] = None,
    bytecode_region_start: Optional[int] = None,
    bytecode_region_end: Optional[int] = None,
    part_lines: Optional[List[object]] = None,
    line_width: int = DEFAULT_SCRIPT_LINE_WIDTH,
) -> Tuple[bool, str]:
    """
    应用翻译（v7策略）

    1. 解析原始区域结构，获取文本槽位
    2. 将翻译文本按显式换行符分割
    3. 严格按顺序填入槽位，不做自动重排
    """
    if english == original_text:
        return True, ""

    if parts:
        spans = build_absolute_text_spans(offset, length, parts, backup_data)
    else:
        spans = build_text_spans(offset, length, parts, backup_data)

    if not spans:
        return False, "无文本槽位"
    page_span_groups = build_page_span_groups(spans, pages) if pages is not None else None
    if pages is not None and page_span_groups is None:
        return False, "pages/parts结构不一致"

    if parts:
        raw_ff_count = sum(backup_data[span_start:span_end].count(0xFF) for span_start, span_end in spans)
    else:
        raw_region = backup_data[offset:offset + length]
        region = bytearray(raw_region)
        raw_ff_count = raw_region.count(0xFF)
        if 0xFF in raw_region and spans_contain_ff(raw_region, spans):
            return False, "复杂条目: 缺少parts"

    lines, line_error = resolve_storage_lines(english, part_lines)
    if lines is None:
        return False, line_error
    lines_tokens = [tokenize_line(line) for line in lines]
    lines_tokens = merge_original_control_tokens(original_text, lines_tokens)
    lines_tokens = compact_orphan_tail_lines_by_pages(lines_tokens, page_span_groups, line_width)

    if parts:
        success, error = write_line_preserving_absolute(data, spans, lines_tokens, char_map)
    else:
        success, error = write_line_preserving(region, spans, lines_tokens, char_map)

    if not success:
        return False, error

    current_ff_count = sum(data[span_start:span_end].count(0xFF) for span_start, span_end in spans)
    if current_ff_count != raw_ff_count:
        return False, "控制码数量变化"

    if not parts:
        data[offset:offset + length] = bytes(region)
    try_repaginate_mgp_bytecode(
        data,
        parts or [],
        pages or [],
        bytecode_region_start,
        bytecode_region_end,
        used_storage_line_count(lines_tokens),
    )
    return True, ""


def entry_effective_end(entry: dict) -> int:
    offset = int(entry['offset'])
    explicit_end = offset + int(entry.get('length', 0) or 0)
    parts = entry.get('parts') or []
    if parts:
        last = parts[-1]
        parts_end = int(last.get('offset', offset)) + int(last.get('length', 0))
        return max(explicit_end, parts_end)
    return explicit_end


def rl_entry_text_end(entry: dict) -> int:
    """Return the end of real text bytes, ignoring grouped padding slack."""
    offset = int(entry['offset'])
    parts = entry.get('parts') or []
    if parts:
        last = parts[-1]
        return int(last.get('offset', offset)) + int(last.get('length', 0))
    return offset + int(entry.get('length', 0) or 0)


def rl_gap_is_padding(backup_data: bytes, prev_end: int, next_offset: int) -> bool:
    if next_offset <= prev_end:
        return False

    gap = backup_data[prev_end:next_offset]
    if not gap:
        return False

    i = 0
    while i < len(gap):
        if gap[i] == 0x00:
            i += 1
            continue
        if i + 1 < len(gap) and gap[i] == 0x81 and gap[i + 1] == 0x40:
            i += 2
            continue
        return False
    return True


def build_rl_stream_blocks(entries: List[dict], backup_data: bytes) -> List[List[dict]]:
    """
    RL.mgp stores many visible lines as one contiguous text-slot stream.

    The old logic merged every same-label gap==1 run into one monster block.
    That's garbage. RL has menu/choice entries inside those runs, and treating
    them as one stream causes unrelated screens to overwrite each other.

    Good taste here is simple: only merge true continuation fragments. Once an
    entry turns into a self-contained menu/choice chunk, or the next entry no
    longer starts like an indented continuation, start a new block.
    """
    if not entries:
        return []

    blocks: List[List[dict]] = []
    current: List[dict] = [entries[0]]

    for entry in entries[1:]:
        prev = current[-1]
        prev_end = rl_entry_text_end(prev)
        next_offset = int(entry['offset'])
        entry_text = str(entry.get('text') or "")
        prev_text = str(prev.get('text') or "")
        can_extend = (
            entry.get('label') == prev.get('label')
            and rl_gap_is_padding(backup_data, prev_end, next_offset)
            and next_offset > prev_end
            and not is_short_ui_label(prev_text)
            and not is_short_ui_label(entry_text)
            and not rl_is_standalone_entry(prev_text)
            and not rl_is_standalone_entry(entry_text)
        )
        if can_extend:
            current.append(entry)
            continue
        blocks.append(current)
        current = [entry]

    if current:
        blocks.append(current)
    return blocks


def build_rl_reflow_spans(
    entries: List[dict],
    backup_data: bytes,
    block_start: int,
    block_end: int,
) -> List[Tuple[int, int]]:
    """
    RL records are fixed-width text fragments padded with 00 / 81 40.

    The critical thing is preserving the real record starts. After a 00
    terminator, any leading 81 40 bytes belong to the next RL record; they are
    not free spill space for the previous line. If we let one rewritten line
    consume those bytes, the game still starts the next line at the original
    record boundary and you get stray tails / garbage on later rows.
    """
    fragments: List[Tuple[int, int]] = []

    def append_part_fragments(part_offset: int, part_length: int) -> None:
        if part_length <= 0:
            return

        part_end = part_offset + part_length
        raw = backup_data[part_offset:part_end]
        if not raw:
            return

        # Grouped RL `parts` can still be coarse spans that internally contain
        # multiple fixed-width records separated by 00 + 81 40 padding. Treat
        # each visible record as its own fragment.
        idx = 0
        frag_start: Optional[int] = 0
        found_internal_split = False
        while idx < len(raw):
            if raw[idx] != 0x00:
                idx += 1
                continue

            if frag_start is not None and idx > frag_start:
                fragments.append((part_offset + frag_start, part_offset + idx))
                found_internal_split = True

            idx += 1
            frag_start = idx if idx < len(raw) else None

        if not found_internal_split:
            fragments.append((part_offset, part_end))
        elif frag_start is not None and frag_start < len(raw):
            fragments.append((part_offset + frag_start, part_end))

    for entry in entries:
        parts = entry.get('parts') or []
        if parts:
            for part in parts:
                part_offset = int(part.get('offset', 0))
                part_length = int(part.get('length', 0))
                append_part_fragments(part_offset, part_length)
            continue

        entry_offset = int(entry.get('offset', 0))
        entry_length = int(entry.get('length', 0))
        if entry_length <= 0:
            continue
        fragments.append((entry_offset, entry_offset + entry_length))

    if not fragments:
        return []

    fragments.sort()
    spans: List[Tuple[int, int]] = []

    for idx, (frag_start, frag_end) in enumerate(fragments):
        next_start = fragments[idx + 1][0] if idx + 1 < len(fragments) else block_end
        # Keep the record's own start/end. Do not absorb the next record's
        # leading 81 40 bytes into the current span.
        span_end = next_start if next_start > frag_start else frag_end
        rel_start = frag_start - block_start
        rel_end = span_end - block_start
        if rel_start < 0 or rel_end <= rel_start:
            continue
        spans.append((rel_start, rel_end))

    return spans


def apply_translation_rl_grouped_entry(
    data: bytearray,
    backup_data: bytes,
    entry: dict,
    char_map: Dict[str, bytes],
) -> Tuple[bool, str]:
    """
    Grouped RL entries are rewritten from the cache's explicit line layout.

    For grouped RL, the cache line breaks are authoritative. The binary region
    is treated as one sequential string area whose displayed continuation lines
    are separated by `00 81 40` (same-page continuation gap). Do not compact,
    reflow, or split cache lines based on the original Japanese per-line
    lengths.
    """
    offset = int(entry.get('offset', 0))
    length = int(entry.get('length', 0) or 0)
    original_text = str(entry.get('text') or "")
    english = str(entry.get('english') or "")
    part_lines = entry.get('part_lines')

    if english == original_text:
        return True, ""
    if length <= 0:
        return False, "RL条目长度非法"

    raw_region = backup_data[offset:offset + length]
    visible_ctrl_count = sum(
        1
        for line in original_text.split('\n')
        for kind, _ in tokenize_line(line)
        if kind == "ctrl"
    )
    if raw_region.count(0xFF) > visible_ctrl_count:
        return False, "复杂条目: RL grouped区域含隐藏控制码"

    lines, line_error = resolve_storage_lines(english, part_lines)
    if lines is None:
        return False, line_error

    lines_tokens = [tokenize_line(line) for line in lines]
    lines_tokens = merge_original_control_tokens(original_text, lines_tokens)

    encoded_lines: List[bytes] = []
    total_size = 0
    line_gap = b"\x00\x81\x40"
    for idx, tokens in enumerate(lines_tokens):
        try:
            encoded = encode_tokens(tokens, char_map)
        except KeyError as exc:
            return False, f"缺失字符: {exc.args[0]}"
        encoded_lines.append(encoded)
        total_size += len(encoded)
        if idx < len(lines_tokens) - 1:
            total_size += len(line_gap)

    if encoded_lines and total_size > length:
        return False, "空间不足: RL区域总长度不足"

    region = bytearray(b"\x00" * length)
    cursor = 0
    for idx, encoded in enumerate(encoded_lines):
        end = cursor + len(encoded)
        region[cursor:end] = encoded
        cursor = end
        if idx < len(encoded_lines) - 1:
            region[cursor:cursor + len(line_gap)] = line_gap
            cursor += len(line_gap)

    if region.count(0xFF) != raw_region.count(0xFF):
        return False, "控制码数量变化"

    data[offset:offset + length] = bytes(region)
    return True, ""


def apply_translation_stream_block(
    data: bytearray,
    backup_data: bytes,
    entries: List[dict],
    char_map: Dict[str, bytes],
    contiguous_mode: bool = False,
) -> Tuple[bool, str]:
    """
    Repack a contiguous run of RL entries as one sequential line stream.

    This eliminates the old special-case behavior where shrinking one entry's
    line count leaves blank rows before the next entry on the same visible page.
    """
    if not entries:
        return False, "空块"

    block_start = min(int(entry['offset']) for entry in entries)
    block_end = max(entry_effective_end(entry) for entry in entries)
    raw_region = backup_data[block_start:block_end]
    region = bytearray(raw_region)

    spans: List[Tuple[int, int]] = []
    lines_tokens: List[List[Tuple[str, object]]] = []

    for entry in entries:
        entry_offset = int(entry['offset'])
        entry_length = int(entry.get('length', 0))
        entry_parts = entry.get('parts') or []
        entry_text = str(entry.get('text') or "")
        entry_english = str(entry.get('english') or "")
        entry_part_lines = entry.get('part_lines')

        entry_raw = backup_data[entry_offset:entry_offset + entry_length]
        entry_spans = build_text_spans(entry_offset, entry_length, entry_parts, backup_data)
        if not entry_spans:
            return False, f"无文本槽位@{entry_offset}"
        if not entry_parts and 0xFF in entry_raw and spans_contain_ff(entry_raw, entry_spans):
            return False, f"复杂条目: 缺少parts@{entry_offset}"

        lines, line_error = resolve_storage_lines(entry_english, entry_part_lines)
        if lines is None:
            return False, f"{line_error}@{entry_offset}"
        entry_line_tokens = [tokenize_line(line) for line in lines]
        entry_line_tokens = merge_original_control_tokens(entry_text, entry_line_tokens)
        lines_tokens.extend(entry_line_tokens)

        rel_base = entry_offset - block_start
        for span_start, span_end in entry_spans:
            spans.append((rel_base + span_start, rel_base + span_end))

    if contiguous_mode:
        lines_tokens = collapse_rl_repeated_speaker_lines(lines_tokens)
        lines_tokens = compact_orphan_tail_lines(lines_tokens, RL_STREAM_LINE_WIDTH)
        lines_tokens = compact_rl_stream_lines(lines_tokens, RL_STREAM_LINE_WIDTH)
        success, lines_tokens, error = rewrap_rl_lines_to_width(lines_tokens, RL_STREAM_LINE_WIDTH)
        if not success:
            return False, error
        success, error = materialize_rl_contiguous_stream(region, lines_tokens, char_map)
        if not success:
            return False, error
    else:
        padded_spans = build_rl_reflow_spans(entries, backup_data, block_start, block_end)
        if padded_spans:
            spans = padded_spans

        # RL cache line breaks are canonical. Do not compact, rewrap, or reflow
        # them during writeback. If the cache line layout does not fit the real
        # fixed record starts, fail fast so the cache can be corrected.
        preserve_explicit_layout = can_preserve_rl_line_layout(lines_tokens, spans, char_map)
        if not preserve_explicit_layout:
            return False, "空间不足: RL缓存断行与真实记录容量不符"
        wrapped_lines = [list(tokens) for tokens in lines_tokens]

        clear_spans(region, spans)
        for idx, tokens in enumerate(wrapped_lines):
            if not tokens:
                continue
            span_start, span_end = spans[idx]
            try:
                encoded = encode_tokens(tokens, char_map)
            except KeyError as exc:
                return False, f"缺失字符: {exc.args[0]}"
            span_size = span_end - span_start
            if len(encoded) > span_size:
                return False, "空间不足: RL行过长"
            region[span_start:span_start + len(encoded)] = encoded

    if region.count(0xFF) != raw_region.count(0xFF):
        return False, "控制码数量变化"

    data[block_start:block_end] = bytes(region)
    return True, ""


def can_preserve_rl_line_layout(
    lines_tokens: List[List[Tuple[str, object]]],
    spans: List[Tuple[int, int]],
    char_map: Dict[str, bytes],
) -> bool:
    if not lines_tokens or not spans or len(lines_tokens) > len(spans):
        return False

    for idx, tokens in enumerate(lines_tokens):
        span_start, span_end = spans[idx]
        try:
            encoded = encode_tokens(tokens, char_map)
        except KeyError:
            return False
        if len(encoded) > (span_end - span_start):
            return False

    return True


def collect_missing_chars(json_path: Path, char_map: Dict[str, bytes]) -> Set[str]:
    """收集翻译中缺失的字符"""
    missing = set()
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    if not isinstance(data, dict):
        return missing

    def collect_text_chars(text: str) -> None:
        for line in split_text_to_lines(text):
            for kind, val in tokenize_line(line):
                if kind != "char":
                    continue
                ch = normalize_char(str(val))
                if ch not in char_map:
                    missing.add(ch)

    def collect_part_line_chars(part_lines: object) -> None:
        if not isinstance(part_lines, list):
            return
        for raw_line in part_lines:
            if raw_line is None:
                continue
            line = sanitize_translation_text(str(raw_line))
            if '\n' in line:
                for split_line in line.split('\n'):
                    collect_text_chars(split_line)
                continue
            collect_text_chars(line)

    for cat in ['common', 'script_only', 'scriptf_only']:
        for item in data.get(cat, []):
            english = sanitize_translation_text(item.get('english') or "")
            if english:
                collect_text_chars(english)
            collect_part_line_chars(item.get('part_lines'))
            collect_part_line_chars(item.get('script_part_lines'))
            collect_part_line_chars(item.get('scriptf_part_lines'))

    for item in data.get('different', []):
        for key, part_key in [
            ('script_english', 'script_part_lines'),
            ('scriptf_english', 'scriptf_part_lines'),
        ]:
            english = sanitize_translation_text(item.get(key) or "")
            if english:
                collect_text_chars(english)
            collect_part_line_chars(item.get(part_key))

    return missing


def calc_text_region_length(backup_data: bytes, offset: int) -> int:
    """
    从offset开始计算文本区域的长度
    扫描到连续的00或控制码区域为止
    """
    if offset >= len(backup_data):
        return 0

    i = offset
    # 找到第一个文本槽位的结束（遇到00）
    while i < len(backup_data) and backup_data[i] != 0:
        i += 1

    # 返回第一个槽位的长度
    return i - offset


def apply_json_to_script(
    backup_path: Path,
    json_data: dict,
    char_map: Dict[str, bytes],
    is_scriptf: bool = False
) -> Tuple[bytes, int, int, int, list]:
    """将JSON翻译应用到脚本文件"""
    backup_data = backup_path.read_bytes()
    data = bytearray(backup_data)
    line_width = infer_script_line_width(backup_path.name)
    rl_grouped_mode = (
        backup_path.name.upper() == 'RL.MGP'
        and isinstance(json_data, dict)
        and json_data.get('rl_mode') == 'grouped_blocks'
    )
    rl_atomic_mode = (
        backup_path.name.upper() == 'RL.MGP'
        and isinstance(json_data, dict)
        and json_data.get('rl_mode') == 'atomic_slots'
    )

    applied = 0
    preserved = 0
    skipped = 0
    overflow_items = []

    # 构建偏移->翻译的映射
    offset_map = {}

    for cat in ['common', 'script_only' if not is_scriptf else 'scriptf_only']:
        for item in json_data.get(cat, []):
            side_prefix = 'scriptf' if is_scriptf else 'script'
            offset = item.get(f'{side_prefix}_offset', item.get('offset'))
            length = item.get(f'{side_prefix}_length', item.get('length', 0))
            raw_text = str(item.get(f'{side_prefix}_text') or item.get('text') or '')
            english = choose_translation_text(
                backup_path.name,
                offset,
                item.get('english') or "",
                is_scriptf,
                japanese=raw_text,
            )
            entry_parts = item.get(f'{side_prefix}_parts') or item.get('parts') or []
            entry_pages = item.get(f'{side_prefix}_pages') or item.get('pages') or []
            # Only MGP has standalone speaker-name records that can safely be
            # skipped here. MGS also contains ordinary one-line dialogue entries
            # whose visible text is just a name (for example "アリス"), and
            # dropping them leaves real Japanese in the rebuilt binary.
            if (
                backup_path.suffix.lower() == '.mgp'
                and not entry_parts
                and raw_text in SPEAKER_NAME_TABLE
            ):
                continue
            if entry_parts and all(_part_uses_speaker_slot(part) for part in entry_parts):
                continue
            storage_speaker, speaker_source, projected_mid_speakers = _resolve_storage_speaker_layout(
                item,
                entry_parts,
                side_prefix=side_prefix,
            )
            display_speaker = _resolved_item_speaker(item, side_prefix=side_prefix)
            body_text = item.get(f'{side_prefix}_body_text', item.get('body_text'))
            if speaker_source == 'inherited' and not storage_speaker:
                english = _strip_inherited_speaker_prefix(
                    english,
                    speaker_jp=display_speaker,
                )
            body_english = english
            jp_text = _select_writeback_base_text(
                raw_text,
                str(body_text) if isinstance(body_text, str) else None,
                storage_speaker=storage_speaker,
                speaker_source=speaker_source,
                projected_mid_speakers=projected_mid_speakers,
            )
            storage_item = {'mid_speakers': projected_mid_speakers, 'parts': entry_parts}
            if storage_speaker:
                speaker_en = SPEAKER_NAME_TABLE.get(storage_speaker, storage_speaker)
                english_lines = english.splitlines() if english else []
                body_line_count = len(str(body_text).splitlines()) if isinstance(body_text, str) and body_text else 0
                already_has_storage_speaker = (
                    body_line_count > 0
                    and len(english_lines) == body_line_count + 1
                )
                if english and not english.startswith(speaker_en + '\n') and not already_has_storage_speaker:
                    english = speaker_en + '\n' + english
                if not jp_text.startswith(storage_speaker + '\n'):
                    jp_text = storage_speaker + '\n' + jp_text
                storage_item['speaker'] = storage_speaker
            english, jp_text = _insert_mid_speakers(storage_item, english, jp_text)
            part_line_map = item.get(f'{side_prefix}_part_line_map', item.get('part_line_map'))
            storage_jp_lines = item.get(f'{side_prefix}_storage_jp_lines', item.get('storage_jp_lines'))
            storage_line_roles = item.get(f'{side_prefix}_storage_line_roles', item.get('storage_line_roles'))
            storage_part_lines = select_storage_part_lines(
                item,
                side_prefix=side_prefix,
                parts=entry_parts,
                part_line_map=part_line_map,
            )
            if backup_path.name.upper() == 'EVE.MGP' and not storage_part_lines:
                storage_part_lines = build_eve_role_aligned_part_lines(
                    body_english,
                    storage_jp_lines,
                    storage_line_roles,
                )
            if backup_path.name.upper() == 'EVE.MGP' and entry_parts:
                raw_part_lines = [decode_cp932_part_text(part.get('raw_hex')) for part in entry_parts]
                jp_text = '\n'.join(raw_part_lines)
            if offset is not None and english:
                if length == 0:
                    length = calc_length_from_parts(item.get('parts') or []) or calc_text_region_length(backup_data, offset)
                offset_map[offset] = {
                    'english': english,
                    'body_english': body_english,
                    'length': length,
                    'text': jp_text,
                    'parts': entry_parts,
                    'pages': entry_pages,
                    'original_offset': item.get(f'{side_prefix}_original_offset', item.get('original_offset')),
                    'bytecode_region_start': item.get(
                        f'{side_prefix}_bytecode_region_start',
                        item.get('bytecode_region_start'),
                    ),
                    'bytecode_region_end': item.get(
                        f'{side_prefix}_bytecode_region_end',
                        item.get('bytecode_region_end'),
                    ),
                    'part_lines': storage_part_lines,
                    'part_line_map': part_line_map,
                    'storage_jp_lines': storage_jp_lines,
                    'storage_line_roles': storage_line_roles,
                    'label': item.get('label'),
                    'scene_idx': item.get(f'{side_prefix}_scene_idx', item.get('scene_idx')),
                    'scene_entry_index': item.get(
                        f'{side_prefix}_scene_entry_index',
                        item.get('scene_entry_index'),
                    ),
                }

    if not rl_grouped_mode:
        for item in json_data.get('different', []):
            side_prefix = 'scriptf' if is_scriptf else 'script'
            offset = item.get(f'{side_prefix}_offset', item.get('offset'))
            key = 'scriptf_english' if is_scriptf else 'script_english'
            text_key = 'scriptf_text' if is_scriptf else 'script_text'
            raw_key = 'scriptf_raw' if is_scriptf else 'script_raw'
            body_key = 'scriptf_body_text' if is_scriptf else 'script_body_text'
            if backup_path.suffix.lower() == '.mgs':
                parts = item.get(f'{side_prefix}_parts') or []
                pages = []
            else:
                parts = item.get(f'{side_prefix}_parts') or item.get('parts') or []
                pages = item.get(f'{side_prefix}_pages') or item.get('pages') or []
            if parts and all(_part_uses_speaker_slot(part) for part in parts):
                continue
            storage_speaker, speaker_source, projected_mid_speakers = _resolve_storage_speaker_layout(
                item,
                parts,
                side_prefix=side_prefix,
            )
            raw_jp_text = str(item.get(text_key) or "")
            raw_body_text = item.get(body_key)
            diff_jp_text = _select_writeback_base_text(
                raw_jp_text,
                str(raw_body_text) if isinstance(raw_body_text, str) else None,
                storage_speaker=storage_speaker,
                speaker_source=speaker_source,
                projected_mid_speakers=projected_mid_speakers,
            )
            english = choose_translation_text(
                backup_path.name,
                offset,
                item.get(key) or "",
                is_scriptf,
                japanese=raw_jp_text,
            )
            storage_item = {'mid_speakers': projected_mid_speakers, 'parts': parts}
            display_speaker = _resolved_item_speaker(item, side_prefix=side_prefix)
            if speaker_source == 'inherited' and not storage_speaker:
                english = _strip_inherited_speaker_prefix(
                    english,
                    speaker_jp=display_speaker,
                )
            body_english = english
            if storage_speaker:
                speaker_en = SPEAKER_NAME_TABLE.get(storage_speaker, storage_speaker)
                english_lines = english.splitlines() if english else []
                body_line_count = len(str(raw_body_text).splitlines()) if isinstance(raw_body_text, str) and raw_body_text else 0
                already_has_storage_speaker = (
                    body_line_count > 0
                    and len(english_lines) == body_line_count + 1
                )
                if english and not english.startswith(speaker_en + '\n') and not already_has_storage_speaker:
                    english = speaker_en + '\n' + english
                if not diff_jp_text.startswith(storage_speaker + '\n'):
                    diff_jp_text = storage_speaker + '\n' + diff_jp_text
                storage_item['speaker'] = storage_speaker
            english, diff_jp_text = _insert_mid_speakers(storage_item, english, diff_jp_text)
            part_line_map = item.get(f'{side_prefix}_part_line_map', item.get('part_line_map'))
            storage_jp_lines = item.get(f'{side_prefix}_storage_jp_lines', item.get('storage_jp_lines'))
            storage_line_roles = item.get(f'{side_prefix}_storage_line_roles', item.get('storage_line_roles'))
            storage_part_lines = select_storage_part_lines(
                item,
                side_prefix=side_prefix,
                parts=parts,
                part_line_map=part_line_map,
            )
            if backup_path.name.upper() == 'EVE.MGP' and not storage_part_lines:
                storage_part_lines = build_eve_role_aligned_part_lines(
                    body_english,
                    storage_jp_lines,
                    storage_line_roles,
                )
            if backup_path.name.upper() == 'EVE.MGP' and parts:
                raw_part_lines = [decode_cp932_part_text(part.get('raw_hex')) for part in parts]
                diff_jp_text = '\n'.join(raw_part_lines)
            if offset is not None and english:
                original_offset = item.get(f'{side_prefix}_original_offset', item.get('original_offset'))
                bytecode_region_start = item.get(
                    f'{side_prefix}_bytecode_region_start',
                    item.get('bytecode_region_start'),
                )
                bytecode_region_end = item.get(
                    f'{side_prefix}_bytecode_region_end',
                    item.get('bytecode_region_end'),
                )
                if backup_path.suffix.lower() == '.mgs':
                    raw_hex = str(item.get(raw_key) or "")
                    if raw_hex:
                        try:
                            length = len(bytes.fromhex(raw_hex))
                        except ValueError:
                            length = 0
                    else:
                        length = calc_length_from_parts(parts)
                else:
                    length = item.get(f'{side_prefix}_length', item.get('length', 0))
                if length == 0:
                    length = calc_length_from_parts(parts) or calc_text_region_length(backup_data, offset)
                offset_map[offset] = {
                    'english': english,
                    'body_english': body_english,
                    'length': length,
                    'text': diff_jp_text,
                    'parts': parts,
                    'pages': pages,
                    'original_offset': original_offset,
                    'bytecode_region_start': bytecode_region_start,
                    'bytecode_region_end': bytecode_region_end,
                    'part_lines': storage_part_lines,
                    'part_line_map': part_line_map,
                    'storage_jp_lines': storage_jp_lines,
                    'storage_line_roles': storage_line_roles,
                    'label': item.get('label'),
                    'scene_idx': item.get(f'{side_prefix}_scene_idx', item.get('scene_idx')),
                    'scene_entry_index': item.get(
                        f'{side_prefix}_scene_entry_index',
                        item.get('scene_entry_index'),
                    ),
                }

    if backup_path.suffix.lower() == '.mgs':
        return apply_json_to_mgs(backup_path, offset_map, char_map)
    if backup_path.suffix.lower() == '.mgp' and backup_path.name.upper() != 'RL.MGP':
        return apply_json_to_mgp(backup_path, offset_map, char_map)
    if backup_path.name.upper() == 'RL.MGP':
        return apply_json_to_rl_mgp(backup_path, offset_map, char_map)

    handled_offsets: Set[int] = set()
    rl_failed_entries: List[dict] = []
    if backup_path.name.upper() == 'RL.MGP':
        ordered_entries = [
            {'offset': offset, **trans_info}
            for offset, trans_info in sorted(offset_map.items())
        ]
        if rl_grouped_mode:
            for entry in ordered_entries:
                success, error = apply_translation_rl_grouped_entry(
                    data,
                    backup_data,
                    entry,
                    char_map,
                )
                if not success:
                    raise_writeback_failure(
                        backup_path.name,
                        error or 'RL grouped写回失败',
                        offset=int(entry['offset']),
                        japanese=str(entry.get('text') or ""),
                        english=str(entry.get('english') or ""),
                    )
                handled_offsets.add(int(entry['offset']))
                applied += 1
        else:
            for block in build_rl_stream_blocks(ordered_entries, backup_data):
                success, _ = apply_translation_stream_block(data, backup_data, block, char_map)
                if not success:
                    continue
                for entry in block:
                    handled_offsets.add(int(entry['offset']))
                    applied += 1

    # 应用翻译
    for offset, trans_info in sorted(offset_map.items()):
        if offset in handled_offsets:
            continue
        english = str(trans_info['english'])
        orig_length = trans_info['length']
        orig_text = trans_info['text']
        parts = trans_info.get('parts') or []
        pages = trans_info.get('pages') or []
        bytecode_region_start = trans_info.get('bytecode_region_start')
        bytecode_region_end = trans_info.get('bytecode_region_end')
        preferred_part_lines = trans_info.get('part_lines')
        candidates = [english]
        success = False
        error = ""
        used_english = english
        for candidate in candidates:
            used_english = candidate
            if backup_path.name.upper() == 'RL.MGP' and not rl_atomic_mode:
                success, error = apply_translation_rl_region_pack(
                    data,
                    backup_data,
                    offset,
                    orig_length,
                    candidate,
                    char_map,
                    orig_text,
                    preferred_part_lines if candidate == english else None,
                )
                if success:
                    english = candidate
                    break

            success, error = apply_translation_v7(
                data,
                backup_data,
                offset,
                orig_length,
                candidate,
                char_map,
                orig_text,
                parts,
                pages,
                bytecode_region_start,
                bytecode_region_end,
                preferred_part_lines if candidate == english else None,
                line_width,
            )
            if success:
                english = candidate
                break
            if backup_path.name.upper() == 'RL.MGP' and not rl_atomic_mode and not parts:
                success, error = apply_translation_rl_entry_reflow(
                    data,
                    backup_data,
                    offset,
                    orig_length,
                    candidate,
                    char_map,
                    orig_text,
                    parts,
                    preferred_part_lines if candidate == english else None,
                )
                if success:
                    english = candidate
                    break

        if success:
            applied += 1
        else:
            raise_writeback_failure(
                backup_path.name,
                error or '所有候选写回失败',
                offset=offset,
                japanese=orig_text,
                english=english,
                attempted_candidate=used_english,
            )

    if backup_path.name.upper() == 'RL.MGP':
        # Atomic-slot RL uses fixed-width records padded with 0x8140, not a
        # normal NUL-delimited pool. Running whole-file slot scanners here is
        # garbage: they merge multiple records into one giant pseudo-slot and
        # then overwrite correct per-entry writes with truncated junk.
        if not rl_atomic_mode and not rl_grouped_mode:
            patch_rl_exact_untranslated_slots(
                data,
                backup_data,
                [
                    {'offset': offset, **trans_info}
                    for offset, trans_info in sorted(offset_map.items())
                ] if not rl_failed_entries else rl_failed_entries,
                char_map,
            )
            patch_rl_prefix_preserved_slots(data, backup_data, char_map)
        patch_rl_hidden_labels(data, char_map)

    return bytes(data), applied, preserved, skipped, overflow_items


def apply_all_scripts(
    dry_run: bool = False,
    tbl_path: Optional[Path] = None,
    include_rl: bool = False,
):
    """应用所有脚本翻译"""
    resolved_tbl = resolve_tbl_file(tbl_path)

    if not resolved_tbl.exists():
        print(f"错误: TBL文件不存在: {resolved_tbl}")
        return False

    if not BACKUP_DIR.exists():
        print(f"错误: 备份目录不存在: {BACKUP_DIR}")
        return False

    print(f"加载字符表: {resolved_tbl}")
    char_map = load_tbl(resolved_tbl)
    print(f"  字符数: {len(char_map)}")
    print(f"  策略: MGS整段重排 + 其他脚本保守写回 + 解析 <XX> 控制码")

    print("\n检查字符覆盖...")
    all_missing = set()
    json_files = sorted(TRANSLATED_DIR.glob("*.json"))
    json_files = [
        f for f in json_files
        if not f.name.startswith(('xbe_', 'script_overflow', 'script_preserved_original'))
    ]
    if not include_rl:
        json_files = [f for f in json_files if f.name.upper() != 'RL.MGP.JSON']

    for json_path in json_files:
        missing = collect_missing_chars(json_path, char_map)
        all_missing.update(missing)

    if all_missing:
        missing_sample = ''.join(sorted(all_missing)[:30])
        raise WritebackFailure(
            f"码表中缺少 {len(all_missing)} 个字符，停止写回。"
            f"{' 缺失字符示例: ' + missing_sample if missing_sample else ''}"
        )
    print("  所有字符都在码表中 [OK]")

    backup_script_dir = BACKUP_DIR / "Script"
    backup_scriptf_dir = BACKUP_DIR / "Scriptf"

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    script_out = OUTPUT_DIR / "Script"
    scriptf_out = OUTPUT_DIR / "Scriptf"
    script_out.mkdir(parents=True, exist_ok=True)
    scriptf_out.mkdir(parents=True, exist_ok=True)
    if not include_rl:
        stale_rl_script = script_out / "RL.mgp"
        stale_rl_scriptf = scriptf_out / "RL.mgp"
        if stale_rl_script.exists():
            stale_rl_script.unlink()
        if stale_rl_scriptf.exists():
            stale_rl_scriptf.unlink()

    total_applied = 0
    total_failed = 0
    total_skipped = 0
    all_overflow_items = []

    for json_path in json_files:
        base_name = json_path.stem

        with open(json_path, 'r', encoding='utf-8') as f:
            json_data = json.load(f)

        if not isinstance(json_data, dict):
            continue

        # 处理Script
        backup_script = backup_script_dir / base_name
        if backup_script.exists():
            print(f"\n处理 Script/{base_name}")
            result, applied, preserved, skipped, items = apply_json_to_script(
                backup_script, json_data, char_map, is_scriptf=False
            )
            total_applied += applied
            total_failed += preserved
            total_skipped += skipped
            all_overflow_items.extend(items)

            if not dry_run:
                (script_out / base_name).write_bytes(result)
            print(f"  应用: {applied}, 失败: {preserved}, 跳过: {skipped}")

        # 处理Scriptf
        backup_scriptf = backup_scriptf_dir / base_name
        if backup_scriptf.exists():
            print(f"处理 Scriptf/{base_name}")
            result, applied, preserved, skipped, items = apply_json_to_script(
                backup_scriptf, json_data, char_map, is_scriptf=True
            )
            total_applied += applied
            total_failed += preserved
            total_skipped += skipped
            all_overflow_items.extend(items)

            if not dry_run:
                (scriptf_out / base_name).write_bytes(result)
            print(f"  应用: {applied}, 失败: {preserved}, 跳过: {skipped}")

    print(f"\n{'='*60}")
    print(f"统计:")
    print(f"  已应用: {total_applied}")
    print(f"  失败: {total_failed}")
    print(f"  跳过: {total_skipped}")

    report_path = TRANSLATED_DIR / "script_overflow_report.json"
    with open(report_path, 'w', encoding='utf-8') as f:
        json.dump(all_overflow_items, f, ensure_ascii=False, indent=2)
    preserved_path = TRANSLATED_DIR / "script_preserved_original_report.json"
    with open(preserved_path, 'w', encoding='utf-8') as f:
        json.dump(all_overflow_items, f, ensure_ascii=False, indent=2)
    if all_overflow_items:
        print(f"\n问题条目: {report_path}")
    else:
        print(f"\n问题条目: {report_path} [已清空]")

    if not dry_run:
        print(f"\n输出目录: {OUTPUT_DIR}")

    # 验证
    print("\n验证...")
    backup_script = backup_script_dir / "aku_00.mgs"
    output_script = script_out / "aku_00.mgs"
    if backup_script.exists() and output_script.exists():
        backup_data = backup_script.read_bytes()
        output_data = output_script.read_bytes()
        backup_ff = sum(1 for b in backup_data if b == 0xFF)
        output_ff = sum(1 for b in output_data if b == 0xFF)
        print(f"  aku_00.mgs FF控制码: 原始={backup_ff}, 输出={output_ff}")

        if backup_data[:100] == output_data[:100]:
            print("  文件头: [OK]")
        else:
            print("  文件头: [CHANGED]")
        decode_map = resolve_original_decode_map(char_map)
        old_layout = build_mgs_layout(backup_data, decode_map)
        new_layout = build_mgs_layout(output_data, decode_map)
        if old_layout and new_layout and old_layout['orig_entry_count'] == new_layout['orig_entry_count']:
            print(f"  aku_00.mgs 顺序条目数: {new_layout['orig_entry_count']} [OK]")
            print(f"  aku_00.mgs section[2]/[3]: 0x{new_layout['s2']:X} / 0x{new_layout['s3']:X}")
        else:
            print("  aku_00.mgs 顺序条目数: [FAILED]")

    return True


def main():
    import argparse

    parser = argparse.ArgumentParser(description='SMT NINE 脚本翻译应用工具 (显式换行为权威，不做soft-wrap)')
    parser.add_argument('--tbl', type=Path,
                        help='写回使用的TBL文件路径（默认自动优先选择扩容后的完整表）')
    parser.add_argument('--dry-run', action='store_true', help='只检查不写入')
    parser.add_argument('--include-rl', action='store_true', help='包含 RL.mgp（默认跳过，RL 应走专用链）')

    args = parser.parse_args()

    apply_all_scripts(dry_run=args.dry_run, tbl_path=args.tbl, include_rl=args.include_rl)


if __name__ == '__main__':
    main()
