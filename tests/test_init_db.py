# -*- coding: utf-8 -*-
"""tests/test_init_db.py — 用模拟小数据测试入库、分级逻辑和幂等性。"""
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from init_db import (
    classify_level, build_word_anchor, build_phrase_anchor,
    _safe_int, import_core_words, import_phrasal_verbs, import_lemmas,
    create_tables, get_connection,
)

CORE_FIELDS = ["rank","word","phonetic","translation","definition","collins","oxford","tag","bnc","frq","exchange"]
PV_FIELDS = ["phrasal_verb","translation_zh","meanings_en","examples","forms","n_senses","ecdict_headword"]
LEMMA_FIELDS = ["form","lemma","types","alt_lemmas","lemma_frq","lemma_in_core"]


def _write_csv(path, fieldnames, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def tmp_db(tmp_path):
    db_path = tmp_path / "vocab.db"
    conn = get_connection(db_path)
    create_tables(conn)
    yield db_path, conn
    conn.close()


@pytest.fixture
def tmp_csvs(tmp_path):
    return tmp_path / "core_words.csv", tmp_path / "phrasal_verbs.csv", tmp_path / "lemmas.csv"


class TestClassifyLevel:
    def test_l0_low_frq(self):
        assert classify_level(100, 0, "word") == "L0"
    def test_l0_high_collins(self):
        assert classify_level(9999, 5, "word") == "L0"
    def test_l1_mid_frq(self):
        assert classify_level(2000, 0, "word") == "L1"
    def test_l1_collins3(self):
        assert classify_level(9999, 3, "word") == "L1"
    def test_l2_high_frq(self):
        assert classify_level(6000, 0, "word") == "L2"
    def test_l2_collins2(self):
        assert classify_level(9999, 2, "word") == "L2"
    def test_l3_high_all(self):
        assert classify_level(9000, 1, "word") == "L3"
    def test_phrase_always_l2(self):
        assert classify_level(0, 0, "phrase") == "L2"
    def test_phrase_ignores_frq(self):
        assert classify_level(100, 5, "phrase") == "L2"


class TestBuildAnchor:
    def test_word_anchor_full(self):
        r = build_word_anchor("/həˈloʊ/", "你好", "hello")
        assert "音标: /həˈloʊ/" in r
        assert "中文: 你好" in r
        assert "英文: hello" in r
    def test_word_anchor_empty(self):
        assert build_word_anchor("", "", "") == ""
    def test_word_anchor_partial(self):
        r = build_word_anchor("", "你好", "")
        assert "中文: 你好" in r
        assert "音标" not in r
    def test_phrase_anchor_full(self):
        r = build_phrase_anchor("放下", "put down", "Please put it down.")
        assert "中文: 放下" in r
        assert "英文: put down" in r
        assert "例句: Please put it down." in r
    def test_phrase_anchor_empty(self):
        assert build_phrase_anchor("", "", "") == ""


class TestImport:
    def test_import_core_words(self, tmp_db, tmp_csvs):
        _, conn = tmp_db
        core, _, _ = tmp_csvs
        _write_csv(core, CORE_FIELDS, [
            {"rank":"1","word":"hello","phonetic":"/həˈloʊ/","translation":"你好",
             "definition":"hello","collins":"5","oxford":"1","tag":"","bnc":"100","frq":"100","exchange":""},
            {"rank":"2","word":"world","phonetic":"/wɜːrld/","translation":"世界",
             "definition":"world","collins":"3","oxford":"0","tag":"","bnc":"200","frq":"3000","exchange":""},
        ])
        count = import_core_words(conn, core)
        assert count == 2
        row = conn.execute("SELECT * FROM tasks WHERE word='hello'").fetchone()
        assert row[1] == "word"
        assert row[2] == 100
        assert row[3] == 5
        assert row[4] == "L0"

    def test_import_phrasal_verbs(self, tmp_db, tmp_csvs):
        _, conn = tmp_db
        _, pv, _ = tmp_csvs
        _write_csv(pv, PV_FIELDS, [
            {"phrasal_verb":"give up","translation_zh":"放弃",
             "meanings_en":"to stop trying","examples":"Don't give up.",
             "forms":"","n_senses":"1","ecdict_headword":"give up"},
        ])
        count = import_phrasal_verbs(conn, pv)
        assert count == 1
        row = conn.execute("SELECT * FROM tasks WHERE word='give up'").fetchone()
        assert row[1] == "phrase"
        assert row[4] == "L2"

    def test_import_lemmas(self, tmp_db, tmp_csvs):
        _, conn = tmp_db
        _, _, lemma = tmp_csvs
        _write_csv(lemma, LEMMA_FIELDS, [
            {"form":"was","lemma":"be","types":"past","alt_lemmas":"","lemma_frq":"1","lemma_in_core":"1"},
            {"form":"were","lemma":"be","types":"past","alt_lemmas":"","lemma_frq":"1","lemma_in_core":"1"},
        ])
        count = import_lemmas(conn, lemma)
        assert count == 2
        row = conn.execute("SELECT * FROM lemmas WHERE form='was'").fetchone()
        assert row[1] == "be"


class TestIdempotency:
    def test_rerun_does_not_overwrite(self, tmp_db, tmp_csvs):
        _, conn = tmp_db
        core, _, _ = tmp_csvs
        _write_csv(core, CORE_FIELDS, [
            {"rank":"1","word":"test","phonetic":"","translation":"测试",
             "definition":"test","collins":"0","oxford":"0","tag":"","bnc":"0","frq":"100","exchange":""},
        ])
        import_core_words(conn, core)
        conn.execute("UPDATE tasks SET status='drafted' WHERE word='test'")
        conn.commit()
        import_core_words(conn, core)
        status = conn.execute("SELECT status FROM tasks WHERE word='test'").fetchone()[0]
        assert status == "drafted"

    def test_rerun_lemmas_idempotent(self, tmp_db, tmp_csvs):
        _, conn = tmp_db
        _, _, lemma = tmp_csvs
        _write_csv(lemma, LEMMA_FIELDS, [
            {"form":"go","lemma":"go","types":"","alt_lemmas":"","lemma_frq":"","lemma_in_core":""},
        ])
        import_lemmas(conn, lemma)
        c1 = conn.execute("SELECT COUNT(*) FROM lemmas").fetchone()[0]
        import_lemmas(conn, lemma)
        c2 = conn.execute("SELECT COUNT(*) FROM lemmas").fetchone()[0]
        assert c1 == c2 == 1



class TestSafeInt:
    def test_normal(self):
        assert _safe_int("42") == 42
    def test_empty(self):
        assert _safe_int("") == 0
    def test_none(self):
        assert _safe_int(None) == 0
    def test_whitespace(self):
        assert _safe_int("  ") == 0
    def test_non_numeric(self):
        assert _safe_int("abc") == 0
