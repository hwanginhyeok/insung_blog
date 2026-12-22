"""CLI for persona files and blog draft tools."""

import argparse
import json
import sys

from insung import InsungError, __version__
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


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(
            "사용법: python3 -m insung <명령> ...  (persona, write, comment, reply)",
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
    payload = write_draft(load(args.persona), args.topic, args.memo or "", dry_run=args.dry_run)
    return _emit(payload, args.json, args.out)


def cmd_comment(args):
    post = read_utf8(args.post, kind="글")
    payload = comment_draft(load(args.persona), post, title=args.title or "", dry_run=args.dry_run)
    return _emit(payload, args.json, args.out)


def cmd_reply(args):
    payload = reply_draft(load(args.persona), args.comment, dry_run=args.dry_run)
    return _emit(payload, args.json, args.out)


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
    write.add_argument("--memo", default="")
    write.add_argument("--out")
    write.add_argument("--dry-run", action="store_true")
    write.add_argument("--json", action="store_true")
    write.set_defaults(func=cmd_write)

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
