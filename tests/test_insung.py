"""Stdlib tests. No network and no API keys."""

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from insung import InsungError
from insung.cli import main
from insung.llm import chat
from insung.persona import (
    MAX_BYTES,
    SAMPLE,
    atomic_write_text,
    dumps,
    learn_persona,
    load,
    prompt_for,
    validate,
)
from insung.prompts import BANNED_PHRASES, NICK_BAN, writing_system
from insung.write_check import check_draft, extract_title, has_emoji

GOOD_DRAFT = (
    "# 비 오는 날\n\n"
    "비가 오는 날 작은 카페에 갔습니다. 창가에 앉아 밖을 바라보았습니다. "
    "길 위로 빗방울이 떨어지는 모습이 오래 눈에 남았습니다. "
    "종이컵을 두 손으로 감싸고 앉아 있으니 시간이 천천히 흘렀습니다. "
    "옆자리 사람은 책을 읽고 있었고, 안쪽에서는 잔을 닦는 소리가 들렸습니다. "
    "밖에서는 우산을 든 사람들이 천천히 지나갔습니다.\n\n"
    "한 시간쯤 지나니 빗줄기가 조금씩 가늘어졌습니다. "
    "노트를 펼쳐 그날 본 장면을 몇 줄 적었습니다. "
    "문을 열고 나오니 바깥 공기가 달랐습니다. "
    "집에 돌아오는 길에 다시 이곳에 오고 싶다는 생각이 들었습니다. "
    "다음에는 더 오래 앉아 있고 싶습니다."
)

BRIEF_DRAFT = (
    "# 작은 동네 카페\n\n"
    "비 오는 날 작은 카페에 갔습니다. 창가 자리에 앉아 밖을 바라보았습니다. "
    "길 위로 빗방울이 떨어지는 모습이 오래 눈에 남았습니다. "
    "종이컵을 두 손으로 감싸고 앉아 있으니 시간이 천천히 흘렀습니다.\n\n"
    "한 시간쯤 지나니 빗줄기가 가늘어졌습니다. 노트를 펼쳐 그날 본 장면을 적었습니다. "
    "집에 돌아오는 길에 다시 오고 싶다는 생각이 들었습니다."
)

BAD_DRAFT = (
    "# 비 오는 날\n\n"
    "입안 가득 쫄깃한 면을 먹었습니다. 별점 5점을 줍니다. (메모에 정보 없음)\n\n"
    "[사진]\n---\n- **가격**: 5,000원\n"
)


def hangul(text):
    return any("\uac00" <= char <= "\ud7a3" for char in text)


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


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b""
        self.server.last_body = raw
        self.server.last_auth = self.headers.get("Authorization")
        self.server.bodies.append(raw)
        leak = getattr(self.server, "leak", "")
        mode = self.server.mode
        status = 200
        content = None
        if self.server.sequence:
            content = self.server.sequence.pop(0)
        if content is not None:
            body = json.dumps(
                {"choices": [{"message": {"content": content}}]},
                ensure_ascii=False,
            ).encode("utf-8")
        elif mode == "ok":
            body = json.dumps(
                {"choices": [{"message": {"content": GOOD_DRAFT}}]},
                ensure_ascii=False,
            ).encode("utf-8")
        elif mode == "persona":
            persona = {
                "version": 1,
                "name": "모델",
                "language": "ko",
                "items": [{"category": "voice", "value": "짧은 해요체", "priority": 1}],
            }
            content = json.dumps(persona, ensure_ascii=False)
            body = json.dumps(
                {"choices": [{"message": {"content": content}}]},
                ensure_ascii=False,
            ).encode("utf-8")
        elif mode == "bad":
            body = ("not-json " + leak).encode("utf-8")
        elif mode == "http":
            body = ('{"error":"%s"}' % leak).encode("utf-8")
            status = 500
        else:
            body = b"{}"
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


class Stub:
    def __init__(self, mode, leak="", sequence=None):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.mode = mode
        self.server.leak = leak
        self.server.last_body = b""
        self.server.last_auth = None
        self.server.bodies = []
        self.server.sequence = list(sequence) if sequence else []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.base = "http://%s:%s/v1" % (host, port)
        deadline = os.times().elapsed + 2
        while os.times().elapsed < deadline:
            try:
                sock = socket.create_connection((host, port), 0.2)
            except OSError:
                continue
            else:
                sock.close()
                break

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class PersonaTests(unittest.TestCase):
    def setUp(self):
        self.directory = workdir()
        self.addCleanup(shutil.rmtree, self.directory, True)

    def test_validation_refusals(self):
        base = {
            "version": 1,
            "name": "이름",
            "language": "ko",
            "items": [{"category": "voice", "value": "해요체", "priority": 1}],
        }
        cases = [
            ({**base, "version": 2}, "버전은 1만 지원합니다."),
            ({**base, "version": "1"}, "버전은 1만 지원합니다."),
            ({**base, "items": [{"category": "nope", "value": "x"}]}, "알 수 없는 분류"),
            ({**base, "items": [{"category": "voice", "value": ""}]}, "비어 있습니다"),
            ({**base, "items": [{"category": "voice", "value": "  "}]}, "비어 있습니다"),
            ({**base, "items": [{"category": "voice", "value": 3}]}, "문자열이어야"),
            ({**base, "items": [{"category": "voice", "value": "가" * 501}]}, "500자"),
            (
                {
                    **base,
                    "items": [
                        {"category": "voice", "value": "항목%d" % n, "priority": 0}
                        for n in range(201)
                    ],
                },
                "200개",
            ),
        ]
        for data, needle in cases:
            with self.subTest(needle=needle):
                with self.assertRaises(InsungError) as caught:
                    validate(data)
                self.assertIn(needle, str(caught.exception))

    def test_roundtrip_and_sample(self):
        path = self.directory / "persona.json"
        atomic_write_text(path, dumps(SAMPLE))
        self.assertEqual(load(path), validate(SAMPLE))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        example = json.loads((ROOT / "examples" / "sample-persona.json").read_text(encoding="utf-8"))
        self.assertEqual(example, SAMPLE)
        code, out, err = run(["persona", "sample", "--out", str(path)])
        self.assertEqual(code, 0, err)
        self.assertEqual(load(path), validate(SAMPLE))
        code, out, err = run(["persona", "show", str(path)])
        self.assertEqual(code, 0, err)
        self.assertIn("샘플 페르소나", out)
        self.assertIn("말투", out)
        self.assertIn("친근하고 다정한 해요체", out)
        code, out, err = run(["persona", "show", str(path), "--json"])
        self.assertEqual(json.loads(out)["name"], "샘플 페르소나")

    def test_show_bad_persona_exits_2(self):
        path = self.directory / "bad.json"
        path.write_text("{", encoding="utf-8")
        before = path.read_text(encoding="utf-8")
        code, out, err = run(["persona", "show", str(path)])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertNotIn("Traceback", err)
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_prompts_by_purpose(self):
        persona = validate(
            {
                "version": 1,
                "name": "t",
                "language": "ko",
                "items": [
                    {"category": "voice", "value": "VOICE_MARKER", "priority": 0},
                    {"category": "voice", "value": "VOICE_HIGH", "priority": 5},
                    {"category": "emoji", "value": "EMOJI_MARKER", "priority": 0},
                    {"category": "structure", "value": "STRUCTURE_MARKER", "priority": 0},
                    {"category": "ending", "value": "ENDING_MARKER", "priority": 0},
                    {"category": "forbidden", "value": "FORBIDDEN_MARKER", "priority": 0},
                    {"category": "custom", "value": "CUSTOM_MARKER", "priority": 0},
                    {"category": "formatting", "value": "FORMAT_MARKER", "priority": 0},
                ],
            }
        )
        writing = prompt_for(persona, "write")
        comment = prompt_for(persona, "comment")
        reply = prompt_for(persona, "reply")
        self.assertLess(writing.index("VOICE_HIGH"), writing.index("VOICE_MARKER"))
        for marker in (
            "VOICE_MARKER",
            "EMOJI_MARKER",
            "STRUCTURE_MARKER",
            "ENDING_MARKER",
            "FORBIDDEN_MARKER",
            "CUSTOM_MARKER",
        ):
            self.assertIn(marker, writing)
        self.assertNotIn("FORMAT_MARKER", writing)
        for marker in ("STRUCTURE_MARKER", "FORMAT_MARKER"):
            self.assertNotIn(marker, comment)
            self.assertNotIn(marker, reply)
        for marker in ("VOICE_MARKER", "EMOJI_MARKER", "ENDING_MARKER", "FORBIDDEN_MARKER", "CUSTOM_MARKER"):
            self.assertIn(marker, comment)
            self.assertIn(marker, reply)
        self.assertIn(NICK_BAN, comment)
        self.assertIn(NICK_BAN, reply)
        self.assertIn("닉네임", comment)
        self.assertIn("자기소개", comment)

    def test_write_prompt_sanitizes_structure(self):
        persona = validate(
            {
                "version": 1,
                "name": "t",
                "language": "ko",
                "items": [
                    {"category": "voice", "value": "VOICE_KEEP", "priority": 1},
                    {"category": "emoji", "value": "EMOJI_KEEP", "priority": 0},
                    {"category": "ending", "value": "ENDING_KEEP ~요", "priority": 1},
                    {"category": "forbidden", "value": "FORBIDDEN_KEEP", "priority": 0},
                    {"category": "custom", "value": "CUSTOM_KEEP", "priority": 0},
                    {"category": "structure", "value": "DROP_TAG_MARKER [사진] 넣기", "priority": 0},
                    {"category": "structure", "value": "DROP_RATING_MARKER 별점 템플릿", "priority": 0},
                    {"category": "structure", "value": "DROP_SUBHEAD_MARKER 소제목 사용", "priority": 0},
                    {"category": "structure", "value": "DROP_HTML_MARKER <b>제목</b>", "priority": 0},
                    {"category": "structure", "value": "DROP_QUOTE_MARKER 인용구 넣기", "priority": 0},
                    {"category": "structure", "value": "STRUCTURE_KEEP 짧은 도입", "priority": 0},
                ],
            }
        )
        writing = prompt_for(persona, "write")
        for marker in (
            "DROP_TAG_MARKER",
            "DROP_RATING_MARKER",
            "DROP_SUBHEAD_MARKER",
            "DROP_HTML_MARKER",
            "DROP_QUOTE_MARKER",
        ):
            self.assertNotIn(marker, writing)
        for marker in (
            "STRUCTURE_KEEP",
            "VOICE_KEEP",
            "EMOJI_KEEP",
            "ENDING_KEEP",
            "FORBIDDEN_KEEP",
            "CUSTOM_KEEP",
        ):
            self.assertIn(marker, writing)
        comment = prompt_for(persona, "comment")
        for marker in ("STRUCTURE_KEEP", "DROP_TAG_MARKER", "DROP_RATING_MARKER"):
            self.assertNotIn(marker, comment)
        self.assertIn("VOICE_KEEP", comment)
        from insung.prompts import learn_system

        learned = learn_system()
        self.assertIn("사진", learned)
        self.assertIn("별점", learned)

    def test_write_prompt_has_hashtag_rule(self):
        writing = prompt_for(SAMPLE, "write")
        self.assertIn("해시태그는 선택", writing)
        self.assertIn("3~8개", writing)
        self.assertIn("상황 태그", writing)
        self.assertIn("평가 태그", writing)

    def test_write_prompt_drops_ending_custom_layout_rating_taste(self):
        persona = validate(
            {
                "version": 1,
                "name": "t",
                "language": "ko",
                "items": [
                    {"category": "voice", "value": "VOICE_KEEP", "priority": 1},
                    {"category": "emoji", "value": "EMOJI_KEEP", "priority": 0},
                    {"category": "ending", "value": "ENDING_KEEP ~요로 맺는다", "priority": 1},
                    {
                        "category": "ending",
                        "value": "ENDING_RATING_DROP 마지막에 맛 별점(5점 만점) 요약",
                        "priority": 0,
                    },
                    {"category": "ending", "value": "ENDING_TAG_DROP [표지] 붙이기", "priority": 0},
                    {"category": "custom", "value": "CUSTOM_KEEP 독자에게 편하게", "priority": 0},
                    {
                        "category": "custom",
                        "value": "CUSTOM_TASTE_DROP 식감(쫄깃함, 바삭함) 구체적으로",
                        "priority": 0,
                    },
                    {"category": "custom", "value": "CUSTOM_RATING_DROP ⭐ 점수 표시", "priority": 0},
                    {"category": "structure", "value": "STRUCTURE_TAG_DROP [사진] 넣기", "priority": 0},
                    {"category": "structure", "value": "STRUCTURE_TASTE_DROP 쫄깃함 묘사", "priority": 0},
                    {"category": "structure", "value": "STRUCTURE_KEEP 짧은 도입", "priority": 0},
                ],
            }
        )
        writing = prompt_for(persona, "write")
        for marker in (
            "ENDING_RATING_DROP",
            "ENDING_TAG_DROP",
            "CUSTOM_TASTE_DROP",
            "CUSTOM_RATING_DROP",
            "STRUCTURE_TAG_DROP",
            "STRUCTURE_TASTE_DROP",
        ):
            self.assertNotIn(marker, writing)
        for marker in (
            "VOICE_KEEP",
            "EMOJI_KEEP",
            "ENDING_KEEP",
            "CUSTOM_KEEP",
            "STRUCTURE_KEEP",
        ):
            self.assertIn(marker, writing)
        self.assertNotIn("메모에 정보 없음", writing)
        for purpose in ("comment", "reply"):
            text = prompt_for(persona, purpose)
            for marker in ("ENDING_RATING_DROP", "CUSTOM_TASTE_DROP", "CUSTOM_RATING_DROP"):
                self.assertIn(marker, text)
            self.assertNotIn("STRUCTURE_KEEP", text)


class LearnTests(unittest.TestCase):
    def setUp(self):
        self.directory = workdir()
        self.addCleanup(shutil.rmtree, self.directory, True)

    def _source(self, name, text):
        path = self.directory / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_dry_run_is_deterministic_and_valid(self):
        polite = self._source("polite.md", "오늘 날씨가 좋아요. 커피를 마셨어요. 😊\n")
        plain = self._source("plain.md", "비가 왔다. 집에 있었다.\n")
        out = self.directory / "persona.json"

        def blocked(*args, **kwargs):
            raise AssertionError("network")

        old = urllib.request.urlopen
        urllib.request.urlopen = blocked
        try:
            with env(INSUNG_API_BASE="http://127.0.0.1:9", INSUNG_API_KEY=None, INSUNG_MODEL=None):
                code, _, err = run(
                    [
                        "persona",
                        "learn",
                        "--from",
                        str(polite),
                        "--name",
                        "연습",
                        "--provider-base",
                        "http://127.0.0.1:9",
                        "--dry-run",
                        "--out",
                        str(out),
                    ]
                )
        finally:
            urllib.request.urlopen = old
        self.assertEqual(code, 0, err)
        first = load(out)
        again = learn_persona([str(polite)], name="연습", dry_run=True)
        self.assertEqual(first, again)
        self.assertEqual(first["name"], "연습")
        self.assertEqual(validate(first), first)
        values = {item["category"]: item["value"] for item in first["items"]}
        self.assertEqual(values["custom"], "dry-run sample")
        self.assertIn("해요체", values["ending"])
        self.assertIn("이모지", values["emoji"])
        self.assertNotIn("쓰지 않는다", values["emoji"])
        other = learn_persona([str(plain)], name="연습", dry_run=True)
        other_values = {item["category"]: item["value"] for item in other["items"]}
        self.assertIn("다로", other_values["ending"])
        self.assertIn("쓰지 않는다", other_values["emoji"])

    def test_dry_run_does_not_clobber_on_failure(self):
        out = self.directory / "persona.json"
        atomic_write_text(out, dumps(SAMPLE))
        before = out.read_bytes()
        empty = self._source("empty.md", "  \n")
        code, _, err = run(
            ["persona", "learn", "--from", str(empty), "--dry-run", "--out", str(out)]
        )
        self.assertEqual(code, 2)
        self.assertIn("빈 파일", err)
        self.assertEqual(out.read_bytes(), before)

        huge = self.directory / "huge.md"
        huge.write_bytes(b"a" * (MAX_BYTES + 1))
        code, _, err = run(
            ["persona", "learn", "--from", str(huge), "--dry-run", "--out", str(out)]
        )
        self.assertEqual(code, 2)
        self.assertIn("너무 큽니다", err)
        self.assertEqual(out.read_bytes(), before)

        binary = self._source("bin.md", "placeholder")
        binary.write_bytes(b"\xff\xfe not utf-8")
        code, _, err = run(
            ["persona", "learn", "--from", str(binary), "--dry-run", "--out", str(out)]
        )
        self.assertEqual(code, 2)
        self.assertIn("UTF-8", err)
        self.assertEqual(out.read_bytes(), before)

        paths = []
        for index in range(21):
            paths.append(str(self._source("%d.md" % index, "글입니다.\n")))
        code, _, err = run(["persona", "learn", "--from", *paths, "--dry-run", "--out", str(out)])
        self.assertEqual(code, 2)
        self.assertIn("20개", err)
        self.assertEqual(out.read_bytes(), before)

    def test_long_source_is_truncated_not_rejected(self):
        path = self._source("long.md", "요" * 15000)
        data = learn_persona([str(path)], dry_run=True)
        self.assertEqual(validate(data)["items"][-1]["value"], "dry-run sample")
        self.assertIn("충분히 길게", dumps(data))


class LlmTests(unittest.TestCase):
    def test_missing_env_does_not_call_transport(self):
        def boom(*args, **kwargs):
            raise AssertionError("network")

        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            with self.assertRaises(InsungError) as caught:
                chat("시스템", "사용자", transport=boom)
        message = str(caught.exception)
        self.assertIn("INSUNG_API_KEY", message)
        self.assertIn("INSUNG_MODEL", message)

    def test_timeout_transport(self):
        def slow(*args, **kwargs):
            raise TimeoutError("timed out")

        with self.assertRaises(InsungError) as caught:
            chat("시스템", "사용자", base="http://127.0.0.1:9/v1", model="m", transport=slow)
        self.assertIn("초과", str(caught.exception))

    def test_stub_success_http_error_and_bad_json(self):
        key = "sk-test-do-not-print"
        ok = Stub("ok", leak=key)
        self.addCleanup(ok.close)
        text = chat("시스템", "사용자", base=ok.base, api_key=key, model="demo", temperature=0.2)
        self.assertIn("창가에 앉아", text)
        payload = json.loads(ok.server.last_body.decode("utf-8"))
        self.assertEqual(payload["model"], "demo")
        self.assertEqual(payload["temperature"], 0.2)
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertEqual(ok.server.last_auth, "Bearer " + key)
        self.assertNotIn(key, text)

        failed = Stub("http", leak=key)
        self.addCleanup(failed.close)
        with self.assertRaises(InsungError) as caught:
            chat("시스템", "사용자", base=failed.base, api_key=key, model="demo")
        self.assertIn("HTTP 500", str(caught.exception))
        self.assertNotIn(key, str(caught.exception))
        self.assertNotIn("Traceback", str(caught.exception))

        bad = Stub("bad", leak=key)
        self.addCleanup(bad.close)
        with self.assertRaises(InsungError) as caught:
            chat("시스템", "사용자", base=bad.base, api_key=key, model="demo")
        self.assertIn("해석하지 못했습니다", str(caught.exception))
        self.assertNotIn(key, str(caught.exception))

    def test_loopback_without_key(self):
        stub = Stub("ok")
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            text = chat("시스템", "사용자", base=stub.base, model="local")
        self.assertIn("창가", text)
        self.assertIsNone(stub.server.last_auth)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.directory = workdir()
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.persona = self.directory / "persona.json"
        atomic_write_text(self.persona, dumps(SAMPLE))
        self.post = ROOT / "examples" / "sample-post.md"

    def test_dry_run_outputs_and_json(self):
        old = urllib.request.urlopen

        def blocked(*args, **kwargs):
            raise AssertionError("network")

        urllib.request.urlopen = blocked
        try:
            with env(INSUNG_API_BASE="http://127.0.0.1:9", INSUNG_API_KEY=None, INSUNG_MODEL=None):
                code, out, err = run(
                    [
                        "write",
                        "--persona",
                        str(self.persona),
                        "--topic",
                        "주말 서울 카페",
                        "--memo",
                        "아메리카노 한 잔",
                        "--dry-run",
                    ]
                )
                write_json = run(
                    [
                        "write",
                        "--persona",
                        str(self.persona),
                        "--topic",
                        "주말 서울 카페",
                        "--memo",
                        "아메리카노 한 잔",
                        "--dry-run",
                        "--json",
                    ]
                )
                comment = run(
                    [
                        "comment",
                        "--persona",
                        str(self.persona),
                        "--post",
                        str(self.post),
                        "--dry-run",
                        "--json",
                    ]
                )
                reply = run(
                    [
                        "reply",
                        "--persona",
                        str(self.persona),
                        "--comment",
                        "글 잘 읽었습니다",
                        "--dry-run",
                        "--json",
                    ]
                )
        finally:
            urllib.request.urlopen = old
        self.assertEqual(code, 0, err)
        self.assertTrue(hangul(out))
        self.assertIn("주말 서울 카페", out)
        self.assertIn("친근하고 다정한 해요체", out)
        self.assertIn("아메리카노 한 잔", out)
        self.assertNotIn("<!--", out)
        self.assertIn("dry-run", err)
        self.assertNotIn("Traceback", err)

        payload = json.loads(write_json[1])
        self.assertEqual(payload["tool"], "write")
        self.assertEqual(payload["persona"], "샘플 페르소나")
        self.assertIs(payload["dry_run"], True)
        self.assertEqual(payload["title"], "주말 서울 카페")
        self.assertTrue(hangul(payload["text"]))
        self.assertEqual(payload["check"]["ok"], True)
        self.assertEqual(payload["check"]["errors"], [])
        self.assertEqual(payload["check"]["warnings"], ["dry_run"])
        self.assertGreater(payload["check"]["metrics"]["chars"], 0)

        payload = json.loads(comment[1])
        self.assertEqual(
            set(payload),
            {"tool", "persona", "dry_run", "text", "title"},
        )
        self.assertEqual(payload["tool"], "comment")
        self.assertIs(payload["dry_run"], True)
        self.assertNotIn("?", payload["text"])
        self.assertTrue(hangul(payload["text"]))

        payload = json.loads(reply[1])
        self.assertEqual(payload["tool"], "reply")
        self.assertIs(payload["dry_run"], True)
        self.assertIn("글 잘 읽었습니다", payload["text"])
        self.assertTrue(hangul(payload["text"]))
        self.assertNotIn("title", payload)

    def test_out_writes_and_bad_path_refuses(self):
        dest = self.directory / "draft.md"
        code, out, err = run(
            [
                "write",
                "--persona",
                str(self.persona),
                "--topic",
                "주말 서울 카페",
                "--dry-run",
                "--out",
                str(dest),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        self.assertIn("주말 서울 카페", dest.read_text(encoding="utf-8"))

        missing = self.directory / "missing" / "draft.md"
        code, out, err = run(
            [
                "comment",
                "--persona",
                str(self.persona),
                "--post",
                str(self.post),
                "--dry-run",
                "--out",
                str(missing),
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("디렉터리", err)
        self.assertFalse(missing.exists())
        self.assertFalse((self.directory / "missing").exists())

        code, _, err = run(
            [
                "reply",
                "--persona",
                str(self.persona),
                "--comment",
                "감사합니다",
                "--dry-run",
                "--out",
                str(self.directory),
            ]
        )
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

        bad = self.directory / "bad.json"
        bad.write_text('{"version": 1}', encoding="utf-8")
        out_path = self.directory / "should-not.md"
        code, _, err = run(
            ["write", "--persona", str(bad), "--topic", "카페", "--dry-run", "--out", str(out_path)]
        )
        self.assertEqual(code, 2)
        self.assertFalse(out_path.exists())

    def test_real_write_uses_stub(self):
        stub = Stub("ok")
        self.addCleanup(stub.close)
        with env(
            INSUNG_API_BASE=stub.base,
            INSUNG_API_KEY="local-key",
            INSUNG_MODEL="demo",
            INSUNG_TIMEOUT="5",
        ):
            code, out, err = run(
                ["write", "--persona", str(self.persona), "--topic", "카페", "--json"]
            )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertIs(payload["dry_run"], False)
        self.assertIn("창가에 앉아", payload["text"])
        self.assertEqual(payload["title"], "비 오는 날")
        self.assertEqual(payload["check"]["ok"], True)
        self.assertEqual(payload["check"]["errors"], [])
        self.assertIsInstance(payload["check"]["warnings"], list)
        metrics = payload["check"]["metrics"]
        self.assertEqual(metrics["title_chars"], len("비 오는 날"))
        self.assertEqual(metrics["paragraphs"], 2)
        self.assertGreaterEqual(metrics["chars"], 100)
        self.assertEqual(len(stub.server.bodies), 1)

    def test_write_default_min_chars_accepts_brief_draft(self):
        stub = Stub("none", sequence=[BRIEF_DRAFT])
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            code, out, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--memo",
                    "비 오는 날 창가 자리",
                    "--provider-base",
                    stub.base,
                    "--model",
                    "demo",
                    "--retries",
                    "0",
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["check"]["ok"], payload["check"]["errors"])
        self.assertLess(payload["check"]["metrics"]["chars"], 300)

    def test_write_memo_file_reaches_prompt(self):
        memo_file = self.directory / "memo.txt"
        memo_file.write_text("창가 자리, 커피 한 잔\n주차는 건물 뒤쪽", encoding="utf-8")
        stub = Stub("ok")
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            code, out, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--memo-file",
                    str(memo_file),
                    "--provider-base",
                    stub.base,
                    "--model",
                    "demo",
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        self.assertEqual(len(stub.server.bodies), 1)
        request = json.loads(stub.server.bodies[0].decode("utf-8"))
        user = request["messages"][1]["content"]
        self.assertIn("창가 자리, 커피 한 잔", user)
        self.assertIn("주차는 건물 뒤쪽", user)

        missing = self.directory / "nope.txt"
        code, _, err = run(
            [
                "write",
                "--persona",
                str(self.persona),
                "--topic",
                "카페",
                "--memo-file",
                str(missing),
                "--dry-run",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("없습니다", err)

        code, _, err = run(
            [
                "write",
                "--persona",
                str(self.persona),
                "--topic",
                "카페",
                "--memo",
                "메모",
                "--memo-file",
                str(memo_file),
                "--dry-run",
            ]
        )
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_write_limits_validation_and_effect(self):
        for extra in (
            ["--min-chars", "0"],
            ["--min-chars", "500", "--max-chars", "100"],
            ["--retries", "4"],
            ["--retries", "-1"],
        ):
            with self.subTest(extra=extra):
                code, _, err = run(
                    [
                        "write",
                        "--persona",
                        str(self.persona),
                        "--topic",
                        "카페",
                        "--dry-run",
                        *extra,
                    ]
                )
                self.assertEqual(code, 2)
                self.assertNotIn("Traceback", err)

        stub = Stub("ok")
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            code, _, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--provider-base",
                    stub.base,
                    "--model",
                    "demo",
                    "--min-chars",
                    "5000",
                    "--retries",
                    "0",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("초안 검사 실패", err)
        self.assertIn("too_short:", err)
        self.assertEqual(len(stub.server.bodies), 1)

        stub = Stub("ok")
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            code, out, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--provider-base",
                    stub.base,
                    "--model",
                    "demo",
                    "--max-chars",
                    "400",
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["check"]["ok"], True)
        self.assertLessEqual(payload["check"]["metrics"]["chars"], 400)

    def test_write_retry_then_success(self):
        stub = Stub("none", sequence=[BAD_DRAFT, GOOD_DRAFT])
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            code, out, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--provider-base",
                    stub.base,
                    "--model",
                    "demo",
                    "--retries",
                    "1",
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        self.assertEqual(len(stub.server.bodies), 2)
        retry = json.loads(stub.server.bodies[1].decode("utf-8"))
        system = retry["messages"][0]["content"]
        user = retry["messages"][1]["content"]
        first = json.loads(stub.server.bodies[0].decode("utf-8"))
        self.assertEqual(system, first["messages"][0]["content"])
        for reason in (
            "placeholder:메모에 정보 없음",
            "banned_phrase:입안 가득",
            "taste_not_in_memo:쫄깃",
            "number_not_in_memo:5",
            "rating_not_in_memo",
        ):
            self.assertIn(reason, user)
        self.assertIn("수정 지시", user)
        payload = json.loads(out)
        self.assertEqual(payload["check"]["ok"], True)

    def test_write_fails_closed_without_writing(self):
        out_path = self.directory / "bad-draft.md"
        stub = Stub("none", sequence=[BAD_DRAFT, BAD_DRAFT])
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            code, out, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--provider-base",
                    stub.base,
                    "--model",
                    "demo",
                    "--retries",
                    "1",
                    "--out",
                    str(out_path),
                ]
            )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("초안 검사 실패", err)
        self.assertFalse(out_path.exists())
        self.assertEqual(len(stub.server.bodies), 2)

        stub = Stub("none", sequence=[BAD_DRAFT, GOOD_DRAFT])
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            code, _, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--provider-base",
                    stub.base,
                    "--model",
                    "demo",
                    "--retries",
                    "0",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("초안 검사 실패", err)
        self.assertEqual(len(stub.server.bodies), 1)

    def test_write_per_call_model_base_temperature(self):
        stub = Stub("ok")
        self.addCleanup(stub.close)
        with env(
            INSUNG_API_BASE="http://127.0.0.1:9/v1",
            INSUNG_MODEL="env-model",
            INSUNG_API_KEY=None,
            INSUNG_TEMPERATURE=None,
        ):
            code, out, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--provider-base",
                    stub.base,
                    "--model",
                    "call-model",
                    "--temperature",
                    "0.2",
                    "--json",
                ]
            )
        self.assertEqual(code, 0, err)
        request = json.loads(stub.server.last_body.decode("utf-8"))
        self.assertEqual(request["model"], "call-model")
        self.assertEqual(request["temperature"], 0.2)
        self.assertEqual(len(stub.server.bodies), 1)

    def test_write_human_mode_prints_warnings(self):
        stub = Stub("ok")
        self.addCleanup(stub.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None, INSUNG_API_BASE=None):
            code, out, err = run(
                [
                    "write",
                    "--persona",
                    str(self.persona),
                    "--topic",
                    "카페",
                    "--provider-base",
                    stub.base,
                    "--model",
                    "demo",
                ]
            )
        self.assertEqual(code, 0, err)
        self.assertIn("비 오는 날", out)
        self.assertIn("검사 경고: short_of_goal:", err)
        self.assertNotIn("Traceback", err)

    def test_learn_stub_overwrites_only_after_validation(self):
        out = self.directory / "learned.json"
        atomic_write_text(out, dumps(SAMPLE))
        before = out.read_bytes()
        source = self.directory / "note.md"
        source.write_text("짧은 글입니다.\n", encoding="utf-8")
        key = "sk-test-do-not-print"
        bad = Stub("bad", leak=key)
        self.addCleanup(bad.close)
        with env(INSUNG_API_KEY=key, INSUNG_MODEL=None):
            code, _, err = run(
                [
                    "persona",
                    "learn",
                    "--from",
                    str(source),
                    "--provider-base",
                    bad.base,
                    "--model",
                    "demo",
                    "--out",
                    str(out),
                ]
            )
        self.assertEqual(code, 2)
        self.assertNotIn(key, err)
        self.assertEqual(out.read_bytes(), before)

        good = Stub("persona")
        self.addCleanup(good.close)
        with env(INSUNG_API_KEY=None, INSUNG_MODEL=None):
            code, _, err = run(
                [
                    "persona",
                    "learn",
                    "--from",
                    str(source),
                    "--name",
                    "지정",
                    "--provider-base",
                    good.base,
                    "--model",
                    "demo",
                    "--out",
                    str(out),
                ]
            )
        self.assertEqual(code, 0, err)
        learned = load(out)
        self.assertEqual(learned["name"], "지정")
        self.assertEqual(learned["items"][0]["value"], "짧은 해요체")

    def test_module_entrypoint(self):
        dest = self.directory / "sample.json"
        proc = subprocess.run(
            [sys.executable, "-m", "insung", "persona", "sample", "--out", str(dest)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(load(dest)["name"], "샘플 페르소나")
        code, _, err = run([])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)


class WriteCheckTests(unittest.TestCase):
    def base(self, body, title="# 좋은 제목입니다", **kwargs):
        text = title + "\n\n" + body
        kwargs.setdefault("min_chars", 1)
        return check_draft(text, **kwargs)

    def test_helpers_and_metrics(self):
        body = "첫 문단 문장입니다.\n\n둘째 문단입니다."
        text = "# 좋은 제목입니다\n\n" + body + "\n\n#해시태그 #태그\n"
        result = check_draft(text, min_chars=1)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(extract_title(text), "좋은 제목입니다")
        self.assertEqual(result["metrics"]["title_chars"], len("좋은 제목입니다"))
        self.assertEqual(result["metrics"]["paragraphs"], 2)
        self.assertEqual(
            result["metrics"]["chars"], len("첫 문단 문장입니다. 둘째 문단입니다.")
        )
        self.assertTrue(has_emoji("😊"))
        self.assertTrue(has_emoji("⭐"))
        self.assertFalse(has_emoji("가나다"))
        two = check_draft("# 좋은 제목입니다\n\n" + body, min_chars=1)
        self.assertEqual(two["metrics"]["paragraphs"], 2)
        self.assertTrue(two["ok"], two["errors"])

    def test_title_errors(self):
        self.assertIn("title_missing", self.base("본문만 있습니다.", title="")["errors"])
        self.assertIn(
            "title_too_short", self.base("본문입니다.", title="# 짧음")["errors"]
        )
        self.assertIn(
            "title_too_long", self.base("본문입니다.", title="# " + "가" * 51)["errors"]
        )
        self.assertIn(
            "title_emoji", self.base("본문입니다.", title="# 좋은 제목 😊")["errors"]
        )

    def test_placeholder_and_scaffold_errors(self):
        cases = [
            ("(메모에 정보 없음)", "placeholder:메모에 정보 없음"),
            ("정보 없음", "placeholder:정보 없음"),
            ("[사진]", "placeholder:[사진]"),
            ("[QUOTE] 인용", "placeholder:[QUOTE]"),
            ("[H2] 소제목", "placeholder:[H2]"),
            ("TODO 정리", "placeholder:TODO"),
            ("TBD 정리", "placeholder:TBD"),
            ("---", "template_line:---"),
            ("***", "template_line:***"),
            ("- **가격**: 5,000원", "template_line:- **가격**: 5,000원"),
        ]
        for line, expected in cases:
            with self.subTest(line=line):
                result = self.base("본문 문장입니다.\n\n" + line)
                self.assertIn(expected, result["errors"])
                self.assertFalse(result["ok"])

    def test_banned_phrase_and_memo_allowance(self):
        result = self.base("입안 가득 맛있는 곳입니다.")
        self.assertIn("banned_phrase:입안 가득", result["errors"])
        allowed = self.base("입안 가득 맛있는 곳입니다.", memo="입안 가득")
        self.assertNotIn("banned_phrase:입안 가득", allowed["errors"])
        for phrase in BANNED_PHRASES:
            with self.subTest(phrase=phrase):
                res = self.base("본문입니다. " + phrase + " 라고 합니다.")
                self.assertIn("banned_phrase:" + phrase, res["errors"])

    def test_taste_stems_need_memo(self):
        self.assertIn("taste_not_in_memo:쫄깃", self.base("쫄깃한 면을 먹었습니다.")["errors"])
        self.assertNotIn(
            "taste_not_in_memo:매콤",
            self.base("매콤한 맛이 납니다.", memo="매콤함이 있다")["errors"],
        )
        self.assertNotIn(
            "taste_not_in_memo:느끼",
            self.base("느끼한 편입니다.", memo="느끼함이 있다")["errors"],
        )
        self.assertIn("taste_not_in_memo:괜찮", self.base("괜찮더라구요.")["errors"])
        self.assertNotIn(
            "taste_not_in_memo:괜찮",
            self.base("괜찮더라구요.", memo="괜찮은 곳")["errors"],
        )

    def test_v021_banned_phrases_and_memo_allowance(self):
        phrases = (
            "데이트",
            "추천",
            "한 번쯤",
            "좋을 것 같",
            "참고하면",
            "커플",
            "여자친구",
            "남자친구",
            "여친",
            "남친",
            "가족",
            "아이와",
            "애기",
            "들러보",
        )
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                bad = self.base("문장입니다. " + phrase + " 이야기입니다.")
                self.assertIn("banned_phrase:" + phrase, bad["errors"])
                allowed = self.base(
                    "문장입니다. " + phrase + " 이야기입니다.", memo=phrase
                )
                self.assertNotIn("banned_phrase:" + phrase, allowed["errors"])

    def test_v022_banned_phrases_and_memo_allowance(self):
        phrases = ("만족", "알차", "즐거웠", "남겨둘게", "적어둘게")
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                bad = self.base("문장입니다. " + phrase + " 이야기입니다.")
                self.assertIn("banned_phrase:" + phrase, bad["errors"])
                allowed = self.base(
                    "문장입니다. " + phrase + " 이야기입니다.", memo=phrase
                )
                self.assertNotIn("banned_phrase:" + phrase, allowed["errors"])
        drafts = (
            "만족스러웠어요.",
            "구성이 알차서 좋았습니다.",
            "즐거웠습니다.",
            "가게 정보도 함께 남겨둘게요.",
            "다음에 또 적어둘게요.",
        )
        for sentence in drafts:
            with self.subTest(sentence=sentence):
                self.assertIn("banned_phrase:", " ".join(self.base(sentence)["errors"]))
                memo_result = self.base(sentence, memo=sentence)
                self.assertFalse(
                    any(
                        e.startswith("banned_phrase:") for e in memo_result["errors"]
                    ),
                    memo_result["errors"],
                )
        prompt = writing_system("페르소나")
        self.assertIn("가게 정보를 남겨둘게요/적어둘게요", prompt)
        for phrase in ("만족", "알차", "즐거웠", "남겨둘게", "적어둘게"):
            self.assertIn(phrase, prompt)

    def test_number_errors(self):
        self.assertIn("number_not_in_memo:5", self.base("5명이 왔습니다.")["errors"])
        self.assertNotIn(
            "number_not_in_memo:5", self.base("5명이 왔습니다.", memo="5명 방문")["errors"]
        )
        self.assertNotIn(
            "number_not_in_memo:5000",
            self.base("5000원입니다.", memo="5,000원")["errors"],
        )
        self.assertIn(
            "number_not_in_memo:5", self.base("5명이 왔습니다.", memo="50명")["errors"]
        )

    def test_rating_errors(self):
        for body in ("⭐ 좋았습니다.", "별점입니다.", "4점입니다.", "4/5입니다."):
            with self.subTest(body=body):
                self.assertIn("rating_not_in_memo", self.base(body)["errors"])
        allowed = self.base("별점 5점입니다.", memo="별점 5점")
        self.assertNotIn("rating_not_in_memo", allowed["errors"])

    def test_persona_name_errors(self):
        persona = {"name": "인성이", "items": []}
        self.assertIn(
            "persona_name:인성이",
            self.base("인성이가 씁니다.", persona=persona)["errors"],
        )
        self.assertNotIn(
            "persona_name:인성이",
            self.base("인성이가 씁니다.", memo="인성이", persona=persona)["errors"],
        )
        short = {"name": "가", "items": []}
        self.assertFalse(
            any(e.startswith("persona_name") for e in self.base("가가 씁니다.", persona=short)["errors"])
        )

    def test_length_errors_and_goal_warnings(self):
        short = check_draft("# 좋은 제목입니다\n\n짧습니다.", min_chars=100)
        self.assertFalse(short["ok"])
        self.assertIn("too_short:", short["errors"][-1])
        self.assertIn("<100", short["errors"][-1])
        self.assertTrue(any(w.startswith("short_of_goal:") for w in short["warnings"]))
        long = check_draft(
            "# 좋은 제목입니다\n\n" + "문장입니다. " * 600,
            min_chars=1,
            max_chars=3000,
        )
        self.assertTrue(any(e.startswith("too_long:") for e in long["errors"]))
        self.assertIn("over_goal", " ".join(long["warnings"]))

    def test_default_min_chars_passes_brief_draft_and_fails_under_100(self):
        brief = check_draft(BRIEF_DRAFT, memo="비 오는 날 창가 자리")
        self.assertTrue(brief["ok"], brief["errors"])
        self.assertGreaterEqual(brief["metrics"]["chars"], 150)
        self.assertLess(brief["metrics"]["chars"], 300)
        short = check_draft("# 좋은 제목입니다\n\n짧습니다.")
        self.assertFalse(short["ok"])
        self.assertTrue(any(e.startswith("too_short:") and e.endswith("<100") for e in short["errors"]))

    def test_warnings(self):
        one = check_draft("# 좋은 제목입니다\n\n한 문단만 있습니다.", min_chars=1)
        self.assertIn("one_paragraph", one["warnings"])
        many = check_draft(
            "# 좋은 제목입니다\n\n😊😊😊😊😊😊😊😊😊😊😊😊😊",
            min_chars=1,
        )
        self.assertIn("emoji_many", many["warnings"])
        persona = {
            "name": "t",
            "items": [{"category": "ending", "value": "문장 끝을 ~요로 맺는다"}],
        }
        mixed = check_draft(
            "# 좋은 제목입니다\n\n어제 카페에 갔다.\n\n오늘도 갔어요.",
            min_chars=1,
            persona=persona,
        )
        self.assertIn("ending_mixed", mixed["warnings"])
        clean = check_draft(
            "# 좋은 제목입니다\n\n어제 카페에 갔어요.\n\n오늘도 갔어요.",
            min_chars=1,
            persona=persona,
        )
        self.assertNotIn("ending_mixed", clean["warnings"])


class CheckCliTests(unittest.TestCase):
    def setUp(self):
        self.directory = workdir()
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.persona = self.directory / "persona.json"
        atomic_write_text(self.persona, dumps(SAMPLE))
        self.good = self.directory / "good.md"
        self.good.write_text(GOOD_DRAFT, encoding="utf-8")
        self.bad = self.directory / "bad.md"
        self.bad.write_text(BAD_DRAFT, encoding="utf-8")
        self.memo = self.directory / "memo.txt"
        self.memo.write_text("입안 가득", encoding="utf-8")

    def test_check_ok_human_and_json(self):
        code, out, err = run(
            ["check", "--text", str(self.good), "--topic", "카페", "--persona", str(self.persona)]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("통과", out)
        self.assertIn("본문", out)
        self.assertIn("제목", out)
        self.assertNotIn("오류:", out)
        code, out, err = run(
            ["check", "--text", str(self.good), "--topic", "카페", "--json"]
        )
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(set(data), {"ok", "errors", "warnings", "metrics"})
        self.assertIs(data["ok"], True)
        self.assertEqual(data["errors"], [])
        self.assertGreaterEqual(data["metrics"]["chars"], 100)

    def test_check_errors_exit_1(self):
        code, out, err = run(["check", "--text", str(self.bad), "--topic", "카페"])
        self.assertEqual(code, 1)
        self.assertNotIn("통과", out)
        self.assertIn("오류:", out)
        self.assertIn("banned_phrase:입안 가득", out)
        code, out, err = run(["check", "--text", str(self.bad), "--topic", "카페", "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertIs(data["ok"], False)
        self.assertIn("taste_not_in_memo:쫄깃", data["errors"])

    def test_check_memo_file_and_persona(self):
        text = self.directory / "phrase.md"
        text.write_text("# 좋은 제목입니다\n\n입안 가득\n\n둘째 문단입니다.", encoding="utf-8")
        code, out, err = run(["check", "--text", str(text), "--min-chars", "1"])
        self.assertEqual(code, 1)
        self.assertIn("banned_phrase:입안 가득", out)
        code, out, err = run(
            ["check", "--text", str(text), "--min-chars", "1", "--memo-file", str(self.memo)]
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("통과", out)
        code, out, err = run(
            [
                "check",
                "--text",
                str(text),
                "--min-chars",
                "1",
                "--memo-file",
                str(self.memo),
                "--persona",
                str(self.persona),
            ]
        )
        self.assertEqual(code, 0, out + err)
        named = self.directory / "named.md"
        named.write_text(
            "# 좋은 제목입니다\n\n샘플 페르소나가 씁니다.\n\n둘째 문단입니다.", encoding="utf-8"
        )
        code, out, err = run(
            ["check", "--text", str(named), "--min-chars", "1", "--persona", str(self.persona)]
        )
        self.assertEqual(code, 1)
        self.assertIn("persona_name:샘플 페르소나", out)

    def test_check_bad_inputs_exit_2(self):
        code, _, err = run(["check", "--text", str(self.directory / "missing.md")])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        code, _, err = run(
            [
                "check",
                "--text",
                str(self.good),
                "--memo",
                "메모",
                "--memo-file",
                str(self.memo),
            ]
        )
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        code, _, err = run(
            ["check", "--text", str(self.good), "--memo-file", str(self.directory / "none.txt")]
        )
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        code, _, err = run(["check", "--text", str(self.good), "--min-chars", "0"])
        self.assertEqual(code, 2)
        code, _, err = run(
            ["check", "--text", str(self.good), "--min-chars", "500", "--max-chars", "100"]
        )
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        bad_persona = self.directory / "bad.json"
        bad_persona.write_text("{", encoding="utf-8")
        code, _, err = run(
            ["check", "--text", str(self.good), "--persona", str(bad_persona)]
        )
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
