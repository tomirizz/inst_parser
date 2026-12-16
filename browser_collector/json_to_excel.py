#!/usr/bin/env python3
"""Склеивает JSON-файлы из браузерного сборщика (afm_comments_*.json) в один Excel
в том же формате, что comments_parser: листы «Комментарии», «Комментарии (подробно)», «Авторы», «Сводка».

    python3 json_to_excel.py ~/Downloads/afm_comments_*.json
    python3 json_to_excel.py ~/Downloads           # возьмёт все afm_comments_*.json из папки

Нужен только openpyxl:  pip3 install openpyxl
"""
import json, sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font

ALMATY = timezone(timedelta(hours=5))
STATUS = {"done": "собрано", "partial": "собрано частично (прервано)", "not_found": "пост не найден"}

def clean(v):
    return ILLEGAL_CHARACTERS_RE.sub("", str(v or "")).strip()

def date(ts):
    return datetime.fromtimestamp(int(ts), ALMATY).strftime("%Y-%m-%d %H:%M") if ts else ""

def better(a, b):
    """Какую версию поста оставить, если он есть в нескольких файлах."""
    if a is None:
        return b
    rank = lambda p: (p.get("status") == "done", len(p.get("rows", [])))
    return b if rank(b) > rank(a) else a

def main(args):
    files = []
    for a in args or ["."]:
        p = Path(a).expanduser()
        files += sorted(p.glob("afm_comments_*.json")) if p.is_dir() else [p]
    if not files:
        sys.exit("Не нашёл файлов afm_comments_*.json")
    posts = {}
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        for p in data.get("posts", []):
            posts[p["shortcode"]] = better(posts.get(p["shortcode"]), p)
    print(f"Файлов: {len(files)}, постов: {len(posts)}")

    wb = Workbook()
    ws_c = wb.active; ws_c.title = "Комментарии"
    ws_d = wb.create_sheet("Комментарии (подробно)")
    ws_a = wb.create_sheet("Авторы")
    ws_s = wb.create_sheet("Сводка")
    heads = {
        ws_c: ["ссылка на пост", "никнейм автора комментария", "ссылка на профиль автора", "текст комментария", "дата комментария"],
        ws_d: ["аккаунт", "ссылка на пост", "id комментария", "тип", "ответ на (id)", "ответ кому", "никнейм", "имя", "текст", "дата", "лайки"],
        ws_a: ["никнейм", "ссылка на профиль", "комментариев всего", "постов", "аккаунтов", "под какими аккаунтами"],
        ws_s: ["аккаунт", "ссылка на пост", "комментариев по данным Instagram", "собрано строк", "из них ответов", "статус", "когда собрано", "примечание"],
    }
    for ws, cols in heads.items():
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True)

    def append(ws, vals):
        ws.append(vals)
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":
                cell.data_type = "s"

    authors = defaultdict(lambda: {"n": 0, "posts": set(), "acc": set()})
    total = 0
    for p in sorted(posts.values(), key=lambda p: (p.get("account") or "", p["url"])):
        rows = sorted(p.get("rows", []), key=lambda r: r.get("ts") or 0)
        kids = defaultdict(list)
        for r in rows:
            if r["type"] == "ответ":
                kids[r["parent_id"]].append(r)
        ordered = []
        for r in rows:
            if r["type"] == "комментарий":
                ordered.append(r); ordered += kids.pop(r["id"], [])
        for rest in kids.values():
            ordered += rest
        seen, n_ans = set(), 0
        for r in ordered:
            if r["id"] in seen:
                continue
            seen.add(r["id"]); n_ans += r["type"] == "ответ"
            prof = f"https://www.instagram.com/{r['user']}/" if r["user"] else ""
            text = clean(r["text"])
            append(ws_c, [p["url"], r["user"], prof, text, date(r.get("ts"))])
            append(ws_d, [p.get("account"), p["url"], r["id"], r["type"], r.get("parent_id") or None,
                          r.get("parent_user") or None, r["user"], clean(r.get("name")), text, date(r.get("ts")), r.get("likes")])
            if r["user"]:
                a = authors[r["user"]]; a["n"] += 1; a["posts"].add(p["url"]); a["acc"].add(p.get("account") or "")
        total += len(seen)
        append(ws_s, [p.get("account"), p["url"], p.get("expected"), len(seen), n_ans,
                      STATUS.get(p.get("status"), p.get("status")), (p.get("collected_at") or "")[:16].replace("T", " "), clean(p.get("note"))])
    for u, a in sorted(authors.items(), key=lambda kv: (-kv[1]["n"], kv[0])):
        append(ws_a, [u, f"https://www.instagram.com/{u}/", a["n"], len(a["posts"]), len(a["acc"]), ", ".join(sorted(a["acc"]))])
    for ws, widths, wrap in ((ws_c, {"A": 45, "B": 26, "C": 45, "D": 80, "E": 18}, "D"),
                             (ws_d, {"A": 22, "B": 45, "C": 20, "D": 13, "E": 20, "F": 22, "G": 26, "H": 28, "I": 80, "J": 18, "K": 8}, "I"),
                             (ws_a, {"A": 26, "B": 45, "C": 14, "D": 10, "E": 14, "F": 40}, None),
                             (ws_s, {"A": 22, "B": 45, "C": 16, "D": 14, "E": 14, "F": 30, "G": 18, "H": 60}, None)):
        for col, w in widths.items():
            ws.column_dimensions[col].width = w
        if wrap:
            for cell in ws[wrap][1:]:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    out = Path(files[0]).parent / f"comments_browser_{datetime.now(ALMATY):%Y%m%d_%H%M}.xlsx"
    wb.save(out)
    print(f"Строк (комментарии + ответы): {total}\nГотово: {out}")

if __name__ == "__main__":
    main(sys.argv[1:])
