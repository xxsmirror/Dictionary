# -*- coding: utf-8 -*-
"""src/build_release_db.py — 一键构建只读优化版成品数据库。

用法:
    python src/build_release_db.py

输入  dist/jsonl/a.jsonl … z.jsonl   word 词条 JSONL
      dist/jsonl/phrases.jsonl       phrase 词条 JSONL
      dist/lemmas.tsv                词形还原表 (form<TAB>lemma)
输出  dist/dictionary_release.db     只读优化版成品数据库

entries 表:  word(PK), entry_type, level, short_zh, full_zh, note_json
lemmas  表:  variant(PK), lemma
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = ROOT / "dist"
JSONL_DIR = DIST_DIR / "jsonl"
LEMMAS_TSV = DIST_DIR / "lemmas.tsv"
RELEASE_DB = DIST_DIR / "dictionary_release.db"


def get_connection(db_path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    return conn


def _read_jsonl(path):
    """读取 JSONL 文件，返回条数列表。"""
    if not path.exists():
        return []
    entries = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def _read_lemmas_tsv(path):
    """读取 lemmas.tsv，返回 (variant, lemma) 元组列表。"""
    if not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                rows.append((parts[0], parts[1]))
    return rows


def create_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS entries (
            word        TEXT    PRIMARY KEY,
            entry_type  TEXT    NOT NULL CHECK(entry_type IN ('word','phrase')),
            level       TEXT    NOT NULL CHECK(level IN ('L0','L1','L2','L3')),
            short_zh    TEXT    NOT NULL,
            full_zh     TEXT    NOT NULL,
            note_json   TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS lemmas (
            variant     TEXT    PRIMARY KEY,
            lemma       TEXT    NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_entries_level       ON entries(level);
        CREATE INDEX IF NOT EXISTS idx_entries_type        ON entries(entry_type);
        CREATE INDEX IF NOT EXISTS idx_lemmas_lemma       ON lemmas(lemma);
    """)
    conn.commit()


def load_entries(conn):
    """从 JSONL 文件加载词条到 entries 表。"""
    import re
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from prompts import _clean_short_zh

    entries = []
    # word 词条: a.jsonl … z.jsonl
    for letter in [chr(c) for c in range(ord('a'), ord('z') + 1)]:
        entries.extend(_read_jsonl(JSONL_DIR / f"{letter}.jsonl"))
    # phrase 词条
    entries.extend(_read_jsonl(JSONL_DIR / "phrases.jsonl"))

    rows = []
    for e in entries:
        word = e.get("word", "")
        entry_type = e.get("entry_type", "word")
        level = e.get("level", "L2")
        short_zh = _clean_short_zh(e.get("short_zh", ""))
        full_zh = e.get("full_zh", "")
        note_json = json.dumps(e.get("note", {}), ensure_ascii=False)
        if not word or not short_zh:
            continue
        rows.append((word, entry_type, level, short_zh, full_zh, note_json))

    conn.executemany(
        "INSERT OR REPLACE INTO entries (word,entry_type,level,short_zh,full_zh,note_json) "
        "VALUES (?,?,?,?,?,?)",
        rows
    )
    conn.commit()
    print(f"  entries 导入: {len(rows):,} 条")
    return len(rows)


def load_lemmas(conn):
    """从 TSV 加载词形还原表到 lemmas 表。"""
    rows = _read_lemmas_tsv(LEMMAS_TSV)
    conn.executemany(
        "INSERT OR REPLACE INTO lemmas (variant, lemma) VALUES (?,?)",
        rows
    )
    conn.commit()
    print(f"  lemmas  导入: {len(rows):,} 条")


def print_report(conn):
    print("\n" + "=" * 60)
    print("  成品数据库报告")
    print("=" * 60)

    total = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    print(f"\n  entries 总数: {total:,}")

    for level, cnt in conn.execute(
            "SELECT level, COUNT(*) FROM entries GROUP BY level ORDER BY level"):
        print(f"    {level}: {cnt:>6,}")

    type_counts = dict(conn.execute(
        "SELECT entry_type, COUNT(*) FROM entries GROUP BY entry_type").fetchall())
    print(f"\n  word:   {type_counts.get('word', 0):>6,}")
    print(f"  phrase: {type_counts.get('phrase', 0):>6,}")

    lemma_count = conn.execute("SELECT COUNT(*) FROM lemmas").fetchone()[0]
    print(f"\n  lemmas  总数: {lemma_count:,}")

    db_size = RELEASE_DB.stat().st_size
    print(f"\n  数据库文件大小: {db_size:,} bytes ({db_size/1024:.1f} KB)")
    print("=" * 60)


def main():
    print(f"输出目录: {DIST_DIR}")
    print(f"成品数据库: {RELEASE_DB}\n")

    # 删除旧库
    if RELEASE_DB.exists():
        RELEASE_DB.unlink()
        print("  已删除旧版数据库")

    conn = get_connection(RELEASE_DB)
    try:
        print("[1/3] 建表")
        create_schema(conn)

        print("[2/3] 导入词条 + 词形还原")
        load_entries(conn)
        load_lemmas(conn)

        print("[3/3] VACUUM 压缩")
        conn.execute("VACUUM")

        print_report(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
