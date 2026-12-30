# -*- coding: utf-8 -*-
"""从 ECDICT + 开源短语动词清单生成词典原料表。运行：python build_vocab.py

输入  data/raw/ecdict.csv                          ECDICT 全量词库
      data/sources/danilo_common-phrasals-verbs.csv  短语动词主清单（2,682 条）
      data/sources/wecan_phrasal.verbs.build.json    仅取其 derivatives 作为短语动词变形
输出  output/core_words.csv          主词库：frq 前 10,000 词
      output/core_words_collins.csv  备选词库：collins >= 1 的 13,633 词
      output/lemmas.csv              词形还原表：变形 -> 原形
      output/phrasal_verbs.csv       短语动词表
"""
import collections
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC, OUT = ROOT / "data", ROOT / "output"
OUT.mkdir(exist_ok=True)
csv.field_size_limit(10 ** 8)

# exchange 类型码 -> 可读名（README 定义了 p/d/i/3/s/r/t，f 是数据里额外出现的不规则复数）
TYPE_NAMES = {"p": "past", "d": "past_participle", "i": "present_participle",
              "3": "third_person_singular", "s": "plural", "r": "comparative",
              "t": "superlative", "f": "plural_variant"}
CORE_FIELDS = ["rank", "word", "phonetic", "translation", "definition",
               "collins", "oxford", "tag", "bnc", "frq", "exchange"]
LEMMA_FIELDS = ["form", "lemma", "types", "alt_lemmas", "lemma_frq", "lemma_in_core"]
PV_FIELDS = ["phrasal_verb", "translation_zh", "meanings_en", "examples",
             "forms", "n_senses", "ecdict_headword"]
# 源清单里 6 条漏了空格的词条：前 5 条按常见写法补空格，leaving 不是短语动词直接丢弃
FIXES = {"fitup": "fit up", "hangon": "hang on", "lookupon": "look upon",
         "runout": "run out", "turnon": "turn on"}
PLACEHOLDER = re.compile(r"\b(something|somebody|someone|oneself|sb|sth|one)\b")


def num(s):
    return int(s) if s and s.strip().isdigit() else 0


def write_csv(name, fields, records):
    with open(OUT / name, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(records)


def load_ecdict():
    with open(SRC / "raw" / "ecdict.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows, {r["word"].strip().lower(): r for r in rows}


def ecdict_view(r, rank):
    """ECDICT 原始行 -> 输出行。原库里 0 表示“无排名/无星级”，统一留空以示缺失。"""
    return {"rank": rank, "word": r["word"], "phonetic": r["phonetic"],
            "translation": r["translation"], "definition": r["definition"],
            "collins": r["collins"], "oxford": r["oxford"], "tag": r["tag"],
            "bnc": r["bnc"] if num(r["bnc"]) else "", "frq": r["frq"], "exchange": r["exchange"]}


def build_core(rows):
    # frq 升序；并列时 bnc 靠前优先，再按字母序。第 10,000 名的 frq=11372 无并列，切分干净
    ranked = sorted((r for r in rows if num(r["frq"]) > 0),
                    key=lambda r: (num(r["frq"]), num(r["bnc"]) or 10 ** 9, r["word"]))
    write_csv("core_words.csv", CORE_FIELDS, [ecdict_view(r, i) for i, r in enumerate(ranked[:10000], 1)])
    collins = sorted((r for r in rows if num(r["collins"]) >= 1),
                     key=lambda r: (-num(r["collins"]), num(r["frq"]) or 10 ** 9, num(r["bnc"]) or 10 ** 9, r["word"]))
    write_csv("core_words_collins.csv", CORE_FIELDS, [ecdict_view(r, i) for i, r in enumerate(collins, 1)])
    return {r["word"].strip().lower() for r in ranked[:10000]}


def build_lemmas(rows, by, core):
    """拆 exchange，两个方向互相补全：
    ① 变形行自带 0:<原形>/1:<类型>            —— 权威映射（58,625 行）
    ② 原形行列出 p/d/i/3/s/r/t/f:<变形>       —— 补上没有独立词条的变形（如 was->be）
    """
    maps = collections.defaultdict(lambda: {"lemmas": set(), "types": set()})

    def add(form, lemma, codes):
        form, lemma = form.strip().lower(), lemma.strip().lower()
        if not form or not lemma or form == lemma or lemma not in by:
            return  # 去掉自环，以及原形不在 ECDICT 的脏映射（如 abacuses->abacuse）
        maps[form]["lemmas"].add(lemma)
        maps[form]["types"].update(c for c in codes if c in TYPE_NAMES)

    for r in rows:
        ex = r["exchange"].strip()
        if not ex:
            continue
        w, items = r["word"].strip().lower(), collections.defaultdict(list)
        for item in ex.split("/"):
            if ":" in item:
                k, v = item.split(":", 1)
                if v.strip():
                    items[k.strip()].append(v.strip())
        for lemma in items.get("0", []):
            add(w, lemma, items.get("1", [""])[0])
        for code in TYPE_NAMES:
            for form in items.get(code, []):
                add(form, w, code)

    out = []
    for form in sorted(maps):
        e = maps[form]
        # 一个变形对应多个原形时，先选词频高的；其余进 alt_lemmas
        best, *rest = sorted(e["lemmas"], key=lambda l: (num(by[l]["frq"]) or 10 ** 9, -num(by[l]["collins"]), l))
        out.append({"form": form, "lemma": best,
                    "types": "|".join(TYPE_NAMES[c] for c in TYPE_NAMES if c in e["types"]),
                    "alt_lemmas": "|".join(rest), "lemma_frq": num(by[best]["frq"]) or "",
                    "lemma_in_core": "1" if best in core else ""})
    write_csv("lemmas.csv", LEMMA_FIELDS, out)
    return out


def build_phrasal(by):
    with open(SRC / "sources" / "wecan_phrasal.verbs.build.json", encoding="utf-8") as f:
        forms = {k.lower(): v.get("derivatives") or [] for k, v in json.load(f).items()}
    with open(SRC / "sources" / "danilo_common-phrasals-verbs.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))

    senses = collections.defaultdict(list)  # 短语 -> [(英文释义, 英文例句), ...]（一个短语可有多个义项）
    for r in rows:
        pv = FIXES.get(" ".join(r["phrasal"].lower().split()), " ".join(r["phrasal"].lower().split()))
        if " " in pv:
            senses[pv].append((r["meaning"].strip(), r["phrase"].strip()))

    out = []
    for pv in sorted(senses):
        seen, meanings, examples = set(), [], []
        for meaning, example in senses[pv]:
            key = meaning.lower().rstrip(" .")
            if key and key not in seen:
                seen.add(key)
                meanings.append(meaning)
            if example and example not in examples:
                examples.append(example)
        # 中文释义：ECDICT 有同名词条就直接取；否则去掉 something/somebody 占位词再查（look something up -> look up）
        norm = " ".join(PLACEHOLDER.sub(" ", pv).split())
        head = pv if pv in by else (norm if norm in by else "")
        # wecan 的 derivatives 有 159 条串到了更短的短语上（bail out of 配成 bail out 的变形），
        # 只保留尾部与短语一致的（abides by / gave up / looking forward to）
        rest = " " + pv.split(" ", 1)[1]
        out.append({"phrasal_verb": pv,
                    "translation_zh": by[head]["translation"].strip() if head else "",
                    "meanings_en": " | ".join(meanings), "examples": " | ".join(examples),
                    "forms": " | ".join(d for d in forms.get(pv, []) if d.lower().endswith(rest)),
                    "n_senses": len(meanings), "ecdict_headword": head})
    write_csv("phrasal_verbs.csv", PV_FIELDS, out)
    return out


if __name__ == "__main__":
    rows, by = load_ecdict()
    core = build_core(rows)
    lemmas = build_lemmas(rows, by, core)
    pvs = build_phrasal(by)
    print(f"core_words.csv         {len(rows):,} 行源数据 -> 10,000 词 (frq 前 10,000)")
    print(f"core_words_collins.csv collins>=1 -> {sum(1 for r in rows if num(r['collins']) >= 1):,} 词")
    print(f"lemmas.csv             {len(lemmas):,} 个变形 -> 原形；多原形歧义 {sum(1 for x in lemmas if x['alt_lemmas']):,} 个；原形在主词库内 {sum(1 for x in lemmas if x['lemma_in_core']):,} 个")
    print(f"phrasal_verbs.csv      {len(pvs):,} 条短语动词；配到中文释义 {sum(1 for x in pvs if x['translation_zh']):,} 条；带变形 {sum(1 for x in pvs if x['forms']):,} 条")
