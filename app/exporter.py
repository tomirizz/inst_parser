"""Экспорт: Excel (листы «Посты», «Комментарии», «Авторы», «Деструктив»), GraphML для Gephi."""
from __future__ import annotations

import io
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill

from . import destructive, store

COMMENT_HEADERS = ["ссылка на пост", "никнейм автора комментария", "ссылка на профиль автора",
                   "текст комментария", "дата комментария"]
POST_HEADERS = ["аккаунт", "ссылка на пост", "дата публикации", "текст поста",
                "количество лайков", "количество комментариев"]


def fmt(ts: str, tz: float) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return ts
    return dt.astimezone(timezone(timedelta(hours=tz))).strftime("%Y-%m-%d %H:%M")


def _sheet(wb, title, headers, widths):
    ws = wb.create_sheet(title)
    ws.append(headers)
    fill = PatternFill("solid", fgColor="E9EBEF")
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = fill
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w
    ws.freeze_panes = "A2"
    return ws


def build_xlsx(tz: float = 5, extended: bool = True, wide: bool = False) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    posts = store.all_posts()
    comments = store.all_comments_for_export()

    ws = _sheet(wb, "Посты", POST_HEADERS, (24, 45, 18, 80, 14, 16))
    for p in posts:
        ws.append([p["account"] or "", p["url"], fmt(p["ts"] or "", tz), p["caption"] or "",
                   p["likes"], p["comments_count"]])
    ws.auto_filter.ref = ws.dimensions

    # ровно 5 колонок из шаблона задания
    ws = _sheet(wb, "Комментарии", COMMENT_HEADERS, (45, 26, 45, 80, 18))
    for c in comments:
        u = c["username"] or ""
        ws.append([c["post_url"], u, f"https://www.instagram.com/{u}/" if u else "", c["text"] or "", fmt(c["ts"] or "", tz)])
    for row in ws.iter_rows(min_row=2, min_col=4, max_col=4):
        for cell in row:
            cell.alignment = Alignment(wrap_text=False)
    ws.auto_filter.ref = ws.dimensions

    if extended:
        ws = _sheet(wb, "Комментарии (подробно)",
                    ["аккаунт", "ссылка на пост", "id комментария", "тип", "ответ на (id)", "ответ кому",
                     "никнейм", "имя", "текст", "дата", "лайки"], (22, 45, 20, 12, 20, 22, 24, 24, 70, 18, 8))
        for c in comments:
            ws.append([c["account"] or "", c["post_url"], c["id"], "ответ" if c["parent_id"] else "комментарий",
                       c["parent_id"] or "", c["reply_to"] or "", c["username"], c["full_name"] or "",
                       c["text"] or "", fmt(c["ts"] or "", tz), c["likes"]])
        ws.auto_filter.ref = ws.dimensions

        total, accs, posts_by = Counter(), defaultdict(set), defaultdict(set)
        for c in comments:
            u = c["username"]
            if not u:
                continue
            total[u] += 1
            accs[u].add(c["account"] or "(неизвестно)")
            posts_by[u].add(c["post_url"])
        ws = _sheet(wb, "Авторы", ["никнейм", "ссылка на профиль", "комментариев", "постов",
                                   "под сколькими аккаунтами", "аккаунты"], (26, 45, 14, 10, 22, 60))
        for u, n in sorted(total.items(), key=lambda x: (-len(accs[x[0]]), -x[1])):
            ws.append([u, f"https://www.instagram.com/{u}/", n, len(posts_by[u]), len(accs[u]), ", ".join(sorted(accs[u]))])
        ws.auto_filter.ref = ws.dimensions

    _destructive_sheet(wb, tz, wide)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _destructive_sheet(wb, tz: float, wide: bool):
    """Этап 3: лист «Деструктив» (7 колонок задания + аккаунт и дата). Без словаря листа нет."""
    try:
        if destructive.dictionary() is None:
            return
        rows = destructive.scan(wide)
    except destructive.DictError:
        return
    ws = _sheet(wb, "Деструктив", destructive.HEADERS + ["аккаунт", "дата комментария"],
                (45, 26, 45, 80, 26, 16, 22, 22, 18))
    for r in rows:
        vals = [r["post_url"], r["username"], r["profile"], r["text"], r["keywords"], r["category"],
                r["confirm"], r["account"], fmt(r["ts"], tz)]
        ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in vals])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.data_type = "s"
    ws.auto_filter.ref = ws.dimensions


def build_graphml() -> str:
    g = store.graph_data()
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
           '<key id="type" for="node" attr.name="type" attr.type="string"/>',
           '<key id="label" for="node" attr.name="label" attr.type="string"/>',
           '<key id="n" for="node" attr.name="comments" attr.type="int"/>',
           '<key id="kind" for="edge" attr.name="kind" attr.type="string"/>',
           '<key id="w" for="edge" attr.name="weight" attr.type="int"/>',
           '<graph edgedefault="directed">']

    def node(i, t, label, n=0):
        out.append(f'<node id="{escape(i)}"><data key="type">{t}</data><data key="label">{escape(label)}</data>'
                   f'<data key="n">{n}</data></node>')

    def edge(a, b, kind, w):
        out.append(f'<edge source="{escape(a)}" target="{escape(b)}"><data key="kind">{kind}</data>'
                   f'<data key="w">{w}</data></edge>')

    for a in g["accounts"]:
        node("acc:" + a["id"], "account", "@" + a["id"])
    for p in g["posts"]:
        node("post:" + p["id"], "post", p["shortcode"], p["n"])
        edge("acc:" + p["account"], "post:" + p["id"], "published", 1)
    for u in g["authors"]:
        node("user:" + u["id"], "author", u["id"], u["n"])
    for e in g["post_author"]:
        edge("post:" + e["post"], "user:" + e["author"], "commented", e["w"])
    for e in g["replies"]:
        edge("user:" + e["from"], "user:" + e["to"], "replied", e["w"])
    out += ["</graph>", "</graphml>"]
    return "\n".join(out)
