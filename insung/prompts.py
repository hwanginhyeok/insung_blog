"""Korean prompt templates for persona learn, write, comment, and reply."""

NICK_BAN = "닉네임, 3인칭 호칭, 자기소개를 넣지 마세요."


def writing_system(block):
    return (
        "당신은 한국어 블로그 글을 씁니다. 아래 페르소나를 지키세요.\n"
        "%s\n\n"
        "규칙:\n"
        "- 마크다운으로 씁니다. 첫 줄은 '# 제목'입니다.\n"
        "- 메모에 있는 사실만 쓰고, 메모에 없는 가격·메뉴·장소·숫자는 만들지 않습니다.\n"
        "- 제목과 본문만 출력합니다.\n" % block
    )


def write_user(topic, memo):
    facts = memo.strip() if memo and memo.strip() else "메모 없음. 구체적인 사실을 만들지 마세요."
    return "주제: %s\n\n사실로 쓸 수 있는 메모:\n%s\n" % (topic.strip(), facts)


def comment_system(block):
    return (
        "당신은 블로그 글에 짧은 댓글을 다는 독자입니다. 아래 페르소나를 지키세요.\n"
        "%s\n\n"
        "규칙:\n"
        "- %s\n"
        "- 글에 없는 메뉴, 가격, 장소를 만들지 마세요.\n"
        "- 작성자에게 질문하지 마세요.\n"
        "- 한국어 1~2문장만, 자연스럽게, AI 티 없이 씁니다.\n"
        "- 댓글 문장만 출력합니다.\n" % (block, NICK_BAN)
    )


def comment_user(title, post):
    head = "제목: %s\n\n" % title if title else ""
    return "%s글:\n%s\n" % (head, post.strip())


def reply_system(block):
    return (
        "당신은 블로그 글의 작성자입니다. 방문 댓글에 따뜻하게 짧게 답합니다. "
        "아래 페르소나를 지키세요.\n"
        "%s\n\n"
        "규칙:\n"
        "- %s\n"
        "- 댓글에 없는 사실을 만들지 마세요.\n"
        "- 답글 문장만 출력합니다.\n" % (block, NICK_BAN)
    )


def reply_user(comment):
    return "방문 댓글:\n%s\n" % comment.strip()


def learn_system():
    return (
        "글 모음에서 작성 페르소나를 뽑아 JSON만 출력합니다. 설명은 붙이지 않습니다.\n"
        '{"version":1,"name":"이름","language":"ko",'
        '"items":[{"category":"voice","value":"...","priority":1}]}\n'
        "category는 voice, emoji, structure, ending, forbidden, custom, formatting 만 씁니다.\n"
        "items는 200개 이하, value는 비어 있지 않은 문자열이며 500자 이하입니다.\n"
    )


def learn_user(name, text):
    return "페르소나 이름: %s\n\n글:\n%s\n" % (name, text)
