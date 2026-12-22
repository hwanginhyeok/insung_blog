# Security

insung is a local command-line tool. It has no account and no server of its own.

- Do not commit API keys, `.env` files, or persona files made from private writing.
- The program reads `INSUNG_API_KEY` from the environment and does not store it. Error text does not include the key.
- Files this program writes are mode `0600` when the system allows it.
- Report a vulnerability privately to the maintainer of `hwanginhyeok/insung` (GitHub private security advisory). Do not put exploit details in a public issue.
- Source text you pass to `persona learn` stays in the files you choose, plus the persona JSON you save. A real model call sends that text to the API base you configured.
- The bot queue is a local SQLite file and an append-only `ledger.jsonl` under the state directory. Nothing is approved or posted unless a person runs `bot approve` and `bot post`.
- `--adapter browser` is experimental and was not verified against a live Naver page in this release. It only attaches to a Chrome the user already started with remote debugging, and only after the user has logged in to Naver in that window. It does not launch a profile, read passwords, or save cookies or screenshots.
- Use it on your own account. Review Naver's terms before posting. Keep the hourly and daily limits modest. The browser adapter cannot post replies; paste those yourself.
