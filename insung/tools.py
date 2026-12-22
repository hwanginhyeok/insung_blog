"""Blog draft, comment, and reply generation."""

from insung import InsungError
from insung import llm
from insung import prompts
from insung.persona import prompt_for, validate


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
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip()
    return ""


def _heading(text):
    title = _title_from(text)
    if title:
        return title
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return _clip(stripped, 80)
    return ""


def write_draft(persona, topic, memo="", dry_run=False, base=None, model=None, transport=None):
    persona = validate(persona)
    topic = " ".join((topic or "").split())
    if not topic:
        raise InsungError("주제가 비어 있습니다.")
    memo = (memo or "").strip()
    if dry_run:
        voice = _clip(_first(persona, "voice") or "편한 말투", 80)
        parts = ["# %s" % topic, "", "%s로 적습니다." % voice]
        if memo:
            parts.extend(["", memo])
        parts.extend(["", "%s에 대한 짧은 초안입니다." % topic])
        text = "\n".join(parts)
        title = topic
    else:
        text = llm.chat(
            prompt_for(persona, "write"),
            prompts.write_user(topic, memo),
            base=base,
            model=model,
            transport=transport,
        )
        title = _title_from(text)
    payload = {
        "tool": "write",
        "persona": persona["name"],
        "dry_run": bool(dry_run),
        "text": text.strip(),
    }
    if title:
        payload["title"] = title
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
