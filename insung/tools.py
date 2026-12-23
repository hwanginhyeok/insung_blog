"""Blog draft, comment, and reply generation."""

from insung import InsungError
from insung import llm
from insung import prompts
from insung.persona import prompt_for, validate
from insung.write_check import check_draft, extract_title


def _first(persona, category):
    for item in persona["items"]:
        if item["category"] == category:
            return item["value"]
    return ""


def _clip(text, limit):
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[:limit]


def _title_from(text):
    return extract_title(text)


def _heading(text):
    title = _title_from(text)
    if title:
        return title
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return _clip(stripped, 80)
    return ""


def _check_limits(min_chars, max_chars, retries):
    if isinstance(min_chars, bool) or not isinstance(min_chars, int) or min_chars < 1:
        raise InsungError("min_chars는 1 이상의 정수여야 합니다.")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < min_chars:
        raise InsungError("max_chars는 min_chars 이상의 정수여야 합니다.")
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0 or retries > 3:
        raise InsungError("retries는 0에서 3 사이의 정수여야 합니다.")


def write_draft(
    persona,
    topic,
    memo="",
    *,
    dry_run=False,
    base=None,
    model=None,
    temperature=None,
    min_chars=100,
    max_chars=5000,
    retries=1,
    transport=None,
):
    persona = validate(persona)
    topic = " ".join((topic or "").split())
    if not topic:
        raise InsungError("주제가 비어 있습니다.")
    memo = (memo or "").strip()
    _check_limits(min_chars, max_chars, retries)
    if dry_run:
        voice = _clip(_first(persona, "voice") or "편한 말투", 80)
        parts = ["# %s" % topic, "", "%s로 적습니다." % voice]
        if memo:
            parts.extend(["", memo])
        parts.extend(["", "%s에 대한 짧은 초안입니다." % topic])
        text = "\n".join(parts)
        title = topic
        metrics = check_draft(
            text,
            memo=memo,
            topic=topic,
            persona=persona,
            min_chars=min_chars,
            max_chars=max_chars,
        )["metrics"]
        check = {
            "ok": True,
            "errors": [],
            "warnings": ["dry_run"],
            "metrics": metrics,
        }
    else:
        system = prompt_for(persona, "write")
        user = prompts.write_user(topic, memo)
        text = ""
        title = ""
        result = None
        for attempt in range(1 + retries):
            text = llm.chat(
                system,
                user,
                base=base,
                model=model,
                temperature=temperature,
                transport=transport,
            )
            title = extract_title(text)
            result = check_draft(
                text,
                memo=memo,
                topic=topic,
                persona=persona,
                min_chars=min_chars,
                max_chars=max_chars,
            )
            if result["ok"]:
                break
            if attempt < retries:
                user = prompts.write_revision_user(topic, memo, result["errors"])
        if not result["ok"]:
            raise InsungError("초안 검사 실패: " + "; ".join(result["errors"]))
        check = result
    payload = {
        "tool": "write",
        "persona": persona["name"],
        "dry_run": bool(dry_run),
        "text": text.strip(),
    }
    if title:
        payload["title"] = title
    payload["check"] = check
    return payload


def comment_draft(persona, post_text, title="", dry_run=False, base=None, model=None, transport=None):
    persona = validate(persona)
    if not (post_text or "").strip():
        raise InsungError("글이 비어 있습니다.")
    title = " ".join((title or "").split()) or _heading(post_text)
    if dry_run:
        voice = _clip(_first(persona, "voice") or "편한 말투", 40)
        subject = title or "이 글"
        text = "%s 잘 읽었습니다. %s로 짧게 남깁니다." % (subject, voice)
    else:
        text = llm.chat(
            prompt_for(persona, "comment"),
            prompts.comment_user(title, post_text),
            base=base,
            model=model,
            transport=transport,
        )
    payload = {
        "tool": "comment",
        "persona": persona["name"],
        "dry_run": bool(dry_run),
        "text": text.strip(),
    }
    if title:
        payload["title"] = title
    return payload


def reply_draft(persona, comment, dry_run=False, base=None, model=None, transport=None):
    persona = validate(persona)
    comment = (comment or "").strip()
    if not comment:
        raise InsungError("댓글이 비어 있습니다.")
    if dry_run:
        snippet = _clip(comment, 40)
        text = "「%s」 감사합니다. 따뜻하게 읽어 주셔서 기분이 좋습니다." % snippet
    else:
        text = llm.chat(
            prompt_for(persona, "reply"),
            prompts.reply_user(comment),
            base=base,
            model=model,
            transport=transport,
        )
    return {
        "tool": "reply",
        "persona": persona["name"],
        "dry_run": bool(dry_run),
        "text": text.strip(),
    }
