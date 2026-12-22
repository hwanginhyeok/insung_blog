# insung (인성이)

내 글에서 페르소나를 만들고, 그 말투로 블로그 글·댓글·답글 초안을 만드는 로컬 오픈소스 도구입니다.

Local, open-source persona toolkit for Korean blog drafts. No server and no account.

Python 3.9+ 표준 라이브러리만 씁니다. 따로 설치하지 않아도 저장소 루트에서 `python3 -m insung`으로 실행됩니다.

## 빠른 시작 (키 없이)

저장소 루트에서 실행합니다.

```bash
python3 -m insung persona sample --out persona.json
python3 -m insung write --persona persona.json --topic "주말 서울 카페" --dry-run
python3 -m insung comment --persona persona.json --post examples/sample-post.md --dry-run
python3 -m insung reply --persona persona.json --comment "글 잘 읽었습니다" --dry-run
```

`--dry-run`은 네트워크를 부르지 않습니다. 초안은 깔끔한 텍스트이고, 예시라는 안내는 stderr에 한 줄 나갑니다. `--json`은 에이전트용 객체 한 개를 출력합니다.

## 내 글로 페르소나 만들기

글 파일 1~20개(UTF-8)를 넣습니다. 합친 본문은 12,000자에서 잘립니다.

```bash
python3 -m insung persona learn --from a.md b.md --name "내 페르소나" --out persona.json --dry-run
```

실제 모델로 뽑으려면 아래 환경 변수를 둔 뒤 `--dry-run`을 빼세요. `--provider-base`와 `--model`은 이 명령에서만 환경 변수를 덮어씁니다.

페르소나 항목 분류는 `voice`, `emoji`, `structure`, `ending`, `forbidden`, `custom`, `formatting` 입니다. 글 프롬프트에는 `formatting`을 넣지 않고, 댓글·답글에는 `voice`, `emoji`, `ending`, `forbidden`, `custom`만 넣습니다. 댓글·답글에는 닉네임·3인칭 호칭·자기소개를 넣지 않습니다.

## 실제 모델

```bash
export INSUNG_API_KEY="your-key"
export INSUNG_MODEL="your-model"
python3 -m insung write --persona persona.json --topic "주말 서울 카페" --memo "창가 자리, 커피 한 잔"
```

| 서비스 | `INSUNG_API_BASE` | 키 |
| --- | --- | --- |
| OpenRouter (기본값) | `https://openrouter.ai/api/v1` | 필요 |
| OpenAI | `https://api.openai.com/v1` | 필요 |
| Ollama | `http://127.0.0.1:11434/v1` | 생략 가능 |

선택: `INSUNG_TEMPERATURE` (기본 0.7), `INSUNG_TIMEOUT` (기본 60초). 이름만 적은 예시는 `.env.example`에 있습니다. 이 프로그램은 `.env` 파일을 읽지 않고, 키를 출력하지 않습니다.

키가 없거나 서버가 실패하면 한국어 한 줄과 종료 코드 2입니다.

## 에이전트

`skills/insung/SKILL.md`를 Claude Code, Codex, OpenCode의 스킬 경로에 복사합니다. 초안은 `--json`으로 받고, 모델 호출 전에는 `--dry-run`을 씁니다.

## 프라이버시

계정과 자체 서버가 없습니다. 페르소나 파일은 내 컴퓨터에만 있습니다. API 키는 환경 변수로만 넘깁니다. 실제 모델 호출은 내가 고른 API로 글과 프롬프트를 보냅니다.

## 책임 고지

본인 계정에만 쓰세요. 네이버 약관은 자동 게시·댓글 매크로를 금지합니다. 사람이 초안을 확인한 뒤에만 올리고, 횟수는 적게, 대량으로 하지 마세요. 이 도구는 비밀번호를 저장하지 않습니다. 승인 대기열 봇은 다음 버전에서 이 패키지 위에 올립니다.

## 라이선스

MIT. Copyright (c) 2026 황인혁.
