#!/usr/bin/env python3
"""두 대시보드 HTML의 탭별 화면 텍스트를 비교한다(회귀 확인).

사용: python3 tools/compare.py file:///이전본.html file:///수정본.html
각 (사업 탭, 하위 탭) 화면마다 텍스트가 같으면 True, 다르면 False와 차이 일부를 출력한다.
localStorage는 매번 비운 새 브라우저 맥락에서 연다.
"""
import difflib
import sys

from playwright.sync_api import sync_playwright


def snapshot(browser, url):
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(url)
    page.wait_for_selector("#tabs [data-p]")
    views = {}
    tabs = page.locator("#tabs [data-p]")
    for i in range(tabs.count()):
        tab = page.locator("#tabs [data-p]").nth(i)
        tname = tab.inner_text().strip()
        tab.click()
        subs = page.locator("#subtabs [data-sub]")
        n = max(subs.count(), 1)
        for j in range(n):
            if subs.count():
                sub = page.locator("#subtabs [data-sub]").nth(j)
                sname = sub.inner_text().strip()
                sub.click()
            else:
                sname = "-"
            views[f"{tname} / {sname}"] = page.locator("body").inner_text()
    ctx.close()
    return views


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:  # 설치된 playwright와 브라우저 버전이 다를 때
            b = p.chromium.launch(executable_path="/opt/pw-browsers/chromium")
        a, c = snapshot(b, sys.argv[1]), snapshot(b, sys.argv[2])
        b.close()
    for k in sorted(set(a) | set(c), key=lambda k: (k not in a, list(a).index(k) if k in a else 0)):
        same = a.get(k) == c.get(k)
        print(f"{same}\t{k}")
        if not same and k in a and k in c:
            d = [l for l in difflib.unified_diff(a[k].splitlines(), c[k].splitlines(), lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---")]
            for l in d[:10]:
                print("    " + l)


if __name__ == "__main__":
    main()
