#!/usr/bin/env python3
"""css/js와 img/의 이미지를 index.html에 인라인해 dist/project-dashboard.html 한 파일을 만든다."""
import base64
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


def main():
    html = read("index.html")
    css = read("css/style.css")
    html = html.replace('<link rel="stylesheet" href="css/style.css">', "<style>\n" + css + "</style>")
    for name in ("data", "cards", "app"):
        tag = f'<script src="js/{name}.js"></script>'
        assert tag in html, tag
        html = html.replace(tag, "<script>\n" + read(f"js/{name}.js") + "\n</script>")
    # img/*.png 등 이미지 파일은 data URI로 넣는다(한 파일로 배포)
    def inline_img(m):
        path = m.group(1)
        ext = path.rsplit(".", 1)[-1].lower()
        mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "svg": "image/svg+xml"}[ext]
        data = base64.b64encode((ROOT / path).read_bytes()).decode()
        return f'src="data:{mime};base64,{data}"'
    html = re.sub(r'src="(img/[^"]+)"', inline_img, html)
    out = ROOT / "dist" / "project-dashboard.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"{out.relative_to(ROOT)} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
