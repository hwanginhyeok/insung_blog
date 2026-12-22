---
name: insung
description: Draft Korean blog posts, comments, and replies from a local persona file. Use when the user wants an insung persona, a blog draft, a comment, or a reply.
---

# insung

Local CLI for a persona JSON file and Korean drafts. Run it from the repo root with `python3 -m insung`, or as `insung` after install. Do not post or comment on a live site. The CLI only prints a draft.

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
