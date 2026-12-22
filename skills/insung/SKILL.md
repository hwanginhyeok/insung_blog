---
name: insung
description: Draft Korean blog posts, comments, and replies from a local persona file, and queue bot drafts for a person to approve. Use when the user wants an insung persona, a blog draft, a comment, a reply, or the approval queue.
---

# insung

Local CLI for a persona JSON file and Korean drafts. Run it from the repo root with `python3 -m insung`, or as `insung` after install. Draft commands only print text. Do not post to a live site unless the user explicitly approves `bot approve` and `bot post`.

Use `--dry-run` until a real model call is asked for. Dry-run does not open a connection and does not read `INSUNG_API_KEY`.

## Commands

```bash
python3 -m insung persona sample --out persona.json
python3 -m insung persona show persona.json
python3 -m insung persona learn --from notes.md --name "이름" --out persona.json --dry-run
python3 -m insung write --persona persona.json --topic "주제" --memo "사실만" --dry-run --json
python3 -m insung comment --persona persona.json --post post.md --dry-run --json
python3 -m insung reply --persona persona.json --comment "방문 댓글" --dry-run --json
```

`persona export persona.json` prints the writing system prompt.

## Bot queue

A person reviews every draft. You may `bot collect`, `bot list`, and `bot status`, and you may pass `--dry-run`. Do not run `bot approve` or `bot post` unless the user explicitly approves that exact action in the conversation. Never post to a live site on your own. Demonstrate posting with `--adapter mock`. `--adapter browser` needs the user to start their own Chrome with `--remote-debugging-port=9222` and to log in to Naver there. Do not type a password. Do not approve a batch the user has not looked at.

```bash
python3 -m insung bot collect --persona persona.json --posts examples/sample-posts.json --dry-run --state state
python3 -m insung bot list --state state
python3 -m insung bot status --state state --json
```

Browser reply posting is not implemented. Approved replies are pasted by the user. Mock records both comments and replies.

## JSON

`--json` prints one object and nothing else on stdout:

```json
{"tool":"comment","persona":"샘플 페르소나","dry_run":true,"text":"...","title":"..."}
```

`title` is omitted when there is none. Exit 0 on success. Exit 2 on a bad persona, a bad path, a missing file, or a model error. The error is one Korean line on stderr, with no traceback.

## Real model

Set `INSUNG_API_KEY` and `INSUNG_MODEL`. Optional: `INSUNG_API_BASE` (default `https://openrouter.ai/api/v1`), `INSUNG_TEMPERATURE`, `INSUNG_TIMEOUT`.

Ollama: `INSUNG_API_BASE=http://127.0.0.1:11434/v1` and `INSUNG_MODEL` set. The key may be omitted on loopback.

`persona learn` accepts `--provider-base` and `--model` for that call only. `write`, `comment`, and `reply` use the environment.
