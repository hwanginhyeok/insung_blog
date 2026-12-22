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
from insung.prompts import NICK_BAN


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
        leak = getattr(self.server, "leak", "")
        mode = self.server.mode
        status = 200
        if mode == "ok":
            body = json.dumps(
                {"choices": [{"message": {"content": "# 비 오는 날\n\n창가에 앉았습니다."}}]},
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
    def __init__(self, mode, leak=""):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.mode = mode
        self.server.leak = leak
        self.server.last_body = b""
        self.server.last_auth = None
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
        self.assertIn("창가에 앉았습니다", text)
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
        self.assertIn("창가에 앉았습니다", payload["text"])
        self.assertEqual(payload["title"], "비 오는 날")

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


if __name__ == "__main__":
    unittest.main()
