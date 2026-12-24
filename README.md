# insung (인성이)

내 글에서 페르소나를 만들고, 그 말투로 블로그 글·댓글·답글 초안을 만드는 로컬 오픈소스 도구입니다.

Local, open-source persona toolkit for Korean blog drafts. No server and no account.

Python 3.9+ 표준 라이브러리만 씁니다. 따로 설치하지 않아도 저장소 루트에서 `python3 -m insung`으로 실행됩니다.

v0.2: 글 초안에 사실·표현 검사를 넣었습니다. `write`는 메모에 없는 맛·숫자·별점·상투구·자리표시자를 거부하고, 필요하면 오류를 알려 주며 다시 고쳐 씁니다. `check`로 초안을 따로 검사할 수 있습니다.

v0.2.1: 메모에 없는 상황·추천 표현(`추천`, `데이트`, `커플`, `가족`, `한 번쯤`, `좋을 것 같`, `참고하면` 등)과 의견 어간 `괜찮`을 검사에서 거부합니다. 해시태그는 선택이며, 쓸 때는 메모·주제에 있는 단어로만 3~8개 달고 상황·평가 태그를 만들지 않습니다. 분량 목표(1,500~2,500자)와 검사 범위(기본 100~5,000자)는 그대로입니다.

v0.2.2: 메모에 없는 후기·평가 표현(`만족`, `알차`, `즐거웠`)과 메타 예고 문장(`남겨둘게`, `적어둘게`)을 검사에서 거부합니다. 글쓰기 프롬프트에도 가게 정보를 남겨둘게요/적어둘게요 같은 예고·메타 문장을 쓰지 말라고 적었습니다.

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

글 프롬프트를 만들 때는 `structure`, `ending`, `custom` 항목 중 `[사진]`, `[QUOTE]`, `[H2]` 같은 태그나 HTML 태그, `사진·QUOTE·H2·MAP·스티커·표지·인용구·소제목` 같은 구성 표시나 `별점·평점·만점·점수·⭐·N점·N/5` 같은 평가 템플릿을 가리키는 항목을 뺍니다. `structure`, `custom` 항목에 식감·맛 표현(`TASTE_STEMS`, 예: 식감·쫄깃·바삭)이 들어 있으면 그것도 뺍니다. 나머지 `voice`, `emoji`, 보통의 `ending`, `forbidden`, `custom` 항목은 유지합니다. 댓글·답글 프롬프트는 바뀌지 않습니다. 페르소나는 문체(말투·리듬·이모지 빈도·금지 항목·톤)에만 쓰고, 페르소나의 예시 문장이나 의견을 내용으로 옮기지 않으며 페르소나 이름도 글에 쓰지 않습니다. 페르소나 학습 프롬프트도 편집용 태그와 별점 템플릿을 항목으로 뽑지 말라고 지시합니다.

## 글 초안 규칙 (v0.2)

`write`의 시스템 프롬프트와 결정론적 검사(`insung/write_check.py`)가 같은 계약을 씁니다.

- 출력은 마크다운입니다. 첫 줄은 `# 제목`, 이어서 빈 줄로 나눈 문단입니다. 메모에 실제로 나뉜 덩어리가 있을 때만 `##` 소제목을 씁니다.
- `[사진]`, `[QUOTE]`, `[H2]`, `[MAP]`, 표·태그 목록, 가로줄(`---`), 템플릿 속성 목록(`- **가격**: ...`), 자리표시자(`(메모에 정보 없음)`, `TODO`, `TBD`)를 쓰지 않습니다. 메모에 없는 사실은 조용히 빼고 자리표시자를 남기지 않습니다.
- 주제와 메모만이 사실의 출처입니다. 메모에 없는 맛·식감·온도·양·평·추천·별점·숫자·날짜·이름·메뉴·분위기·동행·날씨·사건을 만들지 않습니다.
- 메모에 없는 별점·평점·`⭐`·`N점`·`N/5`를 만들지 않습니다. 추천·과장·후기 사이트식 상투구(예: `입안 가득`, `신의 한 수`, `강력 추천`, `인생`, `최고`, `완벽`, `힙플`, `대박`)와 금지 감각 표현(예: `쫄깃`, `바삭`, `부드러`, `육즙`, `괜찮`)은 메모에 그대로 있지 않으면 쓰지 않습니다. 상황·가족·권유 표현(`추천`, `데이트`, `커플`, `여자친구`, `남자친구`, `여친`, `남친`, `가족`, `아이와`, `애기`, `한 번쯤`, `들러보`, `좋을 것 같`, `참고하면`)도 메모·주제에 없으면 쓰지 않습니다. 메모의 날것 표현(예: `오쥐?`, `ㅎㅎ`)은 바꾸지 않고 그대로 둡니다.
- 해시태그는 선택입니다. 쓰면 메모·주제에 있는 단어(가게, 지역, 메뉴, 종류)로만 3~8개 달고, 메모·주제에 없는 상황 태그(`데이트`, `커플`, `가족`, `모임`)나 평가 태그(`맛집`, `인생`, `최고`, `가성비`)를 만들지 않습니다.
- 제목은 5~50자이고 이모지와 낚시성·과장 표현을 쓰지 않으며, 메모·주제에 없는 주장을 하지 않습니다.
- 본문은 1,500~2,500자를 목표로 합니다. 메모가 얇으면 사실대로 짧게 쓰고, 분량을 늘리려고 같은 말을 반복하거나 군더더기를 넣지 않습니다. 검사는 기본 100~5,000자를 통과 범위로 봅니다.
- 문단은 2~4문장, 사람이 쓴 블로그 문체로 씁니다. 메타 설명(이 글은 ...)과 한 줄 목록 나열은 쓰지 않습니다. 이모지는 페르소나 규칙에 따라 조금만 씁니다.
- 페르소나는 문체에만 쓰고, 페르소나 이름은 글에 쓰지 않습니다.

### 검사 항목

검사 결과는 `{"ok", "errors", "warnings", "metrics"}`입니다. `metrics`는 `chars`(제목 줄·마크다운 제목 줄·해시태그만 있는 줄을 뺀 본문 글자 수, 공백 포함), `title_chars`(제목 글자 수), `paragraphs`(본문 문단 수)입니다.

오류 이름은 `title_missing`, `title_too_short`, `title_too_long`, `title_emoji`, `placeholder:<토큰>`, `template_line:<줄>`, `banned_phrase:<표현>`, `taste_not_in_memo:<어간>`, `number_not_in_memo:<숫자>`, `rating_not_in_memo`, `persona_name:<이름>`, `too_short:80<100`, `too_long:5200>5000` 입니다.

경고는 오류가 아니며 통과를 막지 않습니다: `short_of_goal:1050<1500`, `over_goal:2600>2500`, `one_paragraph`, `emoji_many`, `ending_mixed`(페르소나 맺음이 `~요`인데 `-다` 문장이 섞임), 그리고 dry-run의 `dry_run`.

### 실제 모델로 쓰기

```bash
export INSUNG_API_KEY="your-key"
export INSUNG_MODEL="your-model"
python3 -m insung write --persona persona.json --topic "주말 서울 카페" --memo "창가 자리, 커피 한 잔"
python3 -m insung write --persona persona.json --topic "주말 서울 카페" --memo-file memo.md
python3 -m insung write --persona persona.json --topic "주말 서울 카페" --memo-file memo.md \
  --min-chars 800 --max-chars 2000 --retries 2
```

- `--memo-file PATH`: UTF-8 메모 파일을 읽습니다. `--memo`와 함께 쓰면 종료 코드 2입니다.
- `--min-chars N`(기본 100), `--max-chars N`(기본 5000): 검사 통과 범위입니다. `min_chars`는 1 이상, `max_chars`는 `min_chars` 이상이어야 합니다.
- `--retries N`(기본 1, 0~3): 검사 오류가 있을 때 같은 시스템 프롬프트와 메모, 오류 목록을 담은 수정 지시를 다시 보내 최대 `1 + N`번 호출합니다. 계속 오류가 남으면 `초안 검사 실패: ...` 한 줄을 stderr에 쓰고 종료 코드 2로 끝납니다. 이때 `--out` 파일은 쓰지 않습니다.
- `--provider-base`, `--model`, `--temperature`: 이 호출에만 환경 변수를 덮어씁니다.
- 사람용 출력은 초안을 stdout에 쓰고, 경고는 stderr에 `검사 경고: <warning>` 줄로 씁니다. `--json`은 `check` 객체를 함께 출력합니다.

```json
{"tool":"write","persona":"샘플 페르소나","dry_run":false,"text":"...","title":"...","check":{"ok":true,"errors":[],"warnings":["short_of_goal:1200<1500"],"metrics":{"chars":1200,"title_chars":9,"paragraphs":4}}}
```

`--dry-run`은 네트워크를 부르지 않고 검사를 강제하지 않으며, `check`가 `{"ok":true,"errors":[],"warnings":["dry_run"],"metrics":{...}}`입니다.

### 초안 검사 명령

```bash
python3 -m insung check --text draft.md --memo-file memo.md --topic "주말 서울 카페" --persona persona.json
python3 -m insung check --text draft.md --memo "창가 자리" --json
```

`--text FILE`은 검사할 글 파일입니다. `--memo TEXT` 또는 `--memo-file FILE`(둘 다 없으면 메모 없음), `--topic TEXT`, `--persona FILE`, `--min-chars N`, `--max-chars N`, `--json`을 받습니다. `--json`은 검사 객체 하나를 stdout에 출력합니다.

- 종료 코드 0: 통과.
- 종료 코드 1: 검사 오류 있음. 사람용 출력은 `검사 실패`, `오류: <오류>`, `경고: <경고>` 줄과 `본문 N자 · 제목 N자 · 문단 N개`를 출력합니다.
- 종료 코드 2: 파일·페르소나·인자 오류.

### 모델 설정

| 서비스 | `INSUNG_API_BASE` | 키 |
| --- | --- | --- |
| OpenRouter (기본값) | `https://openrouter.ai/api/v1` | 필요 |
| OpenAI | `https://api.openai.com/v1` | 필요 |
| Ollama | `http://127.0.0.1:11434/v1` | 생략 가능 |

선택: `INSUNG_TEMPERATURE` (기본 0.7), `INSUNG_TIMEOUT` (기본 60초). 이름만 적은 예시는 `.env.example`에 있습니다. 이 프로그램은 `.env` 파일을 읽지 않고, 키를 출력하지 않습니다.

키가 없거나 서버가 실패하면 한국어 한 줄과 종료 코드 2입니다.

## 에이전트

`skills/insung/SKILL.md`를 Claude Code, Codex, OpenCode의 스킬 경로에 복사합니다. 초안은 `--json`으로 받고, 모델 호출 전에는 `--dry-run`을 씁니다. 봇은 사람이 승인한 뒤에만 `approve`와 `post`를 실행합니다.

## 봇 (승인 대기열)

이웃 글에는 댓글 초안을, 방문 댓글에는 답글 초안을 만들어 로컬 대기열에 넣습니다. 자동 승인은 없습니다. 사람이 `approve`한 항목만 `post`합니다.

```bash
python3 -m insung persona sample --out persona.json
python3 -m insung bot collect --persona persona.json --posts examples/sample-posts.json --dry-run --state state
python3 -m insung bot list --state state
python3 -m insung bot approve 1 --state state
python3 -m insung bot post --adapter mock --dry-run --state state
python3 -m insung bot post --adapter mock --state state
python3 -m insung bot status --state state
```

답글 초안은 `--kind reply`와 `examples/sample-comments.json`을 씁니다.

```bash
python3 -m insung bot collect --persona persona.json --posts examples/sample-comments.json --kind reply --dry-run --state state
```

상태 디렉터리는 `--state`, 없으면 `INSUNG_STATE_DIR`, 없으면 `~/.insung` 입니다. 대기열은 `queue.sqlite3`이고, 실제 게시 기록은 `ledger.jsonl`에 한 줄씩 붙습니다. 없는 대기열을 읽기만 하면 파일을 만들지 않습니다.

한 번에 최대 50건입니다. 게시는 기본으로 시간당 5건, 하루 10건입니다. 한도를 넘기면 나머지는 승인 상태로 남고, 프로그램은 종료 코드 0으로 끝납니다. `--dry-run` 수집은 모델을 부르지 않습니다. `--dry-run` 게시는 대기열과 기록을 바꾸지 않습니다.

`mock`은 사이트에 올리지 않고 기록만 남깁니다. `browser`는 이미 켜 둔 내 크롬에 CDP로 붙습니다 (`--cdp-url`, 기본 `http://127.0.0.1:9222`). 크롬은 `--remote-debugging-port=9222`로 실행하고, 네이버는 그 창에서 직접 로그인합니다. 비밀번호와 쿠키 파일은 읽지 않습니다. 선택 설치는 `pip install "insung[browser]"` 입니다.

브라우저 답글 게시는 아직 없습니다. 승인된 답글은 직접 붙여넣습니다. `mock`은 댓글과 답글을 모두 기록합니다. 브라우저 어댑터는 이 버전에서 실험적이며, 실제 네이버 화면으로 검증하지 않았습니다.

## 프라이버시

계정과 자체 서버가 없습니다. 페르소나 파일은 내 컴퓨터에만 있습니다. API 키는 환경 변수로만 넘깁니다. 실제 모델 호출은 내가 고른 API로 글과 프롬프트를 보냅니다.

## 책임 고지

본인 계정에만 쓰세요. 네이버 약관은 자동 게시·댓글 매크로를 금지합니다. 사람이 초안을 확인한 뒤에만 올리고, 횟수는 적게, 대량으로 하지 마세요. 이 도구는 비밀번호를 저장하지 않습니다. 승인 대기열은 이 버전에 있습니다. 수집과 초안은 자동으로 할 수 있지만, 승인과 게시는 사람이 합니다. 브라우저 게시는 실험 기능입니다.

## 라이선스

MIT. Copyright (c) 2026 황인혁.
