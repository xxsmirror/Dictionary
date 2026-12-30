# -*- coding: utf-8 -*-
"""src/export_jsonl.py — 全量洗词收尾：导出 JSONL + lemmas TSV。

用法:
    python src/export_jsonl.py

输入  data/db/vocab.db         tasks + lemmas 表
输出  dist/jsonl/a.jsonl … z.jsonl   word 词条（按首字母分桶，字母排序）
      dist/jsonl/phrases.jsonl       phrase 词条（字母排序）
      dist/lemmas.tsv                词形还原表 (form<TAB>lemma)

仅导出 status 为 passed 或 final 的词条。
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "db" / "vocab.db"
DIST_DIR = ROOT / "dist"
JSONL_DIR = DIST_DIR / "jsonl"
LEMMAS_TSV = DIST_DIR / "lemmas.tsv"


def get_connection(db_path):
    conn = sqlite3.connect(str(db_path))
    return conn


def _entry_from_row(row):
    """把 tasks 表的 draft_json / final_json 解析为统一 dict。"""
    word, entry_type, level, draft_json, final_json = row
    for j in (final_json, draft_json):
        if j:
            try:
                data = json.loads(j)
                data["entry_type"] = entry_type
                data["level"] = level
                return data
            except (json.JSONDecodeError, TypeError):
                continue
    return None


def export_words(conn, jsonl_dir):
    """导出 word 词条，按首字母拆分为 a.jsonl … z.jsonl。"""
    rows = conn.execute(
        "SELECT word, entry_type, level, draft_json, final_json "
        "FROM tasks WHERE status IN ('passed','final') AND entry_type='word' "
        "ORDER BY word"
    ).fetchall()

    buckets = {chr(c): [] for c in range(ord('a'), ord('z') + 1)}
    skipped = 0
    for row in rows:
        entry = _entry_from_row(row)
        if entry is None:
            skipped += 1
            continue
        first_char = entry.get("word", "").lower()[:1]
        if first_char in buckets:
            buckets[first_char].append(entry)

    total = 0
    for letter in sorted(buckets):
        path = jsonl_dir / f"{letter}.jsonl"
        lines = [json.dumps(entry, ensure_ascii=False) for entry in buckets[letter]]
        path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        total += len(lines)
    print(f"  word 导出: {total:,} 条 (跳过 {skipped} 条无 JSON)")


def export_phrases(conn, jsonl_dir):
    """导出 phrase 词条到 phrases.jsonl。"""
    rows = conn.execute(
        "SELECT word, entry_type, level, draft_json, final_json "
        "FROM tasks WHERE status IN ('passed','final') AND entry_type='phrase' "
        "ORDER BY word"
    ).fetchall()

    entries = []
    skipped = 0
    for row in rows:
        entry = _entry_from_row(row)
        if entry is None:
            skipped += 1
            continue
        entries.append(entry)

    path = jsonl_dir / "phrases.jsonl"
    lines = [json.dumps(entry, ensure_ascii=False) for entry in entries]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    print(f"  phrase 导出: {len(entries):,} 条 (跳过 {skipped} 条无 JSON)")


def export_lemmas(conn, tsv_path):
    """导出 lemmas 表为 TSV (form<TAB>lemma)。"""
    rows = conn.execute("SELECT form, lemma FROM lemmas ORDER BY form, lemma").fetchall()
    lines = ["\t".join(row) for row in rows]
    tsv_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    print(f"  lemmas 导出: {len(rows):,} 条")


def print_summary(conn):
    print("\n" + "=" * 60)
    print("  导出汇总")
    print("=" * 60)
    for status in ("passed", "final"):
        cnt = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status=?", (status,)
        ).fetchone()[0]
        print(f"  {status}: {cnt:>6,}")
    total = conn.execute(
        "SELECT COUNT(*) FROM tasks WHERE status IN ('passed','final')"
    ).fetchone()[0]
    print(f"  合计:   {total:>6,}")
    print("=" * 60)


def main():
    print(f"数据库: {DB_PATH}")
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    JSONL_DIR.mkdir(parents=True, exist_ok=True)

    conn = get_connection(DB_PATH)
    try:
        print("[1/3] 导出 word → a.jsonl … z.jsonl")
        export_words(conn, JSONL_DIR)
        print("[2/3] 导出 phrase → phrases.jsonl")
        export_phrases(conn, JSONL_DIR)
        print("[3/3] 导出 lemmas → lemmas.tsv")
        export_lemmas(conn, LEMMAS_TSV)
        print_summary(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
