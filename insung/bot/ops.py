"""Collect drafts into the queue, decide them, and post approved rows."""

import json
from datetime import timedelta

from insung import InsungError
from insung.bot.queue import Queue, append_ledger, clock, iso, normalize, source_key
from insung.persona import load, read_utf8
from insung.tools import comment_draft, reply_draft

MAX_BATCH = 50
REPLY_BROWSER = "브라우저 답글 게시는 아직 지원하지 않아요. 승인된 답글은 직접 붙여넣어 주세요."
LIMIT_MESSAGE = "한도에 걸려 남은 승인 건은 보류했습니다 (시간당 %d / 하루 %d)."


def open_browser(cdp_url):
    from insung.bot.naver import BrowserPoster

    return BrowserPoster(cdp_url)


def _text(entry, key):
    if key not in entry or entry[key] is None:
        return ""
    value = entry[key]
    if not isinstance(value, str):
        raise InsungError("항목 형식이 잘못되었습니다.")
    return value.strip()


def _load_entries(path):
    try:
        data = json.loads(read_utf8(path, kind="목록"))
    except json.JSONDecodeError:
        raise InsungError("목록 JSON이 아닙니다.")
    if isinstance(data, dict) and isinstance(data.get("posts"), list):
        data = data["posts"]
    if not isinstance(data, list):
        raise InsungError("목록은 배열이어야 합니다.")
    if len(data) > MAX_BATCH:
        raise InsungError("한 번에 50건까지입니다.")
    return data


def _prepare(kind, entry):
    if not isinstance(entry, dict):
        raise InsungError("항목 형식이 잘못되었습니다.")
    url = _text(entry, "url")
    if kind == "comment":
        body = _text(entry, "body")
        if not normalize(body):
            raise InsungError("글이 비어 있습니다.")
        return {"url": url, "title": normalize(_text(entry, "title")), "text": body}
    comment = _text(entry, "comment")
    if not normalize(comment):
        raise InsungError("댓글이 비어 있습니다.")
    return {"url": url, "title": normalize(_text(entry, "author")), "text": comment}


def collect_items(persona_path, posts_path, kind="comment", dry_run=False, state=None, now=None):
    if kind not in ("comment", "reply"):
        raise InsungError("알 수 없는 종류입니다: %s (comment 또는 reply)" % kind)
    entries = _load_entries(posts_path)
    prepared = [_prepare(kind, entry) for entry in entries]
    if not prepared:
        return {"kind": kind, "created": [], "duplicates": 0, "total": 0}
    persona = load(persona_path)
    seen = {row["source_key"] for row in Queue(state).list_items("all")}
    fresh = []
    duplicates = 0
    for item in prepared:
        key = source_key(kind, item["url"], item["text"])
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        fresh.append((key, item))
    drafted = []
    stamp = iso(clock(now))
    for key, item in fresh:
        if kind == "comment":
            payload = comment_draft(
                persona, item["text"], title=item["title"], dry_run=dry_run
            )
            title = payload.get("title") or item["title"]
        else:
            payload = reply_draft(persona, item["text"], dry_run=dry_run)
            title = item["title"]
        text = (payload.get("text") or "").strip()
        if not text:
            raise InsungError("초안이 비어 있습니다.")
        drafted.append(
            {
                "kind": kind,
                "source_key": key,
                "target_url": item["url"],
                "target_title": title,
                "target_text": item["text"],
                "draft": text,
                "persona": persona["name"],
                "dry_run": bool(dry_run),
                "created_at": stamp,
            }
        )
    saved = Queue(state).add_many(drafted)
    created = []
    for item, row in zip(drafted, saved):
        if not row["created"]:
            duplicates += 1
            continue
        created.append(
            {"id": row["id"], "target_title": item["target_title"], "draft": item["draft"]}
        )
    return {"kind": kind, "created": created, "duplicates": duplicates, "total": len(prepared)}


def list_items(state, status="open"):
    return Queue(state).list_items(status)


def status_counts(state):
    return Queue(state).counts()


def decide_items(state, ids, new_status, now=None):
    return Queue(state).decide(ids, new_status, clock(now))


def _nonneg(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise InsungError("%s 한도가 잘못되었습니다." % label)
    return value


def _fail_message(exc):
    if isinstance(exc, InsungError):
        return str(exc)
    text = normalize(str(exc))
    if not text:
        return "게시에 실패했습니다."
    return "게시에 실패했습니다: %s" % text[:200]


def _attempt(queue, row, adapter, poster, stamp):
    item_id = row["id"]
    if adapter == "mock":
        queue.mark(item_id, "posted", stamp, "mock:posted")
        append_ledger(
            queue.directory,
            {
                "at": stamp,
                "id": item_id,
                "kind": row["kind"],
                "target_url": row["target_url"],
                "draft": row["draft"],
                "adapter": "mock",
            },
        )
        return "posted", "mock:posted"
    if row["kind"] == "reply":
        queue.mark(item_id, "failed", stamp, REPLY_BROWSER)
        return "failed", REPLY_BROWSER
    try:
        ok = poster.post_comment(row["target_url"], row["draft"])
        if not ok:
            raise InsungError("댓글을 게시하지 못했습니다.")
    except Exception as exc:
        message = _fail_message(exc)
        queue.mark(item_id, "failed", stamp, message)
        return "failed", message
    queue.mark(item_id, "posted", stamp, "browser:posted")
    append_ledger(
        queue.directory,
        {
            "at": stamp,
            "id": item_id,
            "kind": row["kind"],
            "target_url": row["target_url"],
            "draft": row["draft"],
            "adapter": "browser",
        },
    )
    return "posted", "browser:posted"


def post_items(
    state,
    adapter,
    limit=None,
    dry_run=False,
    per_hour=5,
    per_day=10,
    cdp_url="http://127.0.0.1:9222",
    now=None,
    poster=None,
):
    if adapter not in ("mock", "browser"):
        raise InsungError("어댑터는 mock 또는 browser 입니다.")
    per_hour = _nonneg(per_hour, "시간당")
    per_day = _nonneg(per_day, "하루")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        raise InsungError("개수 한도는 1 이상이어야 합니다.")
    moment = clock(now)
    stamp = iso(moment)
    queue = Queue(state)
    selected = queue.approved_items()
    if limit is not None:
        selected = selected[:limit]
    hour_count = queue.count_posted_since(iso(moment - timedelta(hours=1)))
    day_count = queue.count_posted_since(iso(moment - timedelta(hours=24)))
    detail = []
    skipped_limit = 0
    poster_owned = False
    connected = poster is not None
    try:
        for index, row in enumerate(selected):
            if hour_count >= per_hour or day_count >= per_day:
                skipped_limit = len(selected) - index
                break
            if dry_run:
                detail.append(
                    {
                        "id": row["id"],
                        "kind": row["kind"],
                        "target_url": row["target_url"],
                        "status": "approved",
                        "result": "dry-run",
                    }
                )
                hour_count += 1
                day_count += 1
                continue
            if adapter == "browser" and not connected:
                poster = open_browser(cdp_url)
                poster_owned = True
                connected = True
            status, result = _attempt(queue, row, adapter, poster, stamp)
            detail.append(
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "target_url": row["target_url"],
                    "status": status,
                    "result": result,
                }
            )
            if status == "posted":
                hour_count += 1
                day_count += 1
    finally:
        if poster_owned and poster is not None:
            close = getattr(poster, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:
                    pass
    limit_message = LIMIT_MESSAGE % (per_hour, per_day) if skipped_limit else ""
    return {
        "posted": sum(1 for item in detail if item["status"] == "posted"),
        "failed": sum(1 for item in detail if item["status"] == "failed"),
        "skipped_limit": skipped_limit,
        "dry_run": bool(dry_run),
        "items": [
            {"id": item["id"], "status": item["status"], "result": item["result"]}
            for item in detail
        ],
        "detail": detail,
        "limit_message": limit_message,
    }
