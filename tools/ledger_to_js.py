#!/usr/bin/env python3
"""계약대장(xlsx)을 data.js의 SETS_BASE 항목(JS)으로 바꾼다.

사용: python3 tools/ledger_to_js.py <계약대장.xlsx> <사업번호> <id접두어> > out.js
- 계약구분: 용역→용역관리, 공사→조성공사, 물품→관급자재
- 사업명에 '2공구'가 있으면 2공구, 아니면 1공구(공통사업 등 다른 사업명도 1공구로 본다)
- 계약상태: 준공→준공, 진행→진행중, 중지→정지(비고에 '계약 중지' 표시)
- 최종계약금액→계약금액, 결의합계금액→집행액(없으면 0)
- 비고: (자재는 공종) · 업체명 · 최종결의 일자(검사구분)
"""
import json
import re
import sys

import openpyxl

PREFIX = re.compile(r"^(청주\s*)?밀레니엄타운\s*(도시개발사업)?\s*(\(2공구\))?\s*")
HD = {"용역": "용역관리", "공사": "조성공사", "물품": "관급자재"}
KIND = {"용역": "용역", "공사": "공사", "물품": "관급자재"}
ST = {"준공": "준공", "진행": "진행중", "중지": "정지"}


def clean(name, kind):
    n = PREFIX.sub("", name.strip()).strip()
    work = ""
    if kind == "물품":
        m = re.match(r"^(.*?)\s*관급자재\s*\((.*)\)\s*(.*)$", n)
        if m:
            work, item, rest = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
            rest = re.sub(r"^구매\s*", "", rest)
            n = item + (" " + rest if rest else "")
        else:
            n = re.sub(r"\s*구매$", "", n)
    return n or name, work


def main():
    path, pno, pre = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    ws = openpyxl.load_workbook(path, data_only=True).active
    rows = list(ws.iter_rows(values_only=True))
    head = rows[0]
    recs = [dict(zip(head, r)) for r in rows[1:] if any(v not in (None, "") for v in r)]
    sets = {}
    for r in recs:
        kind = r["계약구분"]
        if kind not in HD:
            continue
        gu = 2 if "2공구" in (r["사업명"] or "") else 1
        n, work = clean(r["계약명"], kind)
        note = []
        if work:
            note.append(work)
        if r["업체명_01"]:
            note.append(r["업체명_01"])
        if r["최종결의일자"]:
            note.append("최종결의 " + str(r["최종결의일자"]).replace("-", ".") + (f"({r['검사구분']})" if r["검사구분"] else ""))
        if r["계약상태"] == "중지":
            note.insert(0, "계약 중지")
        it = {"n": n, "s": str(r["착수일자"] or ""), "e": str(r["최종준공일자"] or ""),
              "a": int(r["최종계약금액"] or 0), "g": int(r["결의합계금액"] or 0),
              "b": " · ".join(note), "st": ST.get(r["계약상태"], "진행중"), "k": KIND[kind]}
        sets.setdefault((HD[kind], gu), []).append(it)
    code = {"용역관리": "s", "조성공사": "c", "관급자재": "m"}
    out = []
    for hd in ("용역관리", "조성공사", "관급자재"):
        for gu in (1, 2):
            data = sorted(sets.get((hd, gu), []), key=lambda x: x["s"])
            sid = f"{pre}{code[hd]}{gu}"
            kinds = ["관급자재"] if hd == "관급자재" else (["공사"] if hd == "조성공사" else ["용역"])
            lines = ",\n".join("      " + json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in data)
            out.append(f'    {{id:"{sid}",p:{pno},hd:"{hd}",label:"{hd} ({gu}공구)",title:"청주 밀레니엄타운 {gu}공구",'
                       f'key:"biz-dash-svc-{sid}-v1",kinds:{json.dumps(kinds, ensure_ascii=False)},data:[\n{lines}\n    ]}}')
            print(f"{sid}: {len(data)}건", file=sys.stderr)
    print(",\n".join(out))


if __name__ == "__main__":
    main()
