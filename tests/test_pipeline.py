# -*- coding: utf-8 -*-
"""tests/test_pipeline.py — Pydantic 校验 + 状态机流转测试。"""
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from prompts import DictEntry, Example, Note, entries_from_json


class TestShortZh:
    def test_valid_2chars(self):
        e = DictEntry(word="test", short_zh="测试", full_zh="测试义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))
        assert e.short_zh == "测试"

    def test_valid_6chars(self):
        e = DictEntry(word="test", short_zh="六个字的注释", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))
        assert len(e.short_zh) == 6

    def test_valid_1char(self):
        e = DictEntry(word="test", short_zh="猫", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))
        assert e.short_zh == "猫"

    def test_too_short(self):
        with pytest.raises(Exception):
            DictEntry(word="test", short_zh="", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))

    def test_too_long(self):
        with pytest.raises(Exception):
            DictEntry(word="test", short_zh="七个字以上的注释啊", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))

    def test_contains_period(self):
        with pytest.raises(Exception):
            DictEntry(word="test", short_zh="n.测试", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))

    def test_contains_bracket(self):
        with pytest.raises(Exception):
            DictEntry(word="test", short_zh="[测试]", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))

    def test_contains_semicolon(self):
        with pytest.raises(Exception):
            DictEntry(word="test", short_zh="测试;注释", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))


class TestExamples:
    def test_two_examples_ok(self):
        e = DictEntry(word="test", short_zh="测试", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))
        assert len(e.note.examples) == 2

    def test_one_example_fails(self):
        with pytest.raises(Exception):
            DictEntry(word="test", short_zh="测试", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。")]))

    def test_three_examples_fails(self):
        with pytest.raises(Exception):
            DictEntry(word="test", short_zh="测试", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。"),
                                   Example(en="Third test.", zh="第三个测试。")]))


class TestEntriesFromJson:
    def test_valid_json_array(self):
        raw = """[{"word":"hello","short_zh":"你好","full_zh":"问候;招呼",
            "note":{"core_image":"打招呼的核心意象","register_tone":"日常口语",
                   "nuances":"与hey的区别","examples":[
                       {"en":"Hey, how's it going?","zh":"嘿，最近怎么样？"},
                       {"en":"I said hello to her.","zh":"我跟她打了招呼。"}]}}]"""
        entries = entries_from_json(raw)
        assert len(entries) == 1
        assert entries[0].word == "hello"

    def test_invalid_json_raises(self):
        with pytest.raises(Exception):
            entries_from_json("not json")

    def test_not_array_raises(self):
        with pytest.raises(Exception):
            entries_from_json('{"word": "test"}')

    def test_short_zh_violation_in_json(self):
        raw = """[{"word":"test","short_zh":"n.测试","full_zh":"义",
            "note":{"core_image":"核心","register_tone":"日常",
                   "nuances":"辨析","examples":[
                       {"en":"test","zh":"测试"},{"en":"test2","zh":"测试2"}]}}]"""
        with pytest.raises(Exception):
            entries_from_json(raw)


    def test_contains_english(self):
        with pytest.raises(Exception):
            DictEntry(word="test", short_zh="test测试", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))

    def test_pure_chinese_ok(self):
        e = DictEntry(word="test", short_zh="精炼注释", full_zh="义",
                      note=Note(core_image="核心意象", register_tone="日常",
                               nuances="辨析", examples=[
                                   Example(en="This is a test.", zh="这是测试。"),
                                   Example(en="Another test.", zh="另一个测试。")]))
        assert all('\u4e00' <= c <= '\u9fff' for c in e.short_zh)


class TestSlidingWindowRateLimiter:
    """验证 SlidingWindowRateLimiter 的限流行为。"""

    def test_allows_within_limit(self):
        """在 RPM 限额内应立即放行，不做无谓等待。"""
        import asyncio
        from pipeline import SlidingWindowRateLimiter

        async def _run():
            # 120 RPM → 1s 内最多 120 个请求；快速发 5 个不应有明显延迟
            limiter = SlidingWindowRateLimiter(rpm=120, window=1.0)
            start = asyncio.get_event_loop().time()
            for _ in range(5):
                await limiter.acquire()
            elapsed = asyncio.get_event_loop().time() - start
            assert elapsed < 0.5, f"5 个请求耗时 {elapsed:.2f}s，预期应远小于 0.5s"

        asyncio.run(_run())

    def test_blocks_when_limit_reached(self):
        """达到窗口限额后应阻塞等待，直到最旧请求滑出窗口。"""
        import asyncio
        from pipeline import SlidingWindowRateLimiter

        async def _run():
            # 60 RPM / 1s 窗口 → 每秒最多 60 个请求
            limiter = SlidingWindowRateLimiter(rpm=60, window=1.0)
            # 先打满 60 个
            for _ in range(60):
                await limiter.acquire()
            # 第 61 个应等待 ≥ ~1s（直到第 1 个滑出窗口）
            start = asyncio.get_event_loop().time()
            await limiter.acquire()
            elapsed = asyncio.get_event_loop().time() - start
            assert elapsed >= 0.5, f"第 61 个请求等待仅 {elapsed:.2f}s，预期 ≥ 0.5s"

        asyncio.run(_run())


class TestBatchSizes:
    """验证各阶段打包大小：draft=5, rewrite=5, review=10。"""

    def test_draft_batch_size_5(self):
        words = [f"w{i}" for i in range(12)]
        batches = [words[i:i+5] for i in range(0, len(words), 5)]
        assert len(batches) == 3       # 5 + 5 + 2
        assert batches[0] == words[0:5]
        assert batches[1] == words[5:10]
        assert batches[2] == words[10:12]

    def test_review_batch_size_10(self):
        words = [f"w{i}" for i in range(25)]
        batches = [words[i:i+10] for i in range(0, len(words), 10)]
        assert len(batches) == 3       # 10 + 10 + 5
        assert batches[0] == words[0:10]
        assert batches[1] == words[10:20]
        assert batches[2] == words[20:25]

    def test_rewrite_batch_size_5(self):
        words = [f"w{i}" for i in range(12)]
        batches = [words[i:i+5] for i in range(0, len(words), 5)]
        assert len(batches) == 3       # 5 + 5 + 2
        assert batches[0] == words[0:5]
        assert batches[1] == words[5:10]
        assert batches[2] == words[10:12]

    def test_review_batch_size_constant(self):
        from pipeline import REVIEW_BATCH_SIZE
        assert REVIEW_BATCH_SIZE == 10

    def test_draft_batch_size_constant(self):
        from pipeline import BATCH_SIZE
        assert BATCH_SIZE == 5


class TestExtractJsonArray:
    """验证 _extract_json_array 对思考标签 / markdown 代码块的容错。"""

    def test_plain_array(self):
        from pipeline import _extract_json_array
        out = _extract_json_array('[{"word":"a"},{"word":"b"}]')
        assert out == [{"word": "a"}, {"word": "b"}]

    def test_strips_thinking_tags(self):
        from pipeline import _extract_json_array
        ot = chr(60) + 'think' + chr(62)          # <think >
        ct = chr(60) + '/' + 'think' + chr(62)    # </think >
        raw = (
            ot + 'ignore this reasoning ' + ct + '\n'
            'some preamble\n'
            '{"a":1}\n'
            + '[{"word":"hello"}]' + '\n'
            '{"b":2} trailing'
        )
        out = _extract_json_array(raw)
        assert out == [{"word": "hello"}]

    def test_strips_markdown_fence(self):
        from pipeline import _extract_json_array
        raw = '```json\n[{"word":"hi"}]\n```'
        out = _extract_json_array(raw)
        assert out == [{"word": "hi"}]

    def test_strips_thinking_and_fence(self):
        from pipeline import _extract_json_array
        raw = (
            'thinking... ignore this\n'
            '```json\n'
            '[{"word":"x"}]\n'
            '```\n'
            'done thinking'
        )
        out = _extract_json_array(raw)
        assert out == [{"word": "x"}]

    def test_no_array_raises(self):
        from pipeline import _extract_json_array
        with pytest.raises(Exception):
            _extract_json_array('no array here at all')
