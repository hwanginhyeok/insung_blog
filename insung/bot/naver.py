"""Optional Naver comment poster. Talks only to a Chrome the user already opened.

shortcut: live Naver comment DOM is untested in this release; update the
selectors when the comment widget changes.
"""

import random

from insung import InsungError

LOGIN_ERROR = "네이버 로그인이 필요합니다. 본인 크롬에서 로그인한 뒤 다시 실행하세요."
CONNECT_ERROR = (
    "크롬에 연결하지 못했습니다. 크롬을 --remote-debugging-port=9222 로 실행하고 "
    "네이버에 로그인한 뒤 다시 시도하세요."
)
PLAYWRIGHT_ERROR = (
    'playwright가 필요합니다: pip install playwright (또는 pip install "insung[browser]")'
)


class BrowserPoster:
    def __init__(self, cdp_url="http://127.0.0.1:9222"):
        self.cdp_url = cdp_url
        self._playwright = None
        self._browser = None
        self.connect()

    def connect(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise InsungError(PLAYWRIGHT_ERROR)
        try:
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.connect_over_cdp(self.cdp_url)
        except InsungError:
            raise
        except Exception:
            self.close()
            raise InsungError(CONNECT_ERROR)

    def close(self):
        # CDP close drops this session. Do not close the user's context.
        browser = getattr(self, "_browser", None)
        playwright = getattr(self, "_playwright", None)
        self._browser = None
        self._playwright = None
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        if playwright is not None:
            try:
                playwright.stop()
            except Exception:
                pass

    def _page(self):
        contexts = list(self._browser.contexts)
        if not contexts:
            raise InsungError("연결된 크롬에 열린 창이 없습니다. 크롬을 연 뒤 다시 실행하세요.")
        context = contexts[0]
        for page in context.pages:
            if "blog.naver.com" in (page.url or ""):
                return page
        return context.new_page()

    def post_comment(self, url, text):
        if not (text or "").strip():
            raise InsungError("댓글 초안이 비어 있습니다.")
        try:
            return self._post_comment(url, text)
        except InsungError:
            raise
        except Exception:
            raise InsungError("댓글을 게시하지 못했습니다.")

    def _post_comment(self, url, text):
        page = self._page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception:
            raise InsungError("글 페이지를 열지 못했습니다.")
        final = (page.url or "").lower()
        if "nid.naver.com" in final or "login" in final:
            raise InsungError(LOGIN_ERROR)
        frame = page
        iframe = page.query_selector("iframe#mainFrame")
        if iframe is not None:
            frame = iframe.content_frame()
            if frame is None:
                raise InsungError("댓글 영역을 열지 못했습니다.")
        frame.evaluate(
            """() => {
                const button = document.querySelector('.btn_comment');
                if (button) button.click();
            }"""
        )
        try:
            frame.wait_for_selector(".u_cbox_text, textarea", timeout=8000)
        except Exception:
            raise InsungError("댓글 입력창을 찾지 못했습니다.")
        editor = frame.query_selector(".u_cbox_text") or frame.query_selector("textarea")
        if editor is None:
            raise InsungError("댓글 입력창을 찾지 못했습니다.")
        editor.click()
        editor.type(text, delay=random.randint(60, 120))
        button = frame.query_selector(".u_cbox_btn_upload") or frame.query_selector(
            "button.u_cbox_btn_upload"
        )
        if button is None:
            raise InsungError("댓글 등록 버튼을 찾지 못했습니다.")
        button.click()
        page.wait_for_timeout(1500)
        return True
