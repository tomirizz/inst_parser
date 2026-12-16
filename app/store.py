"""SQLite-хранилище: аккаунты, посты, комментарии. Файл data/comments.db."""
from __future__ import annotations

import sqlite3
import threading
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook

from .apify_client import ROOT, clean_username, normalize_post_url

import os
DB_PATH = Path(os.environ.get("COMMENTS_DB") or ROOT / "data" / "comments.db")
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  username TEXT PRIMARY KEY, title TEXT, sphere TEXT, owner TEXT, followers TEXT);
CREATE TABLE IF NOT EXISTS posts (
  url TEXT PRIMARY KEY, shortcode TEXT, account TEXT, ts TEXT, caption TEXT,
  likes INTEGER, comments_count INTEGER, scraped_at TEXT);
CREATE TABLE IF NOT EXISTS comments (
  id TEXT PRIMARY KEY, post_url TEXT, parent_id TEXT, username TEXT, full_name TEXT,
  text TEXT, ts TEXT, likes INTEGER);
CREATE INDEX IF NOT EXISTS ix_c_post ON comments(post_url);
CREATE INDEX IF NOT EXISTS ix_c_user ON comments(username);
CREATE INDEX IF NOT EXISTS ix_p_acc ON posts(account);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT, state TEXT,
  accounts INTEGER, posts INTEGER, added INTEGER, cost REAL, params TEXT);
"""


def conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


# ------------------------------------------------------------------ импорт аккаунтов

def import_accounts_xlsx(path: Path) -> int:
    """Лист «Аккаунты» (колонки «Орган», «Ник»/«Ссылка», «Сфера», «Ответственный», «Подписчики»)."""
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb["Аккаунты"] if "Аккаунты" in wb.sheetnames else wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = [str(h or "").strip().lower() for h in next(rows)]

    def idx(*needles):
        for i, h in enumerate(header):
            if any(n in h for n in needles):
                return i
        return None

    i_nick, i_link, i_title = idx("ник", "username", "аккаунт"), idx("ссылка", "url"), idx("орган", "назван")
    i_sphere, i_owner, i_fol = idx("сфера"), idx("ответствен"), idx("подписчик")
    n = 0
    with _lock, conn() as c:
        for r in rows:
            if not r:
                continue
            raw = (r[i_nick] if i_nick is not None else None) or (r[i_link] if i_link is not None else None)
            user = clean_username(str(raw or ""))
            if not user:
                continue
            get = lambda i: (str(r[i]).strip() if i is not None and i < len(r) and r[i] is not None else "")
            c.execute("INSERT INTO accounts VALUES (?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET "
                      "title=excluded.title, sphere=excluded.sphere, owner=excluded.owner, followers=excluded.followers",
                      (user, get(i_title), get(i_sphere), get(i_owner), get(i_fol)))
            n += 1
    return n


def read_post_links_xlsx(path: Path) -> list[str]:
    wb = load_workbook(path, read_only=True, data_only=True)
    links = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            for v in row:
                s = str(v or "")
                if "instagram.com/" in s and any(k in s for k in ("/p/", "/reel/", "/reels/", "/tv/")):
                    links.append(normalize_post_url(s))
    return list(dict.fromkeys(links))


# ------------------------------------------------------------------ запись

def add_account(username: str, title: str = "", sphere: str = "") -> dict:
    """Добавить аккаунт вручную. Если он уже есть — обновить название и сферу, когда они заданы."""
    with _lock, conn() as c:
        c.execute("INSERT INTO accounts(username,title,sphere,owner,followers) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(username) DO UPDATE SET "
                  "title=COALESCE(NULLIF(excluded.title,''),accounts.title), "
                  "sphere=COALESCE(NULLIF(excluded.sphere,''),accounts.sphere)",
                  (username, title.strip(), sphere.strip(), "", ""))
        return dict(c.execute("SELECT * FROM accounts WHERE username=?", (username,)).fetchone())


def add_run(started: str, finished: str, state: str, accounts: int, posts: int, added: int, cost: float, params: str):
    with _lock, conn() as c:
        c.execute("INSERT INTO runs(started,finished,state,accounts,posts,added,cost,params) VALUES (?,?,?,?,?,?,?,?)",
                  (started, finished, state, accounts, posts, added, cost, params))


def last_run() -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None


def ensure_account(username: str):
    with _lock, conn() as c:
        c.execute("INSERT OR IGNORE INTO accounts(username,title,sphere,owner,followers) VALUES (?,?,?,?,?)",
                  (username, "", "", "", ""))


def upsert_posts(posts: list[dict], scraped_at: str):
    with _lock, conn() as c:
        for p in posts:
            c.execute("""INSERT INTO posts VALUES (:url,:shortcode,:account,:ts,:caption,:likes,:comments_count,:sa)
              ON CONFLICT(url) DO UPDATE SET account=COALESCE(NULLIF(excluded.account,''),posts.account),
              ts=COALESCE(NULLIF(excluded.ts,''),posts.ts), caption=COALESCE(NULLIF(excluded.caption,''),posts.caption),
              likes=COALESCE(excluded.likes,posts.likes), comments_count=COALESCE(excluded.comments_count,posts.comments_count)""",
                      {**p, "sa": scraped_at})


def mark_post_scraped(url: str, scraped_at: str):
    with _lock, conn() as c:
        c.execute("INSERT OR IGNORE INTO posts(url,shortcode,account) VALUES (?,?,?)",
                  (url, url.rstrip("/").split("/")[-1], ""))
        c.execute("UPDATE posts SET scraped_at=? WHERE url=?", (scraped_at, url))


def upsert_comments(rows: list[dict]) -> int:
    with _lock, conn() as c:
        before = c.total_changes
        for r in rows:
            c.execute("""INSERT INTO comments VALUES (:id,:post_url,:parent_id,:username,:full_name,:text,:ts,:likes)
              ON CONFLICT(id) DO UPDATE SET text=excluded.text, likes=excluded.likes,
              parent_id=COALESCE(excluded.parent_id, comments.parent_id)""", r)
        return c.total_changes - before


def scraped_posts() -> set[str]:
    with conn() as c:
        return {r[0] for r in c.execute("SELECT url FROM posts WHERE scraped_at IS NOT NULL AND scraped_at<>''")}


def clear_all():
    with _lock, conn() as c:
        c.execute("DELETE FROM comments")
        c.execute("DELETE FROM posts")


# ------------------------------------------------------------------ чтение

def stats() -> dict:
    with conn() as c:
        one = lambda q: c.execute(q).fetchone()[0]
        return {
            "accounts": one("SELECT COUNT(*) FROM accounts"),
            "posts": one("SELECT COUNT(*) FROM posts"),
            "posts_scraped": one("SELECT COUNT(*) FROM posts WHERE scraped_at IS NOT NULL AND scraped_at<>''"),
            "comments": one("SELECT COUNT(*) FROM comments WHERE parent_id IS NULL"),
            "replies": one("SELECT COUNT(*) FROM comments WHERE parent_id IS NOT NULL"),
            "authors": one("SELECT COUNT(DISTINCT username) FROM comments"),
            "last_scraped": one("SELECT MAX(scraped_at) FROM posts WHERE scraped_at<>''"),
        }


def accounts() -> list[dict]:
    with conn() as c:
        q = """SELECT a.*, (SELECT COUNT(*) FROM posts p WHERE p.account=a.username) AS n_posts,
               (SELECT COUNT(*) FROM comments k JOIN posts p ON p.url=k.post_url WHERE p.account=a.username) AS n_comments,
               (SELECT MAX(p.scraped_at) FROM posts p WHERE p.account=a.username AND p.scraped_at<>'') AS last_scraped
               FROM accounts a ORDER BY a.title, a.username"""
        return [dict(r) for r in c.execute(q)]


def comments_page(q: str = "", account: str = "", post: str = "", author: str = "",
                  offset: int = 0, limit: int = 100) -> dict:
    where, args = [], []
    if q:
        where.append("(k.text LIKE ? OR k.username LIKE ?)")
        args += [f"%{q}%", f"%{q}%"]
    if account:
        where.append("p.account = ?"); args.append(account)
    if post:
        where.append("k.post_url = ?"); args.append(normalize_post_url(post))
    if author:
        where.append("k.username = ?"); args.append(author)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    with conn() as c:
        total = c.execute(f"SELECT COUNT(*) FROM comments k LEFT JOIN posts p ON p.url=k.post_url {w}", args).fetchone()[0]
        rows = c.execute(f"""SELECT k.*, p.account, par.username AS reply_to FROM comments k
              LEFT JOIN posts p ON p.url=k.post_url LEFT JOIN comments par ON par.id=k.parent_id
              {w} ORDER BY k.ts DESC LIMIT ? OFFSET ?""", args + [limit, offset]).fetchall()
    return {"total": total, "items": [dict(r) for r in rows]}


def all_comments_for_export() -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute("""SELECT k.*, p.account, par.username AS reply_to FROM comments k
              LEFT JOIN posts p ON p.url=k.post_url LEFT JOIN comments par ON par.id=k.parent_id
              ORDER BY p.account, k.post_url, COALESCE(k.parent_id, k.id), k.parent_id IS NOT NULL, k.ts""")]


def all_posts() -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute("""SELECT p.*, (SELECT COUNT(*) FROM comments k WHERE k.post_url=p.url) AS n_parsed
               FROM posts p ORDER BY p.account, p.ts DESC""")]


def graph_data() -> dict:
    """Агрегаты для графа: узлы аккаунтов/постов/авторов, рёбра пост→автор (вес, даты),
    рёбра автор→автор (ответы)."""
    with conn() as c:
        acc = {r["username"]: dict(r) for r in c.execute("SELECT * FROM accounts")}
        posts = {r["url"]: dict(r) for r in c.execute("SELECT url, shortcode, account, ts, caption, likes, comments_count FROM posts")}
        rows = c.execute("SELECT id, post_url, parent_id, username, ts FROM comments").fetchall()

    by_id = {r["id"]: r for r in rows}
    pa = defaultdict(lambda: {"w": 0, "first": "", "last": ""})
    replies = Counter()
    author_total, author_acc, author_posts = Counter(), defaultdict(set), defaultdict(set)
    post_n = Counter()
    for r in rows:
        u, p = r["username"], r["post_url"]
        if not u:
            continue
        account = (posts.get(p) or {}).get("account") or "(неизвестно)"
        e = pa[(p, u)]
        e["w"] += 1
        ts = r["ts"] or ""
        e["first"] = min(e["first"] or ts, ts) if ts else e["first"]
        e["last"] = max(e["last"], ts)
        author_total[u] += 1
        author_acc[u].add(account)
        author_posts[u].add(p)
        post_n[p] += 1
        par = by_id.get(r["parent_id"]) if r["parent_id"] else None
        if par is not None and par["username"] and par["username"] != u:
            replies[(u, par["username"])] += 1

    used_accounts = {(posts.get(p) or {}).get("account") or "(неизвестно)" for p in post_n} | \
                    {p.get("account") for p in posts.values() if p.get("account")}
    return {
        "accounts": [{"id": a, "title": (acc.get(a) or {}).get("title", ""), "sphere": (acc.get(a) or {}).get("sphere", "")}
                     for a in sorted(x for x in used_accounts if x)],
        "posts": [{"id": url, "shortcode": p.get("shortcode") or url, "account": p.get("account") or "(неизвестно)",
                   "ts": p.get("ts") or "", "caption": (p.get("caption") or "")[:280], "n": post_n.get(url, 0),
                   "likes": p.get("likes")} for url, p in posts.items() if post_n.get(url)],
        "authors": [{"id": u, "n": n, "accounts": sorted(author_acc[u]), "n_posts": len(author_posts[u])}
                    for u, n in author_total.items()],
        "post_author": [{"post": p, "author": u, **v} for (p, u), v in pa.items()],
        "replies": [{"from": a, "to": b, "w": n} for (a, b), n in replies.items()],
    }
