---
name: insung
description: Draft Korean blog posts, comments, and replies from a local persona file, check drafts, and queue bot drafts for a person to approve. Use when the user wants an insung persona, a blog draft, a draft check, a comment, a reply, or the approval queue.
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
python3 -m insung write --persona persona.json --topic "주제" --memo-file memo.md
python3 -m insung check --text draft.md --memo-file memo.md --topic "주제" --persona persona.json
python3 -m insung check --text draft.md --memo "사실만" --json
python3 -m insung comment --persona persona.json --post post.md --dry-run --json
python3 -m insung reply --persona persona.json --comment "방문 댓글" --dry-run --json
```

`persona export persona.json` prints the writing system prompt.

## Write contract (v0.2)

v0.2.1 adds banned opinion stems (`괜찮`) and situation/soft-recommendation phrases (`추천`, `데이트`, `커플`, `가족`, `한 번쯤`, `좋을 것 같`, `참고하면` etc.) unless they appear in the memo/topic. Hashtags are optional; if used, 3-8 tags only from memo/topic words, never invented situation tags (데이트/커플/가족/모임) or evaluation tags (맛집/인생/최고/가성비). Goal and ranges are unchanged.

v0.2.2 adds banned review/evaluation phrases (`만족`, `알차`, `즐거웠`) and meta preview phrases (`남겨둘게`, `적어둘게`) unless they appear in the memo/topic. The writing prompt also forbids meta preview sentences such as "가게 정보를 남겨둘게요/적어둘게요".

The writing prompt and deterministic check share one contract:

- Markdown; first line `# 제목`, then body paragraphs separated by blank lines. Optional `##` headings only when the memo really has separate blocks.
- No `[사진]`, `[QUOTE]`, `[H2]`, `[MAP]`, tables/tag lists, horizontal rules (`---`), template attribute bullets (`- **가격**: ...`), or placeholders (`(메모에 정보 없음)`, `TODO`, `TBD`). Missing memo facts are omitted silently.
- Topic and memo are the only source of facts, numbers, dates, names, menu items, taste, texture, temperature, portion, verdict, recommendation, rating, atmosphere, companion, weather, or events. No invented taste stems, ratings (`별점`, `⭐`, `N점`, `N/5`), or hype/banned phrases unless the memo or topic contains them. Raw operator markers in the memo stay as written.
- Title is 5-50 characters, no emoji, no clickbait or claims absent from the memo/topic.
- Goal is 1,500-2,500 body characters when the memo carries it; a thin memo gets a shorter honest post, never padding, repeated lines, or filler. The default check range is 100-5,000.
- Persona is STYLE ONLY (voice, rhythm, emoji frequency, ending, forbidden items, custom tone). Never copy persona examples or opinions as content and never write the persona name. For `write`, `structure`, `ending`, and `custom` items naming layout tags (`[사진]`, HTML tags, 사진/QUOTE/H2/MAP/스티커/표지/인용구/소제목) or rating templates (별점/평점/만점/점수/⭐/N점/N/5) are dropped; `structure` and `custom` items containing a taste stem (식감/쫄깃/바삭 etc.) are also dropped. Other voice, emoji, normal ending, forbidden, and custom items stay. `formatting` is excluded for write. Comment and reply prompts are unchanged.

`write` flags: `--memo-file PATH` (UTF-8, mutually exclusive with `--memo`), `--min-chars N` (default 100), `--max-chars N` (default 5000), `--retries N` (default 1, 0-3), `--provider-base`, `--model`, `--temperature` (per-call overrides). On check errors `write` retries with the same system prompt plus the memo and a revision block naming each error, for at most `1 + retries` calls. If errors remain it exits 2 with `초안 검사 실패: ...` on stderr and writes nothing to `--out`.

`check` accepts `--text FILE`, `--memo TEXT` or `--memo-file FILE` (or neither), `--topic TEXT`, `--persona FILE`, `--min-chars N`, `--max-chars N`, `--json`. Exit 0 means ok, 1 means check errors, 2 means bad input or files. Human output prints `통과` or one `오류:`/`경고:` line each plus metrics. `--json` prints `{"ok","errors","warnings","metrics"}`.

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
{"tool":"write","persona":"샘플 페르소나","dry_run":false,"text":"...","title":"...","check":{"ok":true,"errors":[],"warnings":["short_of_goal:1200<1500"],"metrics":{"chars":1200,"title_chars":9,"paragraphs":4}}}
```

`check.metrics` has `chars` (body prose excluding title line, heading lines, and hashtag-only lines, spaces included), `title_chars`, and `paragraphs`. Error names include `title_missing`, `title_too_short`, `title_too_long`, `title_emoji`, `placeholder:<token>`, `template_line:<line>`, `banned_phrase:<phrase>`, `taste_not_in_memo:<stem>`, `number_not_in_memo:<number>`, `rating_not_in_memo`, `persona_name:<name>`, `too_short:<chars<min>`, `too_long:<chars>max`. Warnings are `short_of_goal`, `over_goal`, `one_paragraph`, `emoji_many`, `ending_mixed`, and `dry_run` on dry-run.

Dry-run still prints `# topic`, the persona voice line, the memo, and a stub line; its `check` has `ok: true`, no errors, `warnings: ["dry_run"]`, and computed metrics. Human mode prints `검사 경고: <warning>` lines to stderr.

`title` is omitted when there is none. Exit 0 on success. Exit 2 on a bad persona, a bad path, a missing file, invalid limits/retries, or a model/check failure. The error is one Korean line on stderr, with no traceback.

## Real model

Set `INSUNG_API_KEY` and `INSUNG_MODEL`. Optional: `INSUNG_API_BASE` (default `https://openrouter.ai/api/v1`), `INSUNG_TEMPERATURE`, `INSUNG_TIMEOUT`.

Ollama: `INSUNG_API_BASE=http://127.0.0.1:11434/v1` and `INSUNG_MODEL` set. The key may be omitted on loopback.

`persona learn` accepts `--provider-base` and `--model` for that call only. `write` accepts `--provider-base`, `--model`, and `--temperature` per call; `comment` and `reply` use the environment.
