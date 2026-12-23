"""Deterministic checks for generated blog drafts. Stdlib only."""

import re

from insung.prompts import BANNED_PHRASES, TASTE_STEMS

_MD_HEADING_RE = re.compile(r"^\s*#{1,6}(?:\s+|$)")
_TITLE_LINE_RE = re.compile(r"^\s*#(?!#)\s*(.*)$")
_HASHTAG_LINE_RE = re.compile(r"^\s*(?:#[^\s#]+\s*)+$")
_TAG_RE = re.compile(
    r"\[(?:사진|이미지|QUOTE|H2|H3|H4|MAP|스티커|표|표지|영상)[^\]]*\]",
    re.IGNORECASE,
)
_PLACEHOLDER_RE = re.compile(r"메모에\s*정보\s*없음|정보\s*없음")
_TODO_RE = re.compile(r"(?<![A-Za-z])(?:TODO|TBD)(?![A-Za-z])", re.IGNORECASE)
_TEMPLATE_LINE_RE = re.compile(
    r"^\s*[-*]\s*\*\*(방문 날짜|날짜|메뉴 이름|가격|주소|영업시간|전화|평점|별점|위치)\*\*\s*:"
)
_RULE_LINE_RE = re.compile(r"^\s*(?:---+|\*\*\*+)\s*$")
_NUMBER_RE = re.compile(r"\d[\d,]*\d|\d")
_RATING_RE = re.compile(r"⭐|별점|평점|\d+\s*점|\d+\s*/\s*5")
_SENTENCE_SPLIT_RE = re.compile(r"[.?!。？！\n]+")
_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x2600, 0x27BF),
    (0x2B00, 0x2BFF),
)


def _compact(text):
    return "".join((text or "").split())


def has_emoji(text):
    for char in text or "":
        code = ord(char)
        for low, high in _EMOJI_RANGES:
            if low <= code <= high:
                return True
    return False


def _emoji_count(text):
    count = 0
    for char in text or "":
        code = ord(char)
        for low, high in _EMOJI_RANGES:
            if low <= code <= high:
                count += 1
                break
    return count


def extract_title(text):
    for line in (text or "").splitlines():
        if _HASHTAG_LINE_RE.match(line):
            continue
        match = _TITLE_LINE_RE.match(line)
        if match:
            return match.group(1).strip()
    return ""


def _body_lines(text):
    lines = []
    for line in (text or "").splitlines():
        if _MD_HEADING_RE.match(line):
            continue
        if _HASHTAG_LINE_RE.match(line):
            continue
        lines.append(line)
    return lines


def _add(errors, seen, code):
    if code not in seen:
        seen.add(code)
        errors.append(code)


def check_draft(
    text,
    *,
    memo="",
    topic="",
    persona=None,
    min_chars=300,
    max_chars=5000,
):
    text = text or ""
    memo = memo or ""
    topic = topic or ""
    source = memo + "\n" + topic
    lines = text.splitlines()
    body_lines = _body_lines(text)

    title = extract_title(text)
    title_chars = len(title)
    joined = " ".join(body_lines)
    chars = len(" ".join(joined.split()))
    paragraphs = 0
    in_block = False
    for line in body_lines:
        if line.strip():
            if not in_block:
                paragraphs += 1
                in_block = True
        else:
            in_block = False
    metrics = {"chars": chars, "title_chars": title_chars, "paragraphs": paragraphs}

    errors = []
    seen = set()
    warnings = []

    if not title:
        _add(errors, seen, "title_missing")
    else:
        if title_chars < 5:
            _add(errors, seen, "title_too_short")
        if title_chars > 50:
            _add(errors, seen, "title_too_long")
        if has_emoji(title):
            _add(errors, seen, "title_emoji")

    for match in _PLACEHOLDER_RE.finditer(text):
        token = " ".join(match.group(0).split())
        _add(errors, seen, "placeholder:" + token)
    for match in _TAG_RE.finditer(text):
        _add(errors, seen, "placeholder:" + match.group(0))
    for match in _TODO_RE.finditer(text):
        _add(errors, seen, "placeholder:" + match.group(0))
    for line in lines:
        if _RULE_LINE_RE.match(line):
            _add(errors, seen, "template_line:" + line.strip())
        if _TEMPLATE_LINE_RE.match(line):
            _add(errors, seen, "template_line:" + line.strip())

    compact_text = _compact(text).lower()
    compact_source = _compact(source).lower()
    for phrase in BANNED_PHRASES:
        needle = _compact(phrase).lower()
        if needle in compact_text and needle not in compact_source:
            _add(errors, seen, "banned_phrase:" + phrase)

    for stem in TASTE_STEMS:
        needle = _compact(stem)
        if needle in compact_text and needle not in compact_source:
            _add(errors, seen, "taste_not_in_memo:" + stem)

    allowed_numbers = set()
    for match in _NUMBER_RE.finditer(source):
        allowed_numbers.add(match.group(0).replace(",", ""))
    for match in _NUMBER_RE.finditer(text):
        token = match.group(0).replace(",", "")
        if token not in allowed_numbers:
            _add(errors, seen, "number_not_in_memo:" + token)

    if not _RATING_RE.search(source):
        if _RATING_RE.search(text):
            _add(errors, seen, "rating_not_in_memo")

    name = ""
    if isinstance(persona, dict):
        name = str(persona.get("name") or "").strip()
    elif isinstance(persona, str):
        name = persona.strip()
    if len(name) >= 2 and name in text and name not in source:
        _add(errors, seen, "persona_name:" + name)

    if chars < min_chars:
        _add(errors, seen, "too_short:%d<%d" % (chars, min_chars))
    if chars > max_chars:
        _add(errors, seen, "too_long:%d>%d" % (chars, max_chars))

    if chars < 1500:
        warnings.append("short_of_goal:%d<1500" % chars)
    if chars > 2500:
        warnings.append("over_goal:%d>2500" % chars)
    if paragraphs < 2:
        warnings.append("one_paragraph")
    if _emoji_count(text) > 12:
        warnings.append("emoji_many")
    if isinstance(persona, dict):
        endings = [
            str(item.get("value") or "")
            for item in persona.get("items", [])
            if isinstance(item, dict) and item.get("category") == "ending"
        ]
        polite = any("~요" in value or "해요체" in value for value in endings)
        if polite:
            body_text = "\n".join(body_lines)
            for sentence in _SENTENCE_SPLIT_RE.split(body_text):
                stripped = sentence.strip()
                if stripped.endswith("다") and not stripped.endswith("니다"):
                    warnings.append("ending_mixed")
                    break

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": metrics,
    }
