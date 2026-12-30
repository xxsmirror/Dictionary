# -*- coding: utf-8 -*-
"""src/pipeline.py - async batch pipeline."""
import asyncio, json, os, sqlite3, sys, time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from openai import AsyncOpenAI

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "db" / "vocab.db"
sys.path.insert(0, str(ROOT / "src"))
from prompts import (
    DictEntry, DRAFT_SYSTEM, DRAFT_USER_TEMPLATE,
    REVIEW_SYSTEM, REVIEW_USER_TEMPLATE,
    REWRITE_SYSTEM, REWRITE_USER_TEMPLATE,
    entries_from_json, entry_to_json,
)

load_dotenv(ROOT / ".env")
API_BASE_URL = os.getenv("API_BASE_URL", "")
API_KEY = os.getenv("API_KEY", "")
MODEL_NAME = os.getenv("MODEL_NAME", "gpt-4o")
BATCH_SIZE = 5
MAX_CONCURRENCY = 10
REQUEST_TIMEOUT = 120
MAX_RETRIES = 3

# 熔断机制配置
CIRCUIT_BREAKER_THRESHOLD = 5
CIRCUIT_BREAKER_COOLDOWN = 60

CANARY_WORDS = [
    "pitch", "subtle", "leverage", "address", "patronizing",
    "naive", "cynical", "mundane", "trivial", "arbitrary",
    "pull off", "play down", "call out", "pan out", "give up",
    "look up to", "run into", "come up with", "put up with", "break down",
]

REVIEW_BATCH_SIZE = 10


class SlidingWindowRateLimiter:
    """Async sliding-window rate limiter: strictly enforces requests-per-minute."""
    def __init__(self, rpm: int, window: float = 60.0):
        self.max_requests = rpm
        self.window = window
        self._timestamps: deque = deque()
        self._lock = asyncio.Lock()

    async def acquire(self):
        """Block until a request slot is available within the current window."""
        async with self._lock:
            now = time.monotonic()
            # Evict timestamps that have aged out of the window
            while self._timestamps and self._timestamps[0] <= now - self.window:
                self._timestamps.popleft()
            if len(self._timestamps) >= self.max_requests:
                # Wait until the oldest request falls out of the window
                wait = self._timestamps[0] + self.window - now
                if wait > 0:
                    await asyncio.sleep(wait)
                now = time.monotonic()
                while self._timestamps and self._timestamps[0] <= now - self.window:
                    self._timestamps.popleft()
            self._timestamps.append(time.monotonic())

def _now():
    return datetime.now(timezone.utc).isoformat()

def _get_conn():
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def _fetch_batch(conn, words):
    if not words: return []
    ph = ",".join("?" * len(words))
    return conn.execute(f"SELECT word, raw_anchor FROM tasks WHERE word IN ({ph})", words).fetchall()

def _save_batch(conn, entries, status="drafted"):
    now = _now()
    for e in entries:
        row = conn.execute("SELECT entry_type, level FROM tasks WHERE word=?", (e.word,)).fetchone()
        entry_type, level = (row[0], row[1]) if row else ('word', 'L2')
        conn.execute(
            "INSERT INTO tasks (word,entry_type,frq,collins,level,raw_anchor,status,draft_json,updated_at) "
            "VALUES (?, ?, 0, 0, ?, ?, ?, ?, ?) "
            "ON CONFLICT(word) DO UPDATE SET status=excluded.status, "
            "draft_json=CASE WHEN tasks.status IN ('pending','error') THEN excluded.draft_json ELSE tasks.draft_json END, "
            "updated_at=excluded.updated_at",
            (e.word, entry_type, level, "", status, entry_to_json(e), now))
    conn.commit()

def _save_review(conn, word, verdict, reason):
    conn.execute("UPDATE tasks SET status=?, review_note=?, updated_at=? WHERE word=?",
        (verdict, reason, _now(), word)); conn.commit()

def _save_final(conn, entry):
    conn.execute("UPDATE tasks SET status='final', final_json=?, draft_json=?, updated_at=? WHERE word=?",
        (entry_to_json(entry), entry_to_json(entry), _now(), entry.word)); conn.commit()

def _mark_error(conn, word, msg):
    conn.execute("UPDATE tasks SET status='error', review_note=?, updated_at=? WHERE word=?",
        (msg[:500], _now(), word)); conn.commit()

def _extract_json_array(raw):
    import re
    from json_repair import repair_json
    c = raw.strip()
    # strip reasoning/thinking blocks emitted by thinking models
    c = re.sub(r"<think>.*?</think>", "", c, flags=re.DOTALL)
    c = re.sub(r"^```(?:\w+)?\s*", "", c).strip()
    c = re.sub(r"\s*```$", "", c).strip()
    # take outermost [ ... ]
    m = re.search(r"\[.*\]", c, re.DOTALL)
    if not m:
        print(f"  [debug] raw response (first 200 chars):\n{raw[:200]}")
        raise ValueError("no JSON array in response")
    candidate = m.group(0)
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        # json-repair 兜底：修复常见语法错误（尾逗号、缺失引号等）
        try:
            repaired = repair_json(candidate)
            return json.loads(repaired)
        except Exception as exc:
            print(f"  [debug] JSON parse failed even after repair ({exc}), raw (first 200 chars):\n{raw[:200]}")
            raise


class NetworkError(Exception):
    pass

class ParseError(Exception):
    pass

async def _call_llm(client, system, user, rate_limiter=None):
    import urllib.request
    if rate_limiter:
        await rate_limiter.acquire()
    last_exc = None
    last_empty_meta = None
    for attempt in range(MAX_RETRIES):
        try:
            body = json.dumps({
                "model": MODEL_NAME,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.3,
                # rewrite 阶段思考链易撑爆输出，调大到 16384 给足余量
                "max_tokens": 16384,
            }).encode()
            req = urllib.request.Request(
                f"{API_BASE_URL}/chat/completions", data=body,
                headers={
                    "Authorization": f"Bearer {API_KEY}",
                    "Content-Type": "application/json",
                })
            data = await asyncio.to_thread(_sync_urlopen, req, REQUEST_TIMEOUT)
            content = data["choices"][0]["message"]["content"]
            # 空 content 视为可重试的临时异常（思考链过长被截断为空等）
            if not content or not content.strip():
                last_empty_meta = {
                    "finish_reason": data["choices"][0].get("finish_reason"),
                    "usage": data.get("usage"),
                }
                raise NetworkError("empty content in response")
            return content.strip()
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or exc.code >= 500:
                last_exc = NetworkError(f"HTTP {exc.code}")
            else:
                raise ParseError(f"HTTP {exc.code}") from exc
        except NetworkError as exc:
            last_exc = exc
        except (urllib.error.URLError, asyncio.TimeoutError, ConnectionError) as exc:
            last_exc = NetworkError(str(exc))
        except ParseError:
            raise
        except Exception as exc:
            raise ParseError(str(exc)) from exc

        if attempt < MAX_RETRIES - 1:
            wait = min(2 ** attempt * 2, 30)
            print(f"    retry {attempt+1}/{MAX_RETRIES} after {wait}s: {last_exc}")
            await asyncio.sleep(wait)

    if last_empty_meta:
        print(f"    [空返回重试耗尽] finish_reason={last_empty_meta['finish_reason']} "
              f"usage={last_empty_meta['usage']}")
    raise last_exc if last_exc else NetworkError("Unknown network error")


def _sync_urlopen(req, timeout):
    import urllib.request
    resp = urllib.request.urlopen(req, timeout=timeout)
    return json.loads(resp.read())

async def stage_draft(client, sem, words, conn, circuit_breaker=None, batch_size=5, db_lock=None, rate_limiter=None):
    results = []
    batches = [words[i:i+batch_size] for i in range(0, len(words), batch_size)]
    success_count = network_fail_count = parse_fail_count = 0

    async def _one(bw):
        nonlocal success_count, network_fail_count, parse_fail_count
        async with sem:
            async with db_lock:
                rows = _fetch_batch(conn, bw)
            if not rows: return
            anchors = "\n\n".join(f"[{w}]\n{a}" for w, a in rows)
            try:
                raw = await _call_llm(client, DRAFT_SYSTEM, DRAFT_USER_TEMPLATE.format(n=len(rows), anchors=anchors), rate_limiter=rate_limiter)
                data = _extract_json_array(raw)
                expected = {w for w, _ in rows}
                got_words = set()
                batch_words = []
                async with db_lock:
                    for item in data:
                        word = (item.get("word") or "").strip() if isinstance(item, dict) else ""
                        try:
                            entry = DictEntry(**item)
                        except Exception as exc:
                            if word and word in expected:
                                _mark_error(conn, word, str(exc)); parse_fail_count += 1
                            continue
                        if word not in expected:
                            if word:
                                _mark_error(conn, word, f"word mismatch: {word}"); parse_fail_count += 1
                            continue
                        _save_batch(conn, [entry], "drafted")
                        results.append(entry); success_count += 1
                        got_words.add(word)
                        batch_words.append(word)
                    for w, _ in rows:
                        if w not in got_words:
                            _mark_error(conn, w, "missing from response"); parse_fail_count += 1
                if batch_words:
                    print(f"  ✓ draft {len(batch_words)} words: {', '.join(batch_words)}")
                if circuit_breaker: circuit_breaker['network_failures'] = 0
            except NetworkError as exc:
                network_fail_count += len(rows)
                print(f"  ✗ draft network failed ({len(rows)} words): {exc}")
                if circuit_breaker:
                    circuit_breaker['network_failures'] = circuit_breaker.get('network_failures', 0) + 1
                    if circuit_breaker['network_failures'] >= CIRCUIT_BREAKER_THRESHOLD:
                        print(f"\n  ⚠ 熔断触发！冷却 {CIRCUIT_BREAKER_COOLDOWN}s...")
                        await asyncio.sleep(CIRCUIT_BREAKER_COOLDOWN)
                        circuit_breaker['network_failures'] = 0
                        print(f"  ✓ 熔断恢复\n")
            except ParseError as exc:
                parse_fail_count += len(rows)
                print(f"  ✗ draft parse failed ({len(rows)} words): {exc}")
                async with db_lock:
                    for w, _ in rows: _mark_error(conn, w, str(exc))
            except Exception as exc:
                parse_fail_count += len(rows)
                print(f"  ✗ draft failed ({len(rows)} words): {exc}")
                async with db_lock:
                    for w, _ in rows: _mark_error(conn, w, str(exc))

    await asyncio.gather(*[_one(b) for b in batches])
    print(f"\n  [draft] 完成: {success_count} 成功, {network_fail_count} 网络失败, {parse_fail_count} 解析失败")
    return results


async def stage_review(client, sem, conn, circuit_breaker=None, batch_size=10, db_lock=None, rate_limiter=None):
    async with db_lock:
        rows = conn.execute("SELECT word, draft_json FROM tasks WHERE status='drafted'").fetchall()
    if not rows: print("  no drafted"); return []
    results = []
    batches = [rows[i:i+batch_size] for i in range(0, len(rows), batch_size)]
    success_count = network_fail_count = parse_fail_count = 0

    async def _one(br):
        nonlocal success_count, network_fail_count, parse_fail_count
        async with sem:
            block = "\n\n".join(f"[{r[0]}]\n{r[1]}" for r in br)
            try:
                raw = await _call_llm(client, REVIEW_SYSTEM, REVIEW_USER_TEMPLATE.format(draft_json=block), rate_limiter=rate_limiter)
                async with db_lock:
                    for v in _extract_json_array(raw):
                        _save_review(conn, v["word"], v["verdict"], v.get("reason", ""))
                        results.append(v)
                success_count += len(br)
                print(f"  ✓ review {len(br)} words")
                if circuit_breaker: circuit_breaker['network_failures'] = 0
            except NetworkError as exc:
                network_fail_count += len(br)
                print(f"  ✗ review network failed ({len(br)} words): {exc}")
                if circuit_breaker:
                    circuit_breaker['network_failures'] = circuit_breaker.get('network_failures', 0) + 1
                    if circuit_breaker['network_failures'] >= CIRCUIT_BREAKER_THRESHOLD:
                        print(f"\n  ⚠ 熔断触发！冷却 {CIRCUIT_BREAKER_COOLDOWN}s...")
                        await asyncio.sleep(CIRCUIT_BREAKER_COOLDOWN)
                        circuit_breaker['network_failures'] = 0
                        print(f"  ✓ 熔断恢复\n")
            except ParseError as exc:
                parse_fail_count += len(br)
                print(f"  ✗ review parse failed ({len(br)} words): {exc}")
                async with db_lock:
                    for r in br: _save_review(conn, r[0], "error", str(exc))
            except Exception as exc:
                parse_fail_count += len(br)
                print(f"  ✗ review failed ({len(br)} words): {exc}")
                async with db_lock:
                    for r in br: _save_review(conn, r[0], "error", str(exc))

    await asyncio.gather(*[_one(b) for b in batches])
    print(f"\n  [review] 完成: {success_count} 成功, {network_fail_count} 网络失败, {parse_fail_count} 解析失败")
    return results

async def stage_rewrite(client, sem, conn, circuit_breaker=None, batch_size=2, db_lock=None, rate_limiter=None):
    async with db_lock:
        rows = conn.execute("SELECT word, draft_json, review_note FROM tasks WHERE status='rejected'").fetchall()
    if not rows: print("  no rejected"); return []
    results = []
    batches = [rows[i:i+batch_size] for i in range(0, len(rows), batch_size)]
    success_count = network_fail_count = parse_fail_count = 0

    async def _one(br):
        nonlocal success_count, network_fail_count, parse_fail_count
        async with sem:
            block = "\n\n".join(f"[{r[0]}]\n{r[1]}\nreview: {r[2]}" for r in br)
            notes = "\n".join(f"{r[0]}: {r[2]}" for r in br)
            try:
                raw = await _call_llm(client, REWRITE_SYSTEM, REWRITE_USER_TEMPLATE.format(draft_json=block, review_notes=notes), rate_limiter=rate_limiter)
            except NetworkError as exc:
                network_fail_count += len(br)
                print(f"  ✗ rewrite network failed ({len(br)} words): {exc}")
                if circuit_breaker:
                    circuit_breaker['network_failures'] = circuit_breaker.get('network_failures', 0) + 1
                    if circuit_breaker['network_failures'] >= CIRCUIT_BREAKER_THRESHOLD:
                        print(f"\n  ⚠ 熔断触发！冷却 {CIRCUIT_BREAKER_COOLDOWN}s...")
                        await asyncio.sleep(CIRCUIT_BREAKER_COOLDOWN)
                        circuit_breaker['network_failures'] = 0
                        print(f"  ✓ 熔断恢复\n")
                async with db_lock:
                    for r in br: _mark_error(conn, r[0], str(exc))
                return
            except ParseError as exc:
                parse_fail_count += len(br)
                print(f"  ✗ rewrite failed ({len(br)} words): {exc}")
                async with db_lock:
                    for r in br: _mark_error(conn, r[0], str(exc))
                return
            # 解析出 JSON 数组后逐条校验入库：合格词单独入库为 final，
            # 只有校验失败的那单个词标为 error，不再连累同批其他合格词条。
            try:
                data = _extract_json_array(raw)
            except Exception as exc:
                parse_fail_count += len(br)
                print(f"  ✗ rewrite parse failed ({len(br)} words): {exc}")
                async with db_lock:
                    for r in br: _mark_error(conn, r[0], str(exc))
                return
            async with db_lock:
                batch_ok = 0
                for item in data:
                    word = (item.get("word") or "").strip() if isinstance(item, dict) else ""
                    try:
                        entry = DictEntry(**item)
                    except Exception as exc:
                        if word:
                            _mark_error(conn, word, str(exc)); parse_fail_count += 1
                        continue
                    _save_batch(conn, [entry], "final")
                    results.append(entry); success_count += 1; batch_ok += 1
            if batch_ok:
                print(f"  ✓ rewrite {batch_ok} -> final")
                if circuit_breaker: circuit_breaker['network_failures'] = 0

    await asyncio.gather(*[_one(b) for b in batches])
    print(f"\n  [rewrite] 完成: {success_count} 成功, {network_fail_count} 网络失败, {parse_fail_count} 解析失败")

def generate_preview(conn, output_path):
    words = CANARY_WORDS
    ph = ",".join("?" * len(words))
    rows = conn.execute(
        f"SELECT word, entry_type, level, status, draft_json, final_json, review_note "
        f"FROM tasks WHERE word IN ({ph})", words).fetchall()
    lines = [
        "# Canary 20 Preview Report", "",
        f"Generated: {_now()}", "",
        "| # | word | type | level | status | short_zh | full_zh | core_image |",
        "|---|------|------|-------|--------|----------|---------|------------|",
    ]
    for i, row in enumerate(rows, 1):
        word, etype, level, status, dj, fj, rn = row
        data = None
        for j in (fj, dj):
            if j:
                try: data = json.loads(j); break
                except: pass
        if data:
            short = data.get("short_zh", "?")
            full = data.get("full_zh", "?")
            core = data.get("note", {}).get("core_image", "?")
            core_s = core[:40] + "..." if len(core) > 40 else core
        else: short = full = core_s = "-"
        icon = {"final":"✅","drafted":"📝","rejected":"❌","passed":"✔","error":"⚠️"}.get(status,"❓")
        lines.append(f"| {i} | **{word}** | {etype} | {level} | {icon} {status} | {short} | {full} | {core_s} |")
    lines += ["", "---", "", "## Detail", ""]
    for row in rows:
        word, etype, level, status, dj, fj, rn = row
        data = None
        for j in (fj, dj):
            if j:
                try: data = json.loads(j); break
                except: pass
        lines += [f"### {word}", ""]
        if data:
            note = data.get("note", {})
            lines += [f"- short_zh: {data.get('short_zh','')}",
                      f"- full_zh: {data.get('full_zh','')}",
                      f"- core_image: {note.get('core_image','')}",
                      f"- register_tone: {note.get('register_tone','')}",
                      f"- nuances: {note.get('nuances','')}", "", "Examples:"]
            for ex in note.get("examples", []):
                lines += [f"  - {ex['en']}", f"    -> {ex['zh']}", ""]
        else:
            lines += [f"- status: {status}", f"- note: {rn or '-'}", ""]
        lines += ["---", ""]
    output_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"  preview: {output_path}")

async def run_pipeline(canary=False, stage="all", limit=0, retry_errors=False, concurrency=50, rpm=85):
    client = AsyncOpenAI(base_url=API_BASE_URL, api_key=API_KEY)
    sem = asyncio.Semaphore(concurrency)
    rate_limiter = SlidingWindowRateLimiter(rpm)
    db_lock = asyncio.Lock()
    conn = _get_conn()
    circuit_breaker = {'network_failures': 0}

    try:
        if retry_errors:
            async with db_lock:
                result = conn.execute("UPDATE tasks SET status='pending' WHERE status='error'")
                conn.commit()
            if result.rowcount > 0:
                print(f"✓ 已重置 {result.rowcount} 个 error 状态词条为 pending")

        if canary:
            async with db_lock:
                for w in CANARY_WORDS:
                    if not conn.execute("SELECT 1 FROM tasks WHERE word=?", (w,)).fetchone():
                        conn.execute(
                            "INSERT OR IGNORE INTO tasks (word,entry_type,frq,collins,level,raw_anchor) "
                            "VALUES (?, 'word', 0, 0, 'L2', ?)", (w, f"[{w}]\ncanary placeholder"))
                conn.commit()
            words = CANARY_WORDS
            print(f"Canary: {len(words)} words")
        else:
            where = "status='pending'"; params = ()
            if limit > 0: where += " LIMIT ?"; params = (limit,)
            async with db_lock:
                words = [r[0] for r in conn.execute(f"SELECT word FROM tasks WHERE {where}", params).fetchall()]
            print(f"pending: {len(words)} words")

        if not words:
            print("nothing to process")
            if canary: generate_preview(conn, ROOT / "preview_20.md")
            return

        async with db_lock:
            total = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        print(f"\n总词条: {total}, 待处理: {len(words)}")

        stages = ["draft","review","rewrite"] if stage == "all" else [stage]
        for st in stages:
            print(f"\n{'='*60}")
            print(f"  阶段: {st}")
            print(f"{'='*60}")

            if st == "draft":
                await stage_draft(client, sem, words, conn, circuit_breaker, batch_size=5, db_lock=db_lock, rate_limiter=rate_limiter)
            elif st == "review":
                await stage_review(client, sem, conn, circuit_breaker, batch_size=10, db_lock=db_lock, rate_limiter=rate_limiter)
            elif st == "rewrite":
                await stage_rewrite(client, sem, conn, circuit_breaker, batch_size=2, db_lock=db_lock, rate_limiter=rate_limiter)

            print(f"\n  [进度]")
            async with db_lock:
                for s in ("pending","drafted","passed","rejected","final","error"):
                    cnt = conn.execute("SELECT COUNT(*) FROM tasks WHERE status=?", (s,)).fetchone()[0]
                    if cnt: print(f"    {s}: {cnt}")

        if canary: generate_preview(conn, ROOT / "preview_20.md")

        print(f"\n{'='*60}")
        print("  处理完成")
        print(f"{'='*60}")
    finally: conn.close()

def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--canary", action="store_true")
    p.add_argument("--stage", default="all", choices=["draft","review","rewrite","all"])
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--retry-errors", action="store_true")
    p.add_argument("--concurrency", type=int, default=50, help="Max concurrent API requests (default: 50)")
    p.add_argument("--rpm", type=int, default=85, help="Max requests per minute (default: 85)")
    args = p.parse_args()
    asyncio.run(run_pipeline(canary=args.canary, stage=args.stage, limit=args.limit,
                             retry_errors=args.retry_errors, concurrency=args.concurrency, rpm=args.rpm))

if __name__ == "__main__": main()

