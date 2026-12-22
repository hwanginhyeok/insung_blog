"""Queue and bot CLI tests. No network and no Playwright."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from insung import InsungError
from insung.bot import ops
from insung.bot.ops import collect_items, decide_items, list_items, post_items, status_counts
from insung.bot.queue import resolve_state, source_key
from insung.cli import main
from insung.persona import SAMPLE, atomic_write_text, dumps

T0 = datetime(2026, 6, 1, 15, 0, tzinfo=timezone.utc)
FIELDS = {
    "id",
    "kind",
    "source_key",
    "target_url",
    "target_title",
    "target_text",
    "draft",
    "persona",
    "status",
    "dry_run",
    "created_at",
    "decided_at",
    "posted_at",
    "result",
}
LIMIT_LINE = "한도에 걸려 남은 승인 건은 보류했습니다 (시간당 %d / 하루 %d)."


@contextmanager
def env(**values):
    old = {}
    for key, value in values.items():
        old[key] = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


def workdir():
    return Path(tempfile.mkdtemp(prefix="insung-test-", dir=str(ROOT)))


class Poster:
    def __init__(self, fail_first=False):
        self.calls = []
        self.fail_first = fail_first

    def post_comment(self, url, text):
        self.calls.append((url, text))
        if self.fail_first and len(self.calls) == 1:
            raise InsungError("댓글 입력창을 찾지 못했습니다.")
        return True


class BotTests(unittest.TestCase):
    def setUp(self):
        self.directory = workdir()
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.state = self.directory / "state"
        self.persona = self.directory / "persona.json"
        atomic_write_text(self.persona, dumps(SAMPLE))
        self.posts = self._posts(
            [
                {"url": "https://example.com/a", "title": "창가", "body": "차를 마셨습니다."},
                {"url": "https://example.com/b", "title": "서점", "body": "시집을 펼쳤습니다."},
            ]
        )
        self.comments = self._posts(
            [
                {"url": "https://example.com/a", "comment": "창가 풍경이 따뜻해요.", "author": "방문객"},
                {"comment": "서점 이야기가 좋았습니다.", "author": "독자"},
            ],
            "comments.json",
        )

    def _posts(self, rows, name="posts.json"):
        path = self.directory / name
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return path

    def _many(self, count, name="many.json"):
        rows = [
            {
                "url": "https://example.com/%d" % index,
                "title": "글 %d" % index,
                "body": "본문 %d 입니다." % index,
            }
            for index in range(count)
        ]
        return self._posts(rows, name)

    def _collect(self, kind="comment", posts=None, state=None):
        return collect_items(
            self.persona,
            posts or (self.comments if kind == "reply" else self.posts),
            kind=kind,
            dry_run=True,
            state=state or self.state,
        )

    def _approve(self, ids, now=None, state=None):
        return decide_items(state or self.state, ids, "approved", now=now)

    def test_missing_read_creates_nothing(self):
        missing = self.directory / "absent"
        self.assertEqual(list_items(missing, "open"), [])
        self.assertEqual(status_counts(missing)["queued"], 0)
        self.assertEqual(post_items(missing, "mock")["posted"], 0)
        code, out, err = run(["bot", "list", "--state", str(missing)])
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        code, out, err = run(["bot", "status", "--state", str(missing), "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["queued"], 0)
        self.assertFalse(missing.exists())
        with self.assertRaises(InsungError):
            decide_items(missing, [1], "approved")
        self.assertFalse(missing.exists())

    def test_collect_dry_run_dedupe_and_shapes(self):
        old = urllib.request.urlopen

        def blocked(*args, **kwargs):
            raise AssertionError("network")

        urllib.request.urlopen = blocked
        try:
            with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE="http://127.0.0.1:9"):
                code, out, err = run(
                    [
                        "bot",
                        "collect",
                        "--persona",
                        str(self.persona),
                        "--posts",
                        str(ROOT / "examples" / "sample-posts.json"),
                        "--dry-run",
                        "--state",
                        str(self.state),
                    ]
                )
        finally:
            urllib.request.urlopen = old
        self.assertEqual(code, 0, err)
        self.assertIn("새 초안 2건 저장 · 중복 0건 건너뜀 · %s" % self.state, out)
        self.assertIn("dry-run", err)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        db = self.state / "queue.sqlite3"
        self.assertEqual(db.stat().st_mode & 0o777, 0o600)

        wrapped = self._posts(
            {"posts": [{"url": "https://example.com/a", "body": "같은  본문입니다."}, {"url": "https://example.com/a", "title": "다른 제목", "body": "같은 본문입니다."}]},
            "dupes.json",
        )
        fresh = self.directory / "dupes"
        result = self._collect(posts=wrapped, state=fresh)
        self.assertEqual(result["total"], 2)
        self.assertEqual(len(result["created"]), 1)
        self.assertEqual(result["duplicates"], 1)
        self.assertEqual(set(result["created"][0]), {"id", "target_title", "draft"})
        self.assertIn("잘 읽었습니다", result["created"][0]["draft"])
        again = self._collect(posts=wrapped, state=fresh)
        self.assertEqual(again["created"], [])
        self.assertEqual(again["duplicates"], 2)
        self.assertEqual(len(list_items(fresh, "all")), 1)
        row = list_items(fresh, "all")[0]
        self.assertEqual(set(row), FIELDS)
        self.assertEqual(row["dry_run"], 1)
        self.assertTrue(row["source_key"].startswith("comment:"))
        self.assertEqual(len(row["source_key"]), len("comment:") + 16)
        self.assertEqual(
            source_key("comment", " https://example.com/a ", "같은  본문입니다."),
            row["source_key"],
        )

        replies = self._collect(kind="reply", state=self.directory / "replies")
        self.assertEqual(replies["kind"], "reply")
        self.assertEqual(len(replies["created"]), 2)
        self.assertIn("창가 풍경이 따뜻해요.", replies["created"][0]["draft"])
        self.assertEqual(replies["created"][0]["target_title"], "방문객")

    def test_collect_refusals_write_nothing(self):
        cases = [
            (self._many(51), "comment", "50건"),
            (self._posts([{"url": "https://example.com/a", "body": "있습니다."}, {"url": "https://example.com/b", "body": "  "}], "empty.json"), "comment", "비어"),
            (self._posts({"nope": True}, "dict.json"), "comment", "배열"),
            (self.posts, "note", "알 수 없는 종류"),
            (self._posts([], "blank.json"), "reply", None),
        ]
        # The last case is an empty list and must succeed without a database.
        blank = cases.pop()
        for path, kind, needle in cases:
            fresh = self.directory / path.name
            with self.subTest(needle=needle):
                code, out, err = run(
                    [
                        "bot",
                        "collect",
                        "--persona",
                        str(self.persona),
                        "--posts",
                        str(path),
                        "--kind",
                        kind,
                        "--dry-run",
                        "--state",
                        str(fresh),
                    ]
                )
                self.assertEqual(code, 2)
                self.assertIn(needle, err)
                self.assertNotIn("Traceback", err)
                self.assertFalse((fresh / "queue.sqlite3").exists())
        bad = self.directory / "bad.json"
        bad.write_text("{", encoding="utf-8")
        fresh = self.directory / "bad-state"
        code, _, err = run(
            [
                "bot",
                "collect",
                "--persona",
                str(self.persona),
                "--posts",
                str(bad),
                "--dry-run",
                "--state",
                str(fresh),
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("JSON", err)
        self.assertFalse(fresh.exists())
        code, out, err = run(
            [
                "bot",
                "collect",
                "--persona",
                str(self.persona),
                "--posts",
                str(blank[0]),
                "--kind",
                "reply",
                "--dry-run",
                "--state",
                str(fresh),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("새 초안 0건", out)
        self.assertFalse(fresh.exists())
        allowed = self._many(50, "fifty.json")
        full = self.directory / "fifty"
        result = self._collect(posts=allowed, state=full)
        self.assertEqual(result["total"], 50)
        self.assertEqual(len(result["created"]), 50)

    def test_list_open_all_and_status(self):
        self._collect()
        self._collect(kind="reply")
        code, out, err = run(["bot", "reject", "1", "--state", str(self.state)])
        self.assertEqual(code, 0, err)
        self.assertIn("거절 1건 · 건너뜀 0건", out)
        code, out, err = run(["bot", "list", "--state", str(self.state)])
        self.assertEqual(code, 0, err)
        self.assertNotIn("#1 ", out)
        self.assertIn("#2 [proposed] comment · 서점 · ", out)
        self.assertIn("[proposed] reply · 방문객 · ", out)
        code, out, err = run(["bot", "list", "--status", "all", "--state", str(self.state), "--json"])
        rows = json.loads(out)
        self.assertEqual([row["id"] for row in rows], [1, 2, 3, 4])
        self.assertEqual(rows[0]["status"], "rejected")
        code, out, err = run(["bot", "status", "--state", str(self.state), "--json"])
        payload = json.loads(out)
        self.assertEqual(
            set(payload),
            {"proposed", "approved", "rejected", "posted", "failed", "skipped", "queued"},
        )
        self.assertEqual(payload["rejected"], 1)
        self.assertEqual(payload["queued"], 3)
        code, _, err = run(["bot", "list", "--status", "nope", "--state", str(self.state)])
        self.assertEqual(code, 2)
        self.assertIn("알 수 없는 상태", err)

    def test_approve_reject_rules_are_atomic(self):
        self._collect()
        code, out, err = run(["bot", "approve", "1", "99", "--state", str(self.state)])
        self.assertEqual(code, 2, out)
        self.assertIn("없는 항목입니다: 99", err)
        self.assertNotIn("Traceback", err)
        self.assertTrue(all(row["status"] == "proposed" for row in list_items(self.state, "all")))

        code, out, err = run(["bot", "reject", "2", "--state", str(self.state)])
        self.assertEqual(code, 0, err)
        code, _, err = run(["bot", "approve", "1", "2", "--state", str(self.state)])
        self.assertEqual(code, 2)
        self.assertIn("바꿀 수 없는", err)
        self.assertEqual(list_items(self.state, "all")[0]["status"], "proposed")

        decided = self._approve([1, 1], now=T0)
        self.assertEqual(decided["updated"], [1])
        self.assertEqual(list_items(self.state, "all")[0]["decided_at"], "2026-06-01T15:00:00Z")
        code, out, err = run(["bot", "approve", "1", "--state", str(self.state)])
        self.assertEqual(code, 0, err)
        self.assertIn("#1 이미 승인되어 건너뜁니다.", out)
        self.assertIn("승인 0건 · 건너뜀 1건", out)
        with self.assertRaises(InsungError) as caught:
            decide_items(self.state, [1], "rejected")
        self.assertIn("approved", str(caught.exception))
        self.assertEqual(list_items(self.state, "all")[0]["status"], "approved")
        extra = self._posts(
            [{"url": "https://example.com/c", "title": "시장", "body": "과일을 봤습니다."}],
            "extra.json",
        )
        self._collect(posts=extra)
        code, out, err = run(["bot", "approve", "1", "3", "--state", str(self.state)])
        self.assertEqual(code, 0, err)
        self.assertIn("#1 이미 승인되어 건너뜁니다.", out)
        self.assertIn("승인 1건 · 건너뜀 1건", out)
        statuses = {row["id"]: row["status"] for row in list_items(self.state, "all")}
        self.assertEqual(statuses[1], "approved")
        self.assertEqual(statuses[2], "rejected")
        self.assertEqual(statuses[3], "approved")

    def test_mock_post_ledger_order_and_cli_json(self):
        self._collect()
        self._approve([2], now=T0)
        self._approve([1], now=T0 + timedelta(minutes=5))
        result = post_items(self.state, "mock", limit=1, now=T0 + timedelta(hours=1))
        self.assertEqual(result["items"], [{"id": 2, "status": "posted", "result": "mock:posted"}])
        self.assertEqual(list_items(self.state, "approved")[0]["id"], 1)
        result = post_items(self.state, "mock", now=T0 + timedelta(hours=1))
        self.assertEqual(result["posted"], 1)
        lines = (self.state / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual(set(first), {"at", "id", "kind", "target_url", "draft", "adapter"})
        self.assertEqual(first["adapter"], "mock")
        self.assertEqual(first["id"], 2)
        self.assertEqual((self.state / "ledger.jsonl").stat().st_mode & 0o777, 0o600)
        posted = [row for row in list_items(self.state, "all") if row["id"] == 2][0]
        self.assertEqual(posted["result"], "mock:posted")
        self.assertEqual(posted["posted_at"], "2026-06-01T16:00:00Z")

        code, _, err = run(["bot", "reject", "2", "--state", str(self.state)])
        self.assertEqual(code, 2)
        self.assertIn("posted", err)
        self.assertEqual(
            [row for row in list_items(self.state, "all") if row["id"] == 2][0]["status"],
            "posted",
        )

    def test_rate_limits_skip_adapter_and_count_only_posted(self):
        path = self._many(4, "four.json")
        self._collect(posts=path)
        self._approve([1, 2, 3, 4], now=T0)
        limited = post_items(self.state, "mock", per_hour=1, per_day=10, now=T0)
        self.assertEqual(limited["posted"], 1)
        self.assertEqual(limited["skipped_limit"], 3)
        self.assertEqual(limited["limit_message"], LIMIT_LINE % (1, 10))
        poster = Poster()
        blocked = post_items(self.state, "browser", per_hour=1, per_day=10, now=T0, poster=poster)
        self.assertEqual(poster.calls, [])
        self.assertEqual(blocked["skipped_limit"], 3)
        self.assertEqual(len(list_items(self.state, "approved")), 3)
        later = post_items(
            self.state,
            "browser",
            per_hour=5,
            per_day=1,
            now=T0 + timedelta(hours=2),
            poster=poster,
        )
        self.assertEqual(poster.calls, [])
        self.assertEqual(later["posted"], 0)
        opened = post_items(
            self.state,
            "browser",
            per_hour=5,
            per_day=10,
            limit=1,
            now=T0 + timedelta(hours=25),
            poster=poster,
        )
        self.assertEqual(opened["posted"], 1)
        self.assertEqual(len(poster.calls), 1)
        self.assertEqual(poster.calls[0][0], "https://example.com/1")

        edge = self.directory / "edge"
        self._collect(posts=self.posts, state=edge)
        self._approve([1, 2], now=T0, state=edge)
        post_items(edge, "mock", limit=1, per_hour=5, now=T0 - timedelta(hours=1))
        quiet = Poster()
        held = post_items(edge, "browser", per_hour=1, per_day=10, now=T0, poster=quiet)
        self.assertEqual(quiet.calls, [])
        self.assertEqual(held["skipped_limit"], 1)

        older = self.directory / "older"
        self._collect(posts=self.posts, state=older)
        self._approve([1, 2], now=T0, state=older)
        post_items(older, "mock", limit=1, per_hour=5, now=T0 - timedelta(hours=1, seconds=1))
        allowed = Poster()
        went = post_items(older, "browser", per_hour=1, per_day=10, now=T0, poster=allowed)
        self.assertEqual(len(allowed.calls), 1)
        self.assertEqual(went["posted"], 1)

        flaky = self.directory / "flaky"
        self._collect(posts=self.posts, state=flaky)
        self._approve([1, 2], now=T0, state=flaky)
        failing = Poster(fail_first=True)
        mixed = post_items(flaky, "browser", per_hour=1, per_day=10, now=T0, poster=failing)
        self.assertEqual(len(failing.calls), 2)
        self.assertEqual(mixed["failed"], 1)
        self.assertEqual(mixed["posted"], 1)
        self.assertEqual(mixed["skipped_limit"], 0)

    def test_dry_run_post_changes_nothing(self):
        self._collect()
        self._approve([1, 2], now=T0)
        db = self.state / "queue.sqlite3"
        before = db.read_bytes()
        poster = Poster()

        def boom(url):
            raise AssertionError("opened")

        old = ops.open_browser
        ops.open_browser = boom
        try:
            result = post_items(
                self.state,
                "browser",
                dry_run=True,
                per_hour=1,
                per_day=10,
                now=T0,
                poster=poster,
            )
        finally:
            ops.open_browser = old
        self.assertEqual(poster.calls, [])
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["posted"], 0)
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["result"], "dry-run")
        self.assertEqual(result["skipped_limit"], 1)
        self.assertEqual(db.read_bytes(), before)
        self.assertFalse((self.state / "ledger.jsonl").exists())
        self.assertEqual(len(list_items(self.state, "approved")), 2)

        code, out, err = run(
            [
                "bot",
                "post",
                "--adapter",
                "mock",
                "--dry-run",
                "--per-hour",
                "1",
                "--state",
                str(self.state),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("#1 comment → https://example.com/a", out)
        self.assertIn(LIMIT_LINE % (1, 10), out)
        self.assertIn("바꾸지 않았습니다", err)
        self.assertNotIn("게시 1건", out)
        self.assertEqual(db.read_bytes(), before)

    def test_browser_poster_paths(self):
        self._collect(kind="reply")
        self._collect()
        self._approve([1, 2, 3, 4], now=T0)
        poster = Poster()
        result = post_items(self.state, "browser", now=T0, poster=poster)
        self.assertEqual(result["failed"], 2)
        self.assertEqual(result["posted"], 2)
        self.assertIn("아직 지원하지 않아요", result["items"][0]["result"])
        self.assertEqual([call[0] for call in poster.calls], ["https://example.com/a", "https://example.com/b"])
        self.assertEqual(poster.calls[0][1], list_items(self.state, "all")[2]["draft"])
        lines = [
            json.loads(line)
            for line in (self.state / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual([line["adapter"] for line in lines], ["browser", "browser"])
        self.assertTrue(all(line["kind"] == "comment" for line in lines))
        failed = [row for row in list_items(self.state, "failed")]
        self.assertEqual(len(failed), 2)
        self.assertIn("직접 붙여넣어", failed[0]["result"])

        fresh = self.directory / "preflight"
        self._collect(state=fresh)
        self._approve([1], now=T0, state=fresh)
        before = (fresh / "queue.sqlite3").read_bytes()

        def boom(url):
            raise InsungError("크롬에 연결하지 못했습니다.")

        old = ops.open_browser
        ops.open_browser = boom
        try:
            with self.assertRaises(InsungError) as caught:
                post_items(fresh, "browser", now=T0)
            self.assertIn("크롬", str(caught.exception))
            code, _, err = run(["bot", "post", "--adapter", "browser", "--state", str(fresh)])
        finally:
            ops.open_browser = old
        self.assertEqual(code, 2)
        self.assertIn("크롬", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual((fresh / "queue.sqlite3").read_bytes(), before)
        self.assertFalse((fresh / "ledger.jsonl").exists())
        self.assertEqual(list_items(fresh, "all")[0]["status"], "approved")
        self.assertNotIn("playwright", sys.modules)

    def test_cli_exit_codes_json_and_state_env(self):
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            fresh = self.directory / "live"
            code, _, err = run(
                [
                    "bot",
                    "collect",
                    "--persona",
                    str(self.persona),
                    "--posts",
                    str(self.posts),
                    "--state",
                    str(fresh),
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("INSUNG_API_KEY", err)
        self.assertNotIn("Traceback", err)
        self.assertFalse(fresh.exists())

        code, out, err = run(["--help"])
        self.assertEqual(code, 0, err)
        self.assertIn("bot", out)
        code, out, err = run(["bot", "--help"])
        self.assertEqual(code, 0, err)
        self.assertIn("collect", out)
        self.assertIn("승인", out)
        proc = subprocess.run(
            [sys.executable, "-m", "insung", "bot", "--help"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("대기열", proc.stdout)

        with env(INSUNG_STATE_DIR=str(self.state), INSUNG_API_KEY=None, INSUNG_MODEL=None):
            code, out, err = run(
                [
                    "bot",
                    "collect",
                    "--persona",
                    str(self.persona),
                    "--posts",
                    str(self.posts),
                    "--dry-run",
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(set(payload), {"kind", "created", "duplicates", "total"})
        self.assertEqual(payload["kind"], "comment")
        self.assertEqual(payload["total"], 2)
        with env(INSUNG_STATE_DIR=str(self.state)):
            code, out, err = run(["bot", "list", "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(json.loads(out)), 2)
        with env(INSUNG_STATE_DIR=str(self.state)):
            code, _, err = run(["bot", "approve", "1", "2"])
        self.assertEqual(code, 0, err)
        with env(INSUNG_STATE_DIR=str(self.state)):
            code, out, err = run(["bot", "post", "--adapter", "mock", "--json"])
        self.assertEqual(code, 0, err)
        posted = json.loads(out)
        self.assertEqual(set(posted), {"posted", "failed", "skipped_limit", "dry_run", "items"})
        self.assertEqual(posted["posted"], 2)
        self.assertIs(posted["dry_run"], False)
        self.assertEqual(set(posted["items"][0]), {"id", "status", "result"})
        self.assertEqual(posted["items"][0]["result"], "mock:posted")
        code, _, err = run(["bot", "post", "--adapter", "nope", "--state", str(self.state)])
        self.assertEqual(code, 2)
        self.assertIn("어댑터", err)
        with env(INSUNG_STATE_DIR=None):
            self.assertEqual(resolve_state(None), Path.home() / ".insung")

    def test_missing_playwright_is_a_korean_error(self):
        from insung.bot.naver import BrowserPoster

        with self.assertRaises(InsungError) as caught:
            BrowserPoster("http://127.0.0.1:9")
        self.assertEqual(
            str(caught.exception),
            'playwright가 필요합니다: pip install playwright (또는 pip install "insung[browser]")',
        )
        self.assertNotIn("playwright", sys.modules)


if __name__ == "__main__":
    unittest.main()
