# -*- coding: utf-8 -*-
"""初始化 SQLite 任务数据库并导入已清洗好的词典原料。

用法:
    python src/init_db.py

输入  output/core_words.csv    核心高频词 (entry_type=word)
      output/phrasal_verbs.csv  短语动词   (entry_type=phrase)
      output/lemmas.csv         词形还原表
输出  data/db/vocab.db         SQLite 数据库 (WAL 模式)

幂等性: 已存在的词条不会被覆盖 (INSERT OR IGNORE)。
"""
import csv
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"
DB_PATH = ROOT / "data" / "db" / "vocab.db"
csv.field_size_limit(10 ** 8)


# ── 分级逻辑 ────────────────────────────────────────────────────────────
def classify_level(frq: int, collins: int, entry_type: str) -> str:
    if entry_type == "phrase":
        return "L2"
    if frq <= 1500 or collins >= 4:
        return "L0"
    if frq <= 4500 or collins == 3:
        return "L1"
    if frq <= 8500 or collins == 2:
        return "L2"
    return "L3"


# ── raw_anchor 构建 ────────────────────────────────────────────────────
def build_word_anchor(phonetic, translation, definition):
    parts = []
    if phonetic and phonetic.strip():
        parts.append(f"音标: {phonetic.strip()}")
    if translation and translation.strip():
        parts.append(f"中文: {translation.strip()}")
    if definition and definition.strip():
        parts.append(f"英文: {definition.strip()}")
    return "\n".join(parts)


def build_phrase_anchor(translation_zh, meanings_en, examples):
    parts = []
    if translation_zh and translation_zh.strip():
        parts.append(f"中文: {translation_zh.strip()}")
    if meanings_en and meanings_en.strip():
        parts.append(f"英文: {meanings_en.strip()}")
    if examples and examples.strip():
        parts.append(f"例句: {examples.strip()}")
    return "\n".join(parts)


# ── 数据库连接 ─────────────────────────────────────────────────────────
def get_connection(db_path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def create_tables(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS tasks (
            word        TEXT    PRIMARY KEY,
            entry_type  TEXT    NOT NULL CHECK(entry_type IN ('word','phrase')),
            frq         INTEGER NOT NULL DEFAULT 0,
            collins     INTEGER NOT NULL DEFAULT 0,
            level       TEXT    NOT NULL CHECK(level IN ('L0','L1','L2','L3')),
            raw_anchor  TEXT,
            status      TEXT    NOT NULL DEFAULT 'pending'
                        CHECK(status IN ('pending','drafted','passed','rejected','final','error')),
            draft_json  TEXT,
            review_note TEXT,
            final_json  TEXT,
            retry_count INTEGER NOT NULL DEFAULT 0,
            updated_at  TEXT
        );
        CREATE TABLE IF NOT EXISTS lemmas (
            form          TEXT NOT NULL,
            lemma         TEXT NOT NULL,
            types         TEXT,
            alt_lemmas    TEXT,
            lemma_frq     TEXT,
            lemma_in_core TEXT,
            PRIMARY KEY (form, lemma)
        );
        CREATE INDEX IF NOT EXISTS idx_lemmas_form  ON lemmas(form);
        CREATE INDEX IF NOT EXISTS idx_lemmas_lemma ON lemmas(lemma);
        CREATE INDEX IF NOT EXISTS idx_tasks_level  ON tasks(level);
        CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
        CREATE INDEX IF NOT EXISTS idx_tasks_type   ON tasks(entry_type);
    """)
    conn.commit()


# ── 安全转换 ───────────────────────────────────────────────────────────
def _safe_int(val):
    if val is None:
        return 0
    val = val.strip()
    if not val:
        return 0
    try:
        return int(val)
    except ValueError:
        return 0


# ── 数据导入 ────────────────────────────────────────────────────────────
def import_core_words(conn, csv_path):
    rows = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            word = r["word"].strip()
            if not word:
                continue
            frq = _safe_int(r.get("frq", ""))
            collins = _safe_int(r.get("collins", ""))
            level = classify_level(frq, collins, "word")
            anchor = build_word_anchor(
                r.get("phonetic", ""), r.get("translation", ""), r.get("definition", ""))
            rows.append((word, "word", frq, collins, level, anchor))
    conn.executemany(
        "INSERT OR IGNORE INTO tasks (word,entry_type,frq,collins,level,raw_anchor) VALUES (?,?,?,?,?,?)",
        rows)
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM tasks WHERE entry_type='word'").fetchone()[0]


def import_phrasal_verbs(conn, csv_path):
    rows = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            pv = r["phrasal_verb"].strip()
            if not pv:
                continue
            anchor = build_phrase_anchor(
                r.get("translation_zh", ""), r.get("meanings_en", ""), r.get("examples", ""))
            rows.append((pv, "phrase", 0, 0, "L2", anchor))
    conn.executemany(
        "INSERT OR IGNORE INTO tasks (word,entry_type,frq,collins,level,raw_anchor) VALUES (?,?,?,?,?,?)",
        rows)
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM tasks WHERE entry_type='phrase'").fetchone()[0]


def import_lemmas(conn, csv_path):
    rows = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            form = r["form"].strip()
            lemma = r["lemma"].strip()
            if not form or not lemma:
                continue
            rows.append((form, lemma, r.get("types", ""), r.get("alt_lemmas", ""),
                         r.get("lemma_frq", ""), r.get("lemma_in_core", "")))
    conn.executemany(
        "INSERT OR IGNORE INTO lemmas (form,lemma,types,alt_lemmas,lemma_frq,lemma_in_core) VALUES (?,?,?,?,?,?)",
        rows)
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM lemmas").fetchone()[0]


# ── 统计报告 ────────────────────────────────────────────────────────────
def print_report(conn):
    print("=" * 60)
    print("  SQLite 词典任务数据库 — 入库报告")
    print("=" * 60)
    type_counts = dict(conn.execute(
        "SELECT entry_type, COUNT(*) FROM tasks GROUP BY entry_type").fetchall())
    print(f"\n  word   词条数: {type_counts.get('word', 0):>6,}")
    print(f"  phrase 词条数: {type_counts.get('phrase', 0):>6,}")
    print(f"\n  ── level 分布 ──")
    for level, cnt in conn.execute(
            "SELECT level, COUNT(*) FROM tasks GROUP BY level ORDER BY level"):
        print(f"    {level}: {cnt:>6,}")
    print(f"\n  lemmas 表记录数: {conn.execute('SELECT COUNT(*) FROM lemmas').fetchone()[0]:>6,}")
    print("\n" + "=" * 60)


# ── 主入口 ──────────────────────────────────────────────────────────────
def main():
    print(f"数据库路径: {DB_PATH}")
    print(f"输出目录:   {OUTPUT_DIR}\n")
    conn = get_connection(DB_PATH)
    try:
        create_tables(conn)
        print("[1/3] 表结构创建完毕")
        w = import_core_words(conn, OUTPUT_DIR / "core_words.csv")
        print(f"[2/3] core_words.csv 导入完毕 (word 总数: {w:,})")
        p = import_phrasal_verbs(conn, OUTPUT_DIR / "phrasal_verbs.csv")
        print(f"      phrasal_verbs.csv 导入完毕 (phrase 总数: {p:,})")
        l = import_lemmas(conn, OUTPUT_DIR / "lemmas.csv")
        print(f"[3/3] lemmas.csv 导入完毕 (lemmas 总数: {l:,})")
        print_report(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()

