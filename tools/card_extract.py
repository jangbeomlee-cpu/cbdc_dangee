#!/usr/bin/env python3
"""사업관리카드 PDF(docs/source/card/<사업번호>_*.pdf)를 js/cards.js로 바꾼다.

각 쪽을 (1) 글자·그림을 지운 바탕 그림, (2) 그림 영역(바꿀 수 있는 그림), (3) 글자 줄로 나눈다.
글자 줄: x=첫 글자 왼쪽, y=기준선, w=너비, sp=[[글,크기,굵게,색,글꼴]], wd=[[시작,끝,dx,너비]](낱말마다 원본 위치·너비;
화면에서 글이 원본과 같으면 낱말을 원본 자리에 맞춰 그린다).
필요: pip install pymupdf numpy
사용: python3 tools/card_extract.py
"""
import base64
import json
import re
from pathlib import Path

import numpy as np
import pymupdf as fitz

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "source" / "card"
BGW = 2200  # 바탕 그림 가로 픽셀
WING = {"¡": "○", "ü": "√", "l": "●", "n": "■", "u": "◆", "§": "▪", "Ÿ": "•", "Ø": "➢", "q": "❑", "o": "□", "¨": "◎", "w": "⬥", "v": "❖"}
# 웹글꼴(Noto Sans/Serif KR)에 없는 글자는 닮은 글자로
SUB = {"\u25b8": "\u25b6", "\u2219": "\u00b7", "\u22c5": "\u00b7", "\u223c": "~", "\u2713": "\u221a", "\u2714": "\u221a"}
PUA = {"\uf0a1": "○", "\uf0fa": "□", "\uf09f": "•", "\uf0a7": "▪", "\uf0d8": "➢", "\uf0fc": "√", "\uf06c": "●", "\uf06e": "■"}


def fixname(n):
    try:
        return n.encode("latin1").decode("euc-kr")
    except Exception:
        return n


def fam(font):
    f = fixname(font)
    if re.search(r"hdr|헤드라인|HeadLine", f, re.I):
        return 2
    if f.startswith("CIDFont"):
        return 0
    if re.search(r"Batang|명조|Myeongjo|바탕|Gungsuh|궁서", f, re.I):
        return 1
    return 0


def jpg(pix, q=78):
    return "data:image/jpeg;base64," + base64.b64encode(pix.tobytes("jpeg", jpg_quality=q)).decode()


MS = 3  # 잉크 측정 배율


def text_mask(page):
    """글자만의 잉크(원본 - 글자 지운 그림) 마스크, MS배."""
    sc = MS
    p1 = page.get_pixmap(matrix=fitz.Matrix(sc, sc), colorspace=fitz.csGRAY)
    A = np.frombuffer(p1.samples, np.uint8).reshape(p1.height, p1.width).astype(int)
    doc2 = fitz.open()
    doc2.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
    q = doc2[0]
    q.add_redact_annot(q.rect)
    q.apply_redactions(images=0, graphics=0, text=0)
    p2 = q.get_pixmap(matrix=fitz.Matrix(sc, sc), colorspace=fitz.csGRAY)
    B = np.frombuffer(p2.samples, np.uint8).reshape(p2.height, p2.width).astype(int)
    return np.abs(A - B) > 60


def ink_bold(raw, ink):
    """이름에 굵기가 없는 글꼴(CIDFont+F…, 'Print To PDF')은 원본 잉크 비율로 굵게를 정한다(보통 0.25, 굵게 0.4 안팎)."""
    sc = MS
    acc = {}
    for b in raw["blocks"]:
        if b["type"]:
            continue
        for l in b["lines"]:
            for s in l["spans"]:
                if not s["font"].startswith("CIDFont"):
                    continue
                for c in s["chars"]:
                    if not ("\uac00" <= c["c"] <= "\ud7a3"):
                        continue
                    x0, x1 = int(c["bbox"][0] * sc), int(c["bbox"][2] * sc)
                    oy, sz = c["origin"][1], s["size"]
                    y0, y1 = int((oy - 0.85 * sz) * sc), int((oy + 0.12 * sz) * sc)
                    if x1 > x0 and y1 > y0:
                        acc.setdefault(s["font"], []).append(ink[y0:y1, x0:x1].mean())
    return {f: float(np.median(v)) > 0.33 for f, v in acc.items() if v}


def cells_of(page, raw, prt, cidb):
    """줄마다 글자 칸 목록 [{c,x0,x1,st}] (공백은 x0=None)."""
    def style(s):
        f = fixname(s["font"])
        if s["font"].startswith("CIDFont"):
            b = 1 if cidb.get(s["font"], bool(s["flags"] & 16)) else 0
        else:
            b = 1 if (s["flags"] & 16) or re.search(r"Bold|hdr|헤드라인|Black|Heavy", f, re.I) else 0
        return (round(s["size"], 2), b, "#%06x" % s["color"], fam(s["font"]))

    def conv(ch, font):
        if "Wing" in font:
            ch = WING.get(ch, ch)
        ch = PUA.get(ch, ch)
        return SUB.get(ch, ch)

    chars = []
    for b in raw["blocks"]:
        if b["type"]:
            continue
        for li, l in enumerate(b["lines"]):
            if abs(l["dir"][0] - 1) > 0.01 or abs(l["dir"][1]) > 0.01:
                continue  # 가로 글자만(세로·회전 글자는 바탕에 남긴다)
            for s in l["spans"]:
                st = style(s)
                for c in s["chars"]:
                    chars.append({"c": conv(c["c"], s["font"]), "x0": c["bbox"][0], "x1": c["bbox"][2], "y": c["origin"][1], "st": st,
                                  "ln": id(l)})
    if not prt:
        # 한글 PDF: PDF 줄 순서가 바르다. 줄 단위로 모은 뒤 같은 기준선에 붙은 줄만 잇는다.
        lines = {}
        order = []
        for c in chars:
            if c["ln"] not in lines:
                lines[c["ln"]] = []
                order.append(c["ln"])
            lines[c["ln"]].append(c)
        ls = []
        for k in order:
            cs = lines[k]
            ink = [c for c in cs if c["c"].strip()]
            if not ink:
                continue
            a = cs.index(ink[0])
            z = cs.index(ink[-1])
            ls.append(cs[a:z + 1])
        ls.sort(key=lambda cs: (round(cs[0]["y"] * 2), cs[0]["x0"]))
        res = []
        for cs in ls:
            if res:
                L = res[-1]
                last = [c for c in L if c["c"].strip()][-1]
                sz = max(cs[0]["st"][0], last["st"][0])
                gap = cs[0]["x0"] - last["x1"]
                if abs(cs[0]["y"] - last["y"]) < 0.8 and -1.5 < gap < 0.8 * sz:
                    if gap > 0.25 * sz and L[-1]["c"] != " " and cs[0]["c"] != " ":
                        L.append({"c": " ", "x0": None, "x1": None, "y": last["y"], "st": last["st"]})
                    L.extend(cs)
                    continue
            res.append(list(cs))
        return res
    # Print To PDF: 글자 순서가 뒤섞여 있다. 글자 단위로 기준선·왼쪽부터 다시 줄을 만든다.
    ink = [c for c in chars if c["c"].strip()]
    ink.sort(key=lambda c: (c["y"], c["x0"]))
    ded = []
    for c in ink:  # 겹쳐 찍은 같은 글자(가짜 굵게)는 하나로
        if any(d["c"] == c["c"] and abs(d["x0"] - c["x0"]) < 0.8 and abs(d["y"] - c["y"]) < 0.8 for d in ded[-6:]):
            continue
        ded.append(c)
    rows = []
    for c in ded:
        tol = max(0.8, 0.08 * c["st"][0])
        for r in rows:
            if abs(r["y"] - c["y"]) <= tol:
                r["c"].append(c)
                break
        else:
            rows.append({"y": c["y"], "c": [c]})
    out = []
    for r in rows:
        cs = sorted(r["c"], key=lambda c: c["x0"])
        cur = None
        for c in cs:
            sz = c["st"][0]
            if cur:
                L = cur[-1]
                gap = c["x0"] - L["x1"]
                if gap > 1.6 * max(sz, L["st"][0]):
                    out.append(cur)
                    cur = None
                else:
                    n = int(round(gap / (0.28 * sz))) if gap > 0.2 * sz else 0
                    for _ in range(n):
                        cur.append({"c": " ", "x0": None, "x1": None, "y": c["y"], "st": L["st"]})
                    cur.append(c)
                    continue
            cur = [c]
        if cur:
            out.append(cur)
    return out


def ink_box(ink, x0, x1, y, mx):
    """마스크에서 가로 [x0,x1](pt), 기준선 y 둘레 잉크의 (왼, 오른, 위, 아래) pt. 위아래 이웃 줄은 빼고 이 줄 몸통에 이어진 잉크만."""
    H, W = ink.shape
    a, b = max(0, int(x0 * MS)), min(W, int(x1 * MS) + 1)
    c, d = max(0, int((y - 1.25 * mx) * MS)), min(H, int((y + 0.6 * mx) * MS) + 1)
    if b <= a or d <= c:
        return None
    m = ink[c:d, a:b]
    rows = m.any(1)
    # 몸통(기준선 위 0.15~0.65em)에서 시작해 위아래로 잉크가 이어지는 동안 넓힌다(빈 줄 0.1em까지 허용)
    core0, core1 = int((y - 0.65 * mx) * MS) - c, int((y - 0.15 * mx) * MS) - c
    hit = [r for r in range(max(0, core0), min(len(rows), core1)) if rows[r]]
    if not hit:
        return None
    gap = max(2, int(0.1 * mx * MS))
    top, bot = hit[0], hit[-1]
    r, miss = top - 1, 0
    while r >= 0 and miss <= gap:
        if rows[r]:
            top, miss = r, 0
        else:
            miss += 1
        r -= 1
    r, miss = bot + 1, 0
    while r < len(rows) and miss <= gap:
        if rows[r]:
            bot, miss = r, 0
        else:
            miss += 1
        r += 1
    cols = np.where(m[top:bot + 1].any(0))[0]
    if not len(cols):
        return None
    return ((a + cols[0]) / MS, (a + cols[-1] + 1) / MS, (c + top) / MS, (c + bot + 1) / MS)


def build_line(cs, k, pno, mask):
    ink = [c for c in cs if c["c"] != " "]
    x0 = ink[0]["x0"]
    x1 = max(c["x1"] for c in ink)
    sp = []
    for c in cs:
        st = c["st"] if c["c"] != " " or not sp else (sp[-1][1], sp[-1][2], sp[-1][3], sp[-1][4])
        if sp and (sp[-1][1], sp[-1][2], sp[-1][3], sp[-1][4]) == st:
            sp[-1][0] += c["c"]
        else:
            sp.append([c["c"], st[0], st[1], st[2], st[3]])
    # 낱말: 공백이 아닌 글자가 이어지고 모양이 같은 덩어리
    wd = []
    i = 0
    while i < len(cs):
        if cs[i]["c"] == " ":
            i += 1
            continue
        j = i
        while j + 1 < len(cs) and cs[j + 1]["c"] != " " and cs[j + 1]["st"] == cs[i]["st"]:
            j += 1
        a = cs[i]
        wd.append([i, j + 1, a["x0"], max(c["x1"] for c in cs[i:j + 1]), a["st"][0], a["y"]])
        i = j + 1
    y = [c for c in cs if c["c"] != " "][0]["y"]
    mx = max(c["st"][0] for c in cs if c["c"] != " ")
    # 낱말마다 원본 잉크의 왼쪽·너비(PDF 글자 상자가 실제 그림과 어긋나는 문서가 있다), 줄의 잉크 위·아래
    out = []
    tops, bots = [], []
    for n, (a, z, bx0, bx1, sz, wy) in enumerate(wd):
        lo = bx0 - 0.35 * sz if n == 0 else (wd[n - 1][3] + bx0) / 2
        hi = bx1 + 0.35 * sz if n == len(wd) - 1 else (bx1 + wd[n + 1][2]) / 2
        bb = ink_box(mask, lo, hi, y, mx)
        it = ib = None
        if bb and bb[1] - bb[0] > 0.15 * (bx1 - bx0):
            il, ir = bb[0], bb[1]
            it, ib = bb[2], bb[3]
            tops.append(it); bots.append(ib)
        else:
            il, ir = bx0, bx1
        w = [a, z, round(il - x0, 2), round(ir - il, 2), round(wy - y, 2) if abs(wy - y) > 0.4 else 0]  # 위·아래 첨자는 기준선 차이
        if it is not None and z - a == 1:  # 글자 하나(기호 등)는 잉크 위·아래(기준선 기준)도 둔다
            w += [round(it - y, 2), round(ib - y, 2)]
        out.append(w)
    e = {"id": "t%d_%d" % (pno, k), "ty": "t", "x": round(x0, 2), "y": round(y, 2), "w": round(x1 - x0, 2), "sp": sp, "wd": out}
    if tops:
        e["it"] = round(min(tops), 2)
        e["ib"] = round(max(bots), 2)
    return e


def regions(page):
    rs = [fitz.Rect(i["bbox"]) & page.rect for i in page.get_image_info()]
    rs = [r for r in rs if r.width > 3 and r.height > 3]
    merged = True
    while merged:
        merged = False
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                a, b = rs[i], rs[j]
                if fitz.Rect(a.x0 - 2, a.y0 - 2, a.x1 + 2, a.y1 + 2).intersects(b):
                    rs[i] = a | b
                    del rs[j]
                    merged = True
                    break
            if merged:
                break
    area = page.rect.width * page.rect.height
    return [r for r in rs if r.width >= 25 and r.height >= 18 and r.width * r.height < 0.6 * area]


def lum(c):
    c = int(c[1:], 16)
    return 0.3 * (c >> 16) + 0.59 * ((c >> 8) & 255) + 0.11 * (c & 255)


def shadows(els):
    """제목 그림자처럼 같은 글자가 조금 비켜 겹친 줄은 그림자(of=본 줄 id)로 묶고 본 줄 앞에 둔다."""
    ts = [e for e in els if e["ty"] == "t"]
    for a in ts:
        for b in ts:
            if a is b or "of" in a or "of" in b:
                continue
            if "".join(x[0] for x in a["sp"]) != "".join(x[0] for x in b["sp"]):
                continue
            if abs(a["x"] - b["x"]) > 3 or abs(a["y"] - b["y"]) > 3 or a["sp"][0][3] == b["sp"][0][3]:
                continue
            sh, main = (a, b) if lum(a["sp"][0][3]) > lum(b["sp"][0][3]) else (b, a)
            sh["of"] = main["id"]
    for e in [e for e in els if "of" in e]:
        els.remove(e)
        m = next(i for i, x in enumerate(els) if x["id"] == e["of"])
        els.insert(m, e)


def card(pdf):
    doc = fitz.open(pdf)
    prt = "Print To PDF" in (doc.metadata.get("producer") or "")
    pages = []
    for pno in range(len(doc)):
        page = doc[pno]
        W, H = page.rect.width, page.rect.height
        sc = BGW / W
        raw = page.get_text("rawdict")
        ink = text_mask(page)
        cidb = ink_bold(raw, ink) if prt else {}
        lines = cells_of(page, raw, prt, cidb)
        rg = regions(page)
        page.add_redact_annot(page.rect)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE, text=fitz.PDF_REDACT_TEXT_REMOVE)
        els = []
        for k, r in enumerate(rg):
            pix = page.get_pixmap(matrix=fitz.Matrix(sc, sc), clip=r)
            els.append({"id": "i%d_%d" % (pno, k), "ty": "i", "x": round(r.x0, 1), "y": round(r.y0, 1), "w": round(r.width, 1), "h": round(r.height, 1), "src": jpg(pix, 80)})
        for r in rg:
            page.add_redact_annot(r, fill=False)
        if rg:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE, graphics=fitz.PDF_REDACT_LINE_ART_NONE, text=fitz.PDF_REDACT_TEXT_NONE)
        bg = jpg(page.get_pixmap(matrix=fitz.Matrix(sc, sc)), 78)
        for k, cs in enumerate(lines):
            if any(c["c"] != " " for c in cs):
                els.append(build_line(cs, k, pno, ink))
        shadows(els)
        pages.append({"w": round(W, 2), "h": round(H, 2), "bg": bg, "els": els})
    return pages


def main():
    out = {}
    for pdf in sorted(SRC.glob("*.pdf")):
        i = int(pdf.name.split("_")[0])
        out[str(i)] = {"src": pdf.name, "pages": card(pdf)}
        n = sum(len(p["els"]) for p in out[str(i)]["pages"])
        print(pdf.name, len(out[str(i)]["pages"]), "쪽", n, "요소")
    js = "/* tools/card_extract.py가 만든 파일: 사업관리카드 기본값(사업 번호별) */\nwindow.CARD_DATA=" + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + ";\n"
    (ROOT / "js" / "cards.js").write_text(js, encoding="utf-8")
    print("js/cards.js", f"{len(js.encode()):,} bytes")


if __name__ == "__main__":
    main()
