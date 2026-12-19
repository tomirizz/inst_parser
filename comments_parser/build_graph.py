#!/usr/bin/env python3
"""
Черновой граф «аккаунт → пост → автор комментария» (бонус, заготовка к этапу 3).

Вход: Excel с листом «Посты» (аккаунт, ссылка на пост) и Excel с листом «Комментарии»
(можно один и тот же файл). Выход:
  graph.html    — интерактивный граф, открыть в браузере (узлы двигаются, наводите мышь);
  graph.graphml — тот же граф для Gephi / yEd;
  top_authors.csv — авторы, которые комментируют больше всего и под многими аккаунтами.

Пример:
  python build_graph.py --posts posts.xlsx --comments comments.xlsx --out graph
"""
import argparse
import csv
import html
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import load_workbook

from parse_comments import normalize_post_url, shortcode_of


VIS_URL = "https://unpkg.com/vis-network@9.1.9/standalone/umd/vis-network.min.js"
VIS_SRI = "sha384-yxKDWWf0wwdUj/gPeuL11czrnKFQROnLgY8ll7En9NYoXibgg3C6NK/UDHNtUgWJ"


def read_sheet(path, name):
    if not Path(path).exists():
        raise SystemExit(f"Нет файла {path}")
    wb = load_workbook(path, read_only=True, data_only=True)
    if name not in wb.sheetnames:
        raise SystemExit(f"В {Path(path).name} нет листа «{name}». Есть: {wb.sheetnames}")
    rows = wb[name].iter_rows(values_only=True)
    first = next(rows, None)
    if first is None:
        raise SystemExit(f"Лист «{name}» в {Path(path).name} пустой")
    header = [str(h or "").strip().lower() for h in first]
    width = len(header)
    # короткие строки (пустые ячейки в конце) дополняем, чтобы r[i] не падал
    return header, [tuple(r) + (None,) * (width - len(r)) for r in rows if r and any(r)]


def col(header, *needles):
    for i, h in enumerate(header):
        if all(n in h for n in needles):
            return i
    raise SystemExit(f"Не нашёл колонку {needles} в {header}")


ORPHAN = "(нет в «Посты»)"


def norm_account(v):
    """' @Akordapress', 'https://www.instagram.com/akordapress/' → 'akordapress'."""
    v = str(v or "").strip()
    if "instagram.com/" in v:
        v = v.split("instagram.com/", 1)[1].split("?")[0].strip("/").split("/")[0]
    return v.lstrip("@").strip().lower()


def xml_attr(v):
    return escape(v, {'"': "&quot;"})


def js_json(v):
    """JSON внутри <script>: «</» нельзя оставлять как есть."""
    return json.dumps(v, ensure_ascii=False).replace("</", "<\\/")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--posts", required=True, help="Excel с листом «Посты»")
    ap.add_argument("--comments", required=True, help="Excel с листом «Комментарии»")
    ap.add_argument("--out", default="graph", help="префикс выходных файлов")
    ap.add_argument("--min-comments", type=int, default=1,
                    help="показывать в HTML только авторов с ≥N комментариями (для больших данных)")
    ap.add_argument("--inline-js", metavar="vis-network.min.js",
                    help="встроить библиотеку из локального файла (для сети без доступа к unpkg.com)")
    args = ap.parse_args()

    h, posts = read_sheet(args.posts, "Посты")
    c_acc = col(h, "аккаунт")
    try:
        c_url = col(h, "ссылка", "пост")
    except SystemExit:
        c_url = col(h, "ссылка")
    post_account = {}
    for r in posts:
        if r[c_url]:
            post_account[normalize_post_url(str(r[c_url]))] = norm_account(r[c_acc])

    h, comments = read_sheet(args.comments, "Комментарии")
    k_url, k_user = col(h, "ссылка", "пост"), col(h, "никнейм")

    post_author = Counter()          # (post, author) -> число комментариев
    author_accounts = defaultdict(set)
    author_total = Counter()
    orphan_posts = set()
    for r in comments:
        url, user = normalize_post_url(str(r[k_url] or "")), str(r[k_user] or "").strip()
        if not url or not user:
            continue
        acc = post_account.get(url)
        if acc is None:
            orphan_posts.add(url)
            acc = ORPHAN
            post_account[url] = acc
        post_author[(url, user)] += 1
        if acc != ORPHAN:  # «нет в Посты» — не аккаунт, не завышаем «под сколькими аккаунтами»
            author_accounts[user].add(acc)
        author_total[user] += 1

    accounts = sorted(set(post_account.values()))
    used_posts = sorted({p for p, _ in post_author} | set(post_account))

    # ---- GraphML
    gml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
           '<key id="type" for="node" attr.name="type" attr.type="string"/>',
           '<key id="label" for="node" attr.name="label" attr.type="string"/>',
           '<key id="w" for="edge" attr.name="weight" attr.type="int"/>',
           '<graph edgedefault="directed">']
    def node(nid, typ, label):
        gml.append(f'<node id="{xml_attr(nid)}"><data key="type">{typ}</data>'
                   f'<data key="label">{escape(label)}</data></node>')
    for a in accounts:
        node("acc:" + a, "account", a)
    for p in used_posts:
        node("post:" + p, "post", shortcode_of(p) or p)
    for u in author_total:
        node("user:" + u, "author", u)
    for p in used_posts:
        gml.append(f'<edge source="{xml_attr("acc:" + post_account[p])}" target="{xml_attr("post:" + p)}">'
                   f'<data key="w">1</data></edge>')
    for (p, u), n in post_author.items():
        gml.append(f'<edge source="{xml_attr("post:" + p)}" target="{xml_attr("user:" + u)}">'
                   f'<data key="w">{n}</data></edge>')
    gml += ["</graph>", "</graphml>"]
    Path(args.out + ".graphml").write_text("\n".join(gml), encoding="utf-8")

    # ---- топ авторов
    with open(args.out + "_top_authors.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["никнейм", "ссылка на профиль", "комментариев", "под сколькими аккаунтами", "аккаунты"])
        for u, n in sorted(author_total.items(), key=lambda x: (-len(author_accounts[x[0]]), -x[1])):
            w.writerow([u, f"https://www.instagram.com/{u}/", n, len(author_accounts[u]),
                        ", ".join(sorted(author_accounts[u]))])

    # ---- HTML (vis-network)
    keep = {u for u, n in author_total.items() if n >= args.min_comments}
    nodes, edges = [], []
    for a in accounts:
        nodes.append({"id": "acc:" + a, "label": "@" + a, "group": "account", "size": 30})
    for p in used_posts:
        nodes.append({"id": "post:" + p, "label": shortcode_of(p) or p, "group": "post", "size": 12,
                      "title": p})
        edges.append({"from": "acc:" + post_account[p], "to": "post:" + p})
    for u in keep:
        nodes.append({"id": "user:" + u, "label": u, "group": "author",
                      "size": 6 + min(author_total[u], 20),
                      "title": f"{u}: {author_total[u]} комм., аккаунтов {len(author_accounts[u])}"})
    for (p, u), n in post_author.items():
        if u in keep:
            edges.append({"from": "post:" + p, "to": "user:" + u, "value": n})
    if args.inline_js:
        js = re.sub(r"</(script)", r"<\\/\1", Path(args.inline_js).read_text(encoding="utf-8"), flags=re.I)
        vis_tag = "<script>" + js + "</script>"
    else:
        vis_tag = f'<script src="{VIS_URL}" integrity="{VIS_SRI}" crossorigin="anonymous"></script>'
    if len(keep) > 3000:
        print(f"Внимание: в HTML {len(keep)} авторов — браузер будет тормозить. "
              f"Попробуйте --min-comments 2 или 3.")
    page = f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<title>Граф: аккаунт → пост → автор комментария</title>
{vis_tag}
<style>body{{margin:0;font-family:sans-serif}}#g{{width:100vw;height:93vh}}
#info{{padding:6px 10px;font-size:14px}}</style></head><body>
<div id="info">Аккаунтов: {len(accounts)} · постов: {len(used_posts)} · авторов: {len(author_total)}
(показано {len(keep)}) · связей пост→автор: {len(post_author)}.
<b style="color:#d62728">●</b> аккаунт <b style="color:#1f77b4">●</b> пост <b style="color:#2ca02c">●</b> автор</div>
<div id="g"></div><script>
if (typeof vis === 'undefined') {{
  document.getElementById('g').textContent = 'Не загрузилась библиотека vis-network (нет доступа к unpkg.com). '
    + 'Запустите build_graph.py с --inline-js vis-network.min.js или откройте graph.graphml в Gephi.';
  throw new Error('vis-network not loaded');
}}
const nodes = new vis.DataSet({js_json(nodes)});
const edges = new vis.DataSet({js_json(edges)});
new vis.Network(document.getElementById('g'), {{nodes, edges}}, {{
  groups: {{account: {{color: '#d62728', shape: 'dot'}}, post: {{color: '#1f77b4', shape: 'dot'}},
           author: {{color: '#2ca02c', shape: 'dot'}}}},
  edges: {{arrows: 'to', color: {{opacity: 0.4}}, smooth: false}},
  physics: {{solver: 'forceAtlas2Based', stabilization: {{iterations: 300}}}},
  interaction: {{hover: true, tooltipDelay: 100}}
}});
</script></body></html>"""
    Path(args.out + ".html").write_text(page, encoding="utf-8")

    print(f"Аккаунтов {len(accounts)}, постов {len(used_posts)}, авторов {len(author_total)}, "
          f"связей пост→автор {len(post_author)}")
    multi = sum(1 for u in author_accounts if len(author_accounts[u]) > 1)
    print(f"Авторов, комментирующих под 2+ аккаунтами: {multi}")
    if orphan_posts:
        print(f"Внимание: {len(orphan_posts)} постов из «Комментарии» нет в «Посты» "
              f"(ссылки не совпали?), например {next(iter(orphan_posts))}")
    print(f"Файлы: {args.out}.html, {args.out}.graphml, {args.out}_top_authors.csv")


if __name__ == "__main__":
    main()
