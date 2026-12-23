"""Persona schema, validation, load/save, dry-run learn, and prompt folding."""

import json
import os
import re
import tempfile
from pathlib import Path

from insung import InsungError
from insung import prompts

_WRITE_MARKER_DROP_RE = re.compile(
    r"\[[^\]]*\]|<[^>]+>|사진|QUOTE|H[234]|MAP|스티커|표지|인용구|소제목"
    r"|별점|평점|만점|점수|⭐|\d+\s*점|\d+\s*/\s*5|N\s*(?:점|/\s*5)",
    re.IGNORECASE,
)

CATEGORIES = (
    "voice",
    "emoji",
    "structure",
    "ending",
    "forbidden",
    "custom",
    "formatting",
)
WRITE_CATEGORIES = (
    "voice",
    "emoji",
    "structure",
    "ending",
    "forbidden",
    "custom",
)
COMMENT_CATEGORIES = ("voice", "emoji", "ending", "forbidden", "custom")
LABELS = {
    "voice": "말투",
    "emoji": "이모지",
    "structure": "구성",
    "ending": "맺음",
    "forbidden": "금지",
    "custom": "기타",
    "formatting": "형식",
}

# shortcut: 1MB per source file and 12_000 joined chars; raise both if learn needs more.
MAX_ITEMS = 200
MAX_VALUE = 500
MAX_NAME = 80
MAX_FILES = 20
MAX_CHARS = 12000
MAX_BYTES = 1000000

SAMPLE = {
    "version": 1,
    "name": "샘플 페르소나",
    "language": "ko",
    "items": [
        {"category": "voice", "value": "친근하고 다정한 해요체", "priority": 1},
        {"category": "emoji", "value": "😊 ✨ 를 문장 끝에 가끔", "priority": 0},
        {
            "category": "structure",
            "value": "짧은 도입, 본문 두세 단락, 한 줄 마무리",
            "priority": 0,
        },
        {"category": "ending", "value": "문장은 ~요로 맺는다", "priority": 1},
        {
            "category": "forbidden",
            "value": "없는 가격·메뉴·장소를 만들지 않는다",
            "priority": 1,
        },
        {"category": "custom", "value": "독자에게 말하듯 편안하게", "priority": 0},
    ],
}


def dumps(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _one_line(value):
    return " ".join(str(value).split())


def validate(data):
    """Return a normalized persona or raise InsungError. Never writes."""
    if not isinstance(data, dict):
        raise InsungError("페르소나 JSON이 아닙니다.")
    if data.get("version") != 1:
        raise InsungError("버전은 1만 지원합니다.")
    name = data.get("name")
    if not isinstance(name, str):
        raise InsungError("페르소나 이름은 문자열이어야 합니다.")
    name = _one_line(name)
    if not name:
        raise InsungError("페르소나 이름이 비어 있습니다.")
    if len(name) > MAX_NAME:
        raise InsungError("페르소나 이름이 너무 깁니다.")
    language = data.get("language", "ko")
    if not isinstance(language, str):
        raise InsungError("언어 값이 잘못되었습니다.")
    language = _one_line(language)
    if not language:
        raise InsungError("언어 값이 잘못되었습니다.")
    items = data.get("items")
    if not isinstance(items, list):
        raise InsungError("항목 목록이 잘못되었습니다.")
    if len(items) > MAX_ITEMS:
        raise InsungError("항목은 200개를 넘을 수 없습니다.")
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            raise InsungError("항목 형식이 잘못되었습니다.")
        category = item.get("category")
        if category not in CATEGORIES:
            raise InsungError("알 수 없는 분류입니다: %s" % category)
        value = item.get("value")
        if not isinstance(value, str):
            raise InsungError("항목 값은 문자열이어야 합니다.")
        value = _one_line(value)
        if not value:
            raise InsungError("항목 값이 비어 있습니다.")
        if len(value) > MAX_VALUE:
            raise InsungError("항목 값은 500자를 넘을 수 없습니다.")
        if "priority" in item:
            priority = item.get("priority")
        else:
            priority = 0
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise InsungError("우선순위는 정수여야 합니다.")
        normalized.append(
            {"category": category, "value": value, "priority": priority}
        )
    return {
        "version": 1,
        "name": name,
        "language": language,
        "items": normalized,
    }


def read_utf8(path, kind="파일"):
    file = Path(path)
    if not file.is_file():
        raise InsungError("%s 파일이 없습니다: %s" % (kind, file))
    try:
        size = file.stat().st_size
    except OSError:
        raise InsungError("%s 파일을 읽을 수 없습니다: %s" % (kind, file))
    if size > MAX_BYTES:
        raise InsungError("파일이 너무 큽니다: %s" % file)
    try:
        text = file.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise InsungError("UTF-8로 읽을 수 없습니다: %s" % file)
    except OSError:
        raise InsungError("%s 파일을 읽을 수 없습니다: %s" % (kind, file))
    if not text.strip():
        raise InsungError("빈 파일입니다: %s" % file)
    return text


def load(path):
    text = read_utf8(path, kind="페르소나")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise InsungError("페르소나 JSON이 아닙니다.")
    return validate(data)


def atomic_write_text(path, text):
    """Write text only after the caller has validated it. Mode 0600."""
    file = Path(path)
    parent = file.parent
    if parent.as_posix() not in ("", ".") and not parent.is_dir():
        raise InsungError("저장할 디렉터리가 없습니다: %s" % parent)
    if file.exists() and not file.is_file():
        raise InsungError("저장할 수 없습니다: %s" % file)
    directory = "." if parent.as_posix() in ("", ".") else str(parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".insung-", suffix=".tmp", dir=directory)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, file)
    except OSError:
        raise InsungError("파일을 저장하지 못했습니다: %s" % file)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    try:
        os.chmod(file, 0o600)
    except OSError:
        pass


def read_sources(paths):
    if not paths:
        raise InsungError("학습할 파일이 없습니다.")
    if len(paths) > MAX_FILES:
        raise InsungError("파일은 최대 20개까지입니다.")
    parts = [read_utf8(path) for path in paths]
    text = "\n\n".join(parts)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]
    return text


def _has_emoji(text):
    for char in text:
        code = ord(char)
        if 0x1F300 <= code <= 0x1FAFF or 0x2600 <= code <= 0x27BF:
            return True
    return False


def heuristic_persona(name, text):
    """Deterministic offline persona. No network."""
    polite = text.count("요") >= text.count("다")
    if polite:
        voice = "친근한 해요체"
        ending = "문장 끝을 해요체(~요)로 맺는다"
    else:
        voice = "담백한 서술체"
        ending = "문장 끝을 다로 맺는다"
    if _has_emoji(text):
        emoji = "이모지를 문장 끝에 가끔 쓴다"
    else:
        emoji = "이모지를 쓰지 않는다"
    length = len(text)
    if length < 400:
        size = "짧게"
    elif length < 2000:
        size = "중간 길이로"
    else:
        size = "충분히 길게"
    return validate(
        {
            "version": 1,
            "name": name,
            "language": "ko",
            "items": [
                {"category": "voice", "value": voice, "priority": 1},
                {"category": "emoji", "value": emoji, "priority": 0},
                {"category": "structure", "value": "글은 %s 쓴다" % size, "priority": 0},
                {"category": "ending", "value": ending, "priority": 1},
                {
                    "category": "forbidden",
                    "value": "확인되지 않은 사실은 쓰지 않는다",
                    "priority": 1,
                },
                {"category": "custom", "value": "dry-run sample", "priority": 0},
            ],
        }
    )


def parse_model_persona(raw, fallback_name):
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise InsungError("모델이 올바른 페르소나 JSON을 주지 않았습니다.")
    if isinstance(data, list):
        data = {
            "version": 1,
            "name": fallback_name,
            "language": "ko",
            "items": data,
        }
    if not isinstance(data, dict):
        raise InsungError("모델이 올바른 페르소나 JSON을 주지 않았습니다.")
    data.setdefault("version", 1)
    data.setdefault("name", fallback_name)
    data.setdefault("language", "ko")
    return validate(data)


def learn_persona(paths, name=None, dry_run=False, base=None, model=None, transport=None):
    text = read_sources(paths)
    chosen = _one_line(name) if name else ""
    if not chosen:
        chosen = "학습 페르소나"
    if dry_run:
        data = heuristic_persona(chosen, text)
    else:
        from insung import llm

        raw = llm.chat(
            prompts.learn_system(),
            prompts.learn_user(chosen, text),
            base=base,
            model=model,
            transport=transport,
        )
        data = parse_model_persona(raw, chosen)
    if name and _one_line(name):
        data["name"] = _one_line(name)
        data = validate(data)
    return data


def _drop_for_write(item):
    category = item["category"]
    value = item["value"]
    if category in ("structure", "ending", "custom") and _WRITE_MARKER_DROP_RE.search(value):
        return True
    if category in ("structure", "custom") and any(
        stem in value for stem in prompts.TASTE_STEMS
    ):
        return True
    return False


def fold(persona, categories, sanitize_write=False):
    buckets = {}
    for index, item in enumerate(persona["items"]):
        category = item["category"]
        if category not in categories:
            continue
        if sanitize_write and _drop_for_write(item):
            continue
        buckets.setdefault(category, []).append((index, item))
    lines = []
    for category in categories:
        rows = buckets.get(category) or []
        if not rows:
            continue
        rows.sort(key=lambda pair: (-pair[1]["priority"], pair[0]))
        lines.append("[%s]" % LABELS[category])
        for _, item in rows:
            lines.append("- %s" % item["value"])
    return "\n".join(lines) if lines else "(항목 없음)"


def prompt_for(persona, purpose):
    persona = validate(persona)
    if purpose == "write":
        return prompts.writing_system(
            fold(persona, WRITE_CATEGORIES, sanitize_write=True)
        )
    if purpose == "comment":
        return prompts.comment_system(fold(persona, COMMENT_CATEGORIES))
    if purpose == "reply":
        return prompts.reply_system(fold(persona, COMMENT_CATEGORIES))
    raise InsungError("알 수 없는 용도입니다.")


def format_show(persona):
    persona = validate(persona)
    lines = [
        "%s (%s) · 항목 %d" % (persona["name"], persona["language"], len(persona["items"])),
        "",
    ]
    grouped = {category: [] for category in CATEGORIES}
    for item in persona["items"]:
        grouped[item["category"]].append(item)
    for category in CATEGORIES:
        rows = grouped[category]
        if not rows:
            continue
        lines.append("[%s]" % LABELS[category])
        for item in rows:
            if item["priority"]:
                lines.append("- %s (우선 %d)" % (item["value"], item["priority"]))
            else:
                lines.append("- %s" % item["value"])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
