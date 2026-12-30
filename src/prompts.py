# -*- coding: utf-8 -*-
"""src/prompts.py — 三轮提示词 + Pydantic 数据契约。"""
import json
import re
from pydantic import BaseModel, Field, field_validator

# ── Pydantic 数据契约 ─────────────────────────────────────────────────
class Example(BaseModel):
    en: str = Field(..., min_length=3, description="Reddit/YouTube 真实自然口语例句")
    zh: str = Field(..., min_length=2, description="地道中文意译")

class Note(BaseModel):
    core_image: str = Field(..., min_length=4, description="1-2句大白话核心意象")
    register_tone: str = Field(..., min_length=2, description="语域与感情色彩")
    nuances: str = Field(..., min_length=2, description="易混近义词辨析")
    examples: list[Example] = Field(..., min_length=2, max_length=2)

class DictEntry(BaseModel):
    word: str = Field(..., description="必须与输入词头完全一致")
    short_zh: str = Field(..., description="1-6个纯中文字符的行内微注释")
    full_zh: str = Field(..., description="1-3个核心中文义项，分号隔开")
    note: Note

    @field_validator("short_zh")
    @classmethod
    def validate_short_zh(cls, v):
        v = v.strip()
        if not (1 <= len(v) <= 6):
            raise ValueError(f"short_zh 必须 1-6 字，当前 {len(v)} 字: {v!r}")
        # 禁止标点、括号、英文缩写、词性标记
        if re.search(r'[nNvV.\[\]()（）;；,，:：]', v):
            raise ValueError(f"short_zh 含违禁字符: {v!r}")
        # 必须全是中文字符
        if not all('\u4e00' <= c <= '\u9fff' for c in v):
            raise ValueError(f"short_zh 必须纯中文: {v!r}")
        return v

    @field_validator("word")
    @classmethod
    def validate_word(cls, v, info):
        # word 会被 pipeline 层与输入核对，这里只保证非空
        if not v or not v.strip():
            raise ValueError("word 不能为空")
        return v.strip()


# ── 序列化工具 ─────────────────────────────────────────────────────────
def entry_to_json(entry: DictEntry) -> str:
    return entry.model_dump_json(indent=2)


# short_zh 轻量清洗：模型偶尔会用分号/顿号/斜杠塞多个义项，
# 在 Pydantic 校验前先按分隔符切分、只保留第一个义项，再去掉首尾空格与标点。
_SHORT_ZH_SPLIT_RE = re.compile(r"[;；、/｜|]")
_SHORT_ZH_TRIM_CHARS = " \t\r\n()（）[]【】{}<>《》,，。.:：;；、!！?？\"'“”'"


def _clean_short_zh(raw):
    """把 '称重；表态' 这类多义项串清洗成 '称重'。"""
    if not raw:
        return raw
    first = _SHORT_ZH_SPLIT_RE.split(raw.strip())[0]
    return first.strip(_SHORT_ZH_TRIM_CHARS).strip()


def entries_from_json(raw: str) -> list[DictEntry]:
    """解析 LLM 返回的 JSON 数组为 DictEntry 列表。"""
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("期望 JSON 数组")
    cleaned = []
    for item in data:
        if isinstance(item, dict) and "short_zh" in item:
            item = dict(item)
            item["short_zh"] = _clean_short_zh(item["short_zh"])
        cleaned.append(item)
    return [DictEntry(**item) for item in cleaned]


# ── 三轮提示词 ────────────────────────────────────────────────────────

DRAFT_SYSTEM = """\
你是一位资深英汉词典编纂家兼认知语言学专家。你的任务是将原始词典锚点加工为面向中国英语学习者的精炼词条。

【输出格式】严格返回 JSON 数组，每个对象包含：
  word       — 单词原形（与输入词头完全一致，不得改写）
  short_zh   — 严格 1–6 个纯中文字符，用于网页正文行内微注释。
               ★ 基础词（如 cat/dog）单字最自然，如"猫""狗"。
               ★ 其余词提炼"当代最高频、最核心的 1 个含义"，2–4 个字最理想！
               ★ 严禁为了塞进多个义项把两个不相关的词硬拼成四字词
                 （例如不要写"崩溃拆解"，直接写"崩溃"；不要写"利用杠杆"，直接写"借力"）
               ★ 像 call out 这类现代常用短语，优先取"当众点破/点名批评"而非过时的"大声叫阵"
               禁止：词性缩写(n./v.)、括号、分号、标点、英文。
               必须精准凝练，一眼可辨核心含义。
  full_zh    — 1–3 个最常用核心中文义项，用分号隔开。
               必须包含高频熟词僻义，拒绝冗长堆砌。
  note       — 对象，含：
    core_image    — 1–2 句大白话中文核心意象，串起所有引申义。
    register_tone — 语域与感情色彩（如"正式书面"/"日常口语"/"略带讽刺贬义"）。
    nuances       — 1–2 个易混近义词的微妙边界辨析；无明显易混词则简写常见误区。
    examples      — 严格 2 条数组，每条 { en, zh }。
                    英文必须是 Reddit/YouTube 真实自然口语，严禁教科书腔。
                    中文意译要地道自然。

【严禁】编造词源、用英文原词循环解释、例句假大空像翻译腔。"""

DRAFT_USER_TEMPLATE = """\
请为以下 {n} 个词生成精炼词条。

{anchors}

严格返回包含 {n} 个对象的 JSON 数组，格式如下：
[
  {{"word": "...", "short_zh": "...", "full_zh": "...",
    "note": {{"core_image": "...", "register_tone": "...",
              "nuances": "...", "examples": [{{"en": "...", "zh": "..."}}, {{"en": "...", "zh": "..."}}]}}}}
]"""

REVIEW_SYSTEM = """\
你是一位极其挑剔的词典质检员。你将收到第一轮生成的词条 JSON 数组，请逐条检查：

重点抓：
1. short_zh 是否超字数或含废话/标点/英文缩写
   ★ 是否把两个不相关的词硬拼成四字词（如"崩溃拆解"而非"崩溃"，"利用杠杆"而非"借力"）
   ★ 是否提炼了当代最高频的核心含义（2-4 字最理想，基础词可单字）
   ★ 现代常用短语是否取了过时含义（如 call out 取"当众点破"而非"大声叫阵"）
2. 是否用英文原词循环解释（而非真正翻译）
3. 例句是否假大空、像翻译腔而非真实口语
4. 是否漏掉高频熟词僻义

对每条给出判定：
  "passed"  — 质量合格
  "rejected" — 不合格，reason 中写明简短修改意见（不超过 30 字）

返回 JSON 数组：[{{"word": "...", "verdict": "passed|rejected", "reason": "..."}}, ...]"""

REVIEW_USER_TEMPLATE = """\
请质检以下第一轮生成的词条：

{draft_json}

返回包含相同数量对象的 JSON 数组。"""

REWRITE_SYSTEM = """\
你是一位词典终审编辑。你将收到被 rejected 的词条及其质检意见，请根据意见定向重写。

要求：
- 保留合格的部分，精准修改被指出的问题
- 其余字段格式与第一轮完全一致
- 返回 JSON 数组，只包含被重写的词条"""

REWRITE_USER_TEMPLATE = """\
请根据以下质检意见重写被 rejected 的词条：

{draft_json}

质检意见：
{review_notes}

返回 JSON 数组。"""
