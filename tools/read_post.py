"""커뮤니티 글의 본문이 사진일 때 그 사진을 읽을 수 있게 내려받아 나눠 놓는다.

    python3 tools/read_post.py <원글 주소>        # 본문 글자와 사진 경로를 출력한다 → 경로를 Read 로 연다

2026-12-20: "뭐라는지모르겠음" 댓글이 달린 12/20 18시 「3시간 장보기」는 원글 본문이 사진 한 장이라 "읽지 못함"으로
넘기고 제목과 댓글만으로 쓴 대본이었다. 사진에는 이야기의 핵심("적당히 한 3시간 정도?")이 그대로 적혀 있었다.

읽기만 한다: 사진은 임시 폴더에 두고 저장소에 넣지 않으며 영상에도 쓰지 않는다 (ROUTINE: 남의 캡처 사진 금지).
사이트가 거절하면(403·430 등) 그대로 끝낸다. 다른 방법으로 다시 열지 않는다.
"""
import hashlib
import http.client
import io
import re
import sys
import tempfile
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scrape  # noqa: E402  (get/decode/UA: the same requests gather.py makes)

# 본문을 담은 상자의 이름. 없으면 페이지 전체를 본다.
BODY = re.compile(r"(?:^|\s)(?:view_content|xe_content|rhymix_content|bodyCont|write_div|ar_txt|rd_body|contentArea|contentDetail)(?:\s|$)")
SKIP = re.compile(r"icon|emoticon|logo|profile|banner|button|blank|spacer|avatar|\.svg|\.gif", re.I)
MAX_TEXT, MAX_IMAGES, MAX_PIECES, MAX_BYTES = 6000, 8, 14, 12_000_000


class Post(HTMLParser):
    """본문 상자 하나의 글자와 사진 주소."""

    def __init__(self, whole_page: bool = False):
        super().__init__()
        self.tag, self.depth, self.done = ("", 1, False) if whole_page else (None, 0, False)
        self.images, self.text, self.mute = [], [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.tag is None and BODY.search(f"{a.get('class') or ''} {a.get('id') or ''}"):
            self.tag, self.depth = tag, 1
            return
        if not self.depth or self.done:
            return
        self.depth += tag == self.tag
        self.mute += tag in ("script", "style", "noscript", "button")
        if tag == "img":
            self.images.append(a.get("data-original") or a.get("data-src") or a.get("src") or "")
        elif tag in ("br", "p", "div", "li"):
            self.text.append("\n")

    def handle_endtag(self, tag):
        if self.depth and not self.done:
            self.mute -= tag in ("script", "style", "noscript", "button") and self.mute > 0
            if tag == self.tag:
                self.depth -= 1
                self.done = self.depth == 0

    def handle_data(self, data):
        if self.depth and not self.done and not self.mute:
            self.text.append(data)


def read(html: str, base: str) -> tuple[str, list[str]]:
    post = Post()
    post.feed(html)
    if post.tag is None:
        post = Post(whole_page=True)
        post.feed(html)
    urls = []
    for src in post.images:
        url = urljoin(base, src.strip())
        if src and url.startswith("http") and not SKIP.search(url) and url not in urls:
            urls.append(url)
    lines = (re.sub(r"\s+", " ", x).strip() for x in "".join(post.text).splitlines())
    return "\n".join(x for x in lines if x), urls


def pieces(im) -> list:
    """긴 캡처는 한 번에 열면 글자가 뭉개진다: 폭의 1.5배 높이로, 글줄이 잘리지 않게 조금 겹쳐 자른다."""
    w, h = im.size
    step, lap = int(w * 1.5), max(40, w // 12)
    if h <= step * 1.3:
        return [im]
    tops = range(0, max(1, h - lap), step - lap)
    return [im.crop((0, t, w, min(h, t + step))) for t in tops]


def main() -> int:
    url = sys.argv[1]
    try:
        html = scrape.get(url)
    except (OSError, http.client.HTTPException) as e:
        print(f"열리지 않습니다: {e} - 이 글은 여기까지입니다. 다른 방법으로 열지 말고 다음 후보로 넘어가세요.")
        return 1
    words, urls = read(html, url)
    print("본문 글자:", words[:MAX_TEXT] or "(없음)")
    if len(words) > MAX_TEXT:
        print(f"(뒤에 {len(words) - MAX_TEXT}자가 더 있습니다)")
    try:
        from PIL import Image
    except ImportError:
        print("Pillow 가 없습니다: pip install pillow 뒤에 다시 실행하세요")
        return 1
    out = Path(tempfile.gettempdir()) / f"post-{hashlib.sha1(url.encode()).hexdigest()[:8]}"
    out.mkdir(parents=True, exist_ok=True)
    saved, closed, left = [], 0, len(urls[MAX_IMAGES:])
    for src in urls[:MAX_IMAGES]:
        try:
            req = urllib.request.Request(src, headers={"User-Agent": scrape.UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                im = Image.open(io.BytesIO(r.read(MAX_BYTES)))
                im = im.convert("RGB")
        except Exception as e:      # 사진 하나가 안 열리면 그 사진만 건너뛴다
            print("못 연 사진:", src[:90], type(e).__name__)
            closed += 1
            continue
        if im.width < 280 or im.height < 160:
            continue
        cut = pieces(im)
        left += len(cut) > MAX_PIECES - len(saved)
        for p in cut[:MAX_PIECES - len(saved)]:
            saved.append(out / f"{len(saved) + 1:02d}.png")
            p.save(saved[-1])
    print(f"본문 사진 {len(saved)}조각 - Read 로 차례로 열어 읽으세요:" if saved else "읽을 수 있는 본문 사진 없음")
    for p in saved:
        print(p)
    if closed or left:
        print(f"주의: 본문이 다 실리지 않았습니다 (못 연 사진 {closed}장, 많아서 덜 실은 사진 {left}장). "
              "위에 보이는 것만으로 누가·무엇을·왜·어떻게 됐는지가 다 나오지 않으면 본문을 못 읽은 글입니다 - 다음 후보로 넘어가세요.")
    return 1 if closed and not saved else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2 or not sys.argv[1].startswith("http"):
        sys.exit(__doc__)
    sys.exit(main())
