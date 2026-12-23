"""CLI for persona files and blog draft tools."""

import argparse
import json
import sys

from insung import InsungError, __version__
from insung.bot.ops import collect_items, decide_items, list_items, post_items, status_counts
from insung.bot.queue import resolve_state
from insung.persona import (
    SAMPLE,
    atomic_write_text,
    dumps,
    format_show,
    learn_persona,
    load,
    prompt_for,
    read_utf8,
)
from insung.tools import comment_draft, reply_draft, write_draft
from insung.write_check import check_draft


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(
            "사용법: python3 -m insung <명령> ...  (persona, write, check, comment, reply, bot)",
            file=sys.stderr,
        )
        print("인자가 잘못되었습니다: %s" % message, file=sys.stderr)
        raise SystemExit(2)


def _utf8_stdio():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except Exception:
            pass


def _emit(payload, as_json, out_path):
    if as_json:
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    else:
        text = payload["text"]
        if not text.endswith("\n"):
            text += "\n"
        if payload.get("dry_run"):
            print("dry-run: 네트워크 호출 없이 만든 예시입니다.", file=sys.stderr)
    if out_path:
        atomic_write_text(out_path, text)
        return 0
    sys.stdout.write(text)
    return 0


def cmd_show(args):
    persona = load(args.file)
    if args.json:
        sys.stdout.write(dumps(persona))
    else:
        sys.stdout.write(format_show(persona))
    return 0


def cmd_export(args):
    text = prompt_for(load(args.file), "write")
    if not text.endswith("\n"):
        text += "\n"
    if args.out:
        atomic_write_text(args.out, text)
        print("저장했습니다: %s" % args.out)
    else:
        sys.stdout.write(text)
    return 0


def cmd_sample(args):
    atomic_write_text(args.out, dumps(SAMPLE))
    print("저장했습니다: %s" % args.out)
    return 0


def cmd_learn(args):
    data = learn_persona(
        args.sources,
        name=args.name,
        dry_run=args.dry_run,
        base=args.provider_base,
        model=args.model,
    )
    text = dumps(data)
    if args.out:
        atomic_write_text(args.out, text)
        print("저장했습니다: %s" % args.out)
    else:
        sys.stdout.write(text)
    return 0


def cmd_write(args):
    memo = args.memo or ""
    if args.memo_file:
        memo = read_utf8(args.memo_file, kind="메모")
    payload = write_draft(
        load(args.persona),
        args.topic,
        memo,
        dry_run=args.dry_run,
        base=args.provider_base,
        model=args.model,
        temperature=args.temperature,
        min_chars=args.min_chars,
        max_chars=args.max_chars,
        retries=args.retries,
    )
    if not args.json:
        for warning in payload.get("check", {}).get("warnings", []):
            if warning != "dry_run":
                print("검사 경고: %s" % warning, file=sys.stderr)
    return _emit(payload, args.json, args.out)


def cmd_check(args):
    if args.min_chars < 1:
        raise InsungError("min_chars는 1 이상의 정수여야 합니다.")
    if args.max_chars < args.min_chars:
        raise InsungError("max_chars는 min_chars 이상의 정수여야 합니다.")
    text = read_utf8(args.text, kind="글")
    memo = args.memo or ""
    if args.memo_file:
        memo = read_utf8(args.memo_file, kind="메모")
    persona = load(args.persona) if args.persona else None
    result = check_draft(
        text,
        memo=memo,
        topic=args.topic or "",
        persona=persona,
        min_chars=args.min_chars,
        max_chars=args.max_chars,
    )
    if args.json:
        _json_line(result)
    else:
        print("통과" if result["ok"] else "검사 실패")
        for error in result["errors"]:
            print("오류: %s" % error)
        for warning in result["warnings"]:
            print("경고: %s" % warning)
        metrics = result["metrics"]
        print(
            "본문 %d자 · 제목 %d자 · 문단 %d개"
            % (metrics["chars"], metrics["title_chars"], metrics["paragraphs"])
        )
    return 0 if result["ok"] else 1


def cmd_comment(args):
    post = read_utf8(args.post, kind="글")
    payload = comment_draft(load(args.persona), post, title=args.title or "", dry_run=args.dry_run)
    return _emit(payload, args.json, args.out)


def cmd_reply(args):
    payload = reply_draft(load(args.persona), args.comment, dry_run=args.dry_run)
    return _emit(payload, args.json, args.out)


def _json_line(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")


def _snippet(text):
    flat = " ".join((text or "").split())
    if len(flat) <= 40:
        return flat
    return flat[:40] + "…"


def _state(args):
    return resolve_state(args.state)


def cmd_bot_collect(args):
    result = collect_items(
        args.persona,
        args.posts,
        kind=args.kind,
        dry_run=args.dry_run,
        state=_state(args),
    )
    if args.json:
        _json_line(
            {
                "kind": result["kind"],
                "created": result["created"],
                "duplicates": result["duplicates"],
                "total": result["total"],
            }
        )
        return 0
    if args.dry_run:
        print("dry-run: 네트워크 호출 없이 만든 예시입니다.", file=sys.stderr)
    print(
        "새 초안 %d건 저장 · 중복 %d건 건너뜀 · %s"
        % (len(result["created"]), result["duplicates"], _state(args))
    )
    return 0


def cmd_bot_list(args):
    rows = list_items(_state(args), args.status)
    if args.json:
        _json_line(rows)
        return 0
    for row in rows:
        title = row["target_title"] or "제목 없음"
        print(
            "#%s [%s] %s · %s · %s"
            % (row["id"], row["status"], row["kind"], title, _snippet(row["draft"]))
        )
    return 0


def _cmd_bot_decide(args, new_status, verb):
    result = decide_items(_state(args), args.ids, new_status)
    if new_status == "approved":
        for item_id in result["skipped"]:
            print("#%s 이미 승인되어 건너뜁니다." % item_id)
    print("%s %d건 · 건너뜀 %d건" % (verb, len(result["updated"]), len(result["skipped"])))
    return 0


def cmd_bot_approve(args):
    return _cmd_bot_decide(args, "approved", "승인")


def cmd_bot_reject(args):
    return _cmd_bot_decide(args, "rejected", "거절")


def cmd_bot_post(args):
    result = post_items(
        _state(args),
        args.adapter,
        limit=args.limit,
        dry_run=args.dry_run,
        per_hour=args.per_hour,
        per_day=args.per_day,
        cdp_url=args.cdp_url,
    )
    if args.json:
        _json_line(
            {
                "posted": result["posted"],
                "failed": result["failed"],
                "skipped_limit": result["skipped_limit"],
                "dry_run": result["dry_run"],
                "items": result["items"],
            }
        )
    else:
        if result["dry_run"]:
            print("dry-run: 대기열은 바꾸지 않았습니다.", file=sys.stderr)
        for item in result["detail"]:
            print("#%s %s → %s" % (item["id"], item["kind"], item["target_url"]))
        if result["limit_message"]:
            print(result["limit_message"])
        if not result["dry_run"]:
            print("게시 %d건 · 실패 %d건" % (result["posted"], result["failed"]))
    if result["limit_message"] and args.json:
        print(result["limit_message"], file=sys.stderr)
    for item in result["detail"]:
        if item["status"] == "failed":
            print(item["result"], file=sys.stderr)
    return 0


def cmd_bot_status(args):
    data = status_counts(_state(args))
    if args.json:
        _json_line(data)
        return 0
    print(
        "대기 %d건 (제안 %d · 승인 %d · 거절 %d · 게시 %d · 실패 %d · 건너뜀 %d)"
        % (
            data["queued"],
            data["proposed"],
            data["approved"],
            data["rejected"],
            data["posted"],
            data["failed"],
            data["skipped"],
        )
    )
    return 0


def build_parser():
    parser = Parser(
        prog="insung",
        description="인성이 — 로컬 페르소나로 글·댓글·답글 초안을 만듭니다.",
    )
    parser.add_argument("--version", action="version", version="insung %s" % __version__)
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)

    persona = sub.add_parser("persona", help="페르소나 만들기와 보기")
    psub = persona.add_subparsers(dest="persona_command", required=True, parser_class=Parser)

    show = psub.add_parser("show", help="페르소나 요약")
    show.add_argument("file")
    show.add_argument("--json", action="store_true", help="JSON으로 출력")
    show.set_defaults(func=cmd_show)

    export = psub.add_parser("export", help="글쓰기 시스템 프롬프트")
    export.add_argument("file")
    export.add_argument("--out", help="저장 경로")
    export.set_defaults(func=cmd_export)

    sample = psub.add_parser("sample", help="샘플 페르소나 저장")
    sample.add_argument("--out", required=True, help="저장 경로")
    sample.set_defaults(func=cmd_sample)

    learn = psub.add_parser("learn", help="글에서 페르소나 만들기")
    learn.add_argument("--from", dest="sources", nargs="+", required=True, help="글 파일 1~20개")
    learn.add_argument("--name", help="페르소나 이름")
    learn.add_argument("--provider-base", help="OpenAI 호환 API 루트")
    learn.add_argument("--model", help="모델 이름")
    learn.add_argument("--out", help="저장 경로")
    learn.add_argument("--dry-run", action="store_true", help="네트워크 없이 예시 페르소나")
    learn.set_defaults(func=cmd_learn)

    write = sub.add_parser("write", help="글 초안")
    write.add_argument("--persona", required=True)
    write.add_argument("--topic", required=True)
    memo_group = write.add_mutually_exclusive_group()
    memo_group.add_argument("--memo", default="")
    memo_group.add_argument("--memo-file", help="메모 파일 경로 (UTF-8)")
    write.add_argument("--min-chars", type=int, default=100)
    write.add_argument("--max-chars", type=int, default=5000)
    write.add_argument("--retries", type=int, default=1)
    write.add_argument("--provider-base", help="이 호출에만 쓸 OpenAI 호환 API 루트")
    write.add_argument("--model", help="이 호출에만 쓸 모델 이름")
    write.add_argument("--temperature", type=float, help="이 호출에만 쓸 temperature")
    write.add_argument("--out")
    write.add_argument("--dry-run", action="store_true")
    write.add_argument("--json", action="store_true")
    write.set_defaults(func=cmd_write)

    check = sub.add_parser("check", help="초안 검사")
    check.add_argument("--text", required=True, help="검사할 글 파일")
    check_memo = check.add_mutually_exclusive_group()
    check_memo.add_argument("--memo", default="")
    check_memo.add_argument("--memo-file", help="메모 파일 경로 (UTF-8)")
    check.add_argument("--topic", default="")
    check.add_argument("--persona", help="페르소나 JSON 파일")
    check.add_argument("--min-chars", type=int, default=100)
    check.add_argument("--max-chars", type=int, default=5000)
    check.add_argument("--json", action="store_true")
    check.set_defaults(func=cmd_check)

    comment = sub.add_parser("comment", help="댓글 초안")
    comment.add_argument("--persona", required=True)
    comment.add_argument("--post", required=True)
    comment.add_argument("--title", default="")
    comment.add_argument("--out")
    comment.add_argument("--dry-run", action="store_true")
    comment.add_argument("--json", action="store_true")
    comment.set_defaults(func=cmd_comment)

    reply = sub.add_parser("reply", help="답글 초안")
    reply.add_argument("--persona", required=True)
    reply.add_argument("--comment", required=True)
    reply.add_argument("--out")
    reply.add_argument("--dry-run", action="store_true")
    reply.add_argument("--json", action="store_true")
    reply.set_defaults(func=cmd_reply)

    bot = sub.add_parser("bot", help="승인 대기열")
    bot_sub = bot.add_subparsers(dest="bot_command", required=True, parser_class=Parser)

    def add_state(parser):
        parser.add_argument("--state", help="상태 디렉터리")

    collect = bot_sub.add_parser("collect", help="초안을 대기열에 넣기")
    collect.add_argument("--persona", required=True, help="페르소나 JSON")
    collect.add_argument("--posts", required=True, help="글 또는 댓글 목록 JSON")
    collect.add_argument("--kind", default="comment", help="comment 또는 reply")
    collect.add_argument("--dry-run", action="store_true", help="네트워크 없이 예시 초안")
    add_state(collect)
    collect.add_argument("--json", action="store_true", help="JSON으로 출력")
    collect.set_defaults(func=cmd_bot_collect)

    listing = bot_sub.add_parser("list", help="대기열 보기")
    listing.add_argument(
        "--status",
        default="open",
        help="proposed, approved, rejected, posted, failed, skipped, open, all",
    )
    add_state(listing)
    listing.add_argument("--json", action="store_true", help="JSON으로 출력")
    listing.set_defaults(func=cmd_bot_list)

    approve = bot_sub.add_parser("approve", help="제안 항목 승인")
    approve.add_argument("ids", nargs="+", type=int, help="항목 번호")
    add_state(approve)
    approve.set_defaults(func=cmd_bot_approve)

    reject = bot_sub.add_parser("reject", help="제안 항목 거절")
    reject.add_argument("ids", nargs="+", type=int, help="항목 번호")
    add_state(reject)
    reject.set_defaults(func=cmd_bot_reject)

    post = bot_sub.add_parser("post", help="승인한 항목 게시")
    post.add_argument("--adapter", required=True, help="mock 또는 browser")
    post.add_argument("--limit", type=int, help="이번에 볼 최대 건수")
    add_state(post)
    post.add_argument("--dry-run", action="store_true", help="대기열을 바꾸지 않고 예정만 출력")
    post.add_argument("--per-hour", type=int, default=5, help="시간당 게시 상한")
    post.add_argument("--per-day", type=int, default=10, help="하루 게시 상한")
    post.add_argument(
        "--cdp-url",
        default="http://127.0.0.1:9222",
        help="이미 실행 중인 크롬 CDP 주소",
    )
    post.add_argument("--json", action="store_true", help="JSON으로 출력")
    post.set_defaults(func=cmd_bot_post)

    status = bot_sub.add_parser("status", help="상태별 개수")
    add_state(status)
    status.add_argument("--json", action="store_true", help="JSON으로 출력")
    status.set_defaults(func=cmd_bot_status)
    return parser


def main(argv=None):
    _utf8_stdio()
    parser = build_parser()
    try:
        args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 2
    try:
        return int(args.func(args))
    except InsungError as exc:
        print(str(exc), file=sys.stderr)
        return 2
