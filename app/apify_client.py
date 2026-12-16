"""Тонкий клиент Apify + нормализация ответов сборщиков Instagram.

Токен берётся из переменной окружения APIFY_TOKEN или из файла .env в корне проекта
(файл создаётся интерфейсом, права 600). В код токен не вшивается.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

import httpx

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
API = "https://api.apify.com/v2"

POSTS_ACTOR = "apify~instagram-post-scraper"

# Сборщики комментариев. Ключ = то, что выбирают в интерфейсе.
ENGINES = {
    "official": {
        "actor": "apify~instagram-comment-scraper",
        "title": "apify официальный — работает на бесплатном плане (до 15 комм. на пост, без ответов)",
    },
    "apidojo": {
        "actor": "apidojo~instagram-comments-scraper-api",
        "title": "apidojo — с ответами, только платный план Apify (на бесплатном отдаёт 10 комментариев, потом заглушки)",
    },
    "supreme": {
        "actor": "supreme_coder~instagram-comments-scraper",
        "title": "supreme_coder ($0.001 за комментарий; бывает медленным)",
    },
}


def comments_input(engine: str, urls: list[str], max_comments: int, replies: bool, max_replies: int) -> dict:
    if engine == "apidojo":
        return {"startUrls": urls, "maxCommentsPerPost": max_comments,
                "maxRepliesPerComment": max_replies if replies else 0, "deduplicateResults": True}
    if engine == "official":
        d = {"directUrls": urls, "resultsLimit": max_comments}
        if replies:
            d["includeNestedComments"] = True
        return d
    return {"urls": urls, "limitPerSource": max_comments, "scrapeReplies": replies,
            "maxRepliesPerComment": max_replies, "repliesDepthLimit": 1}


# ------------------------------------------------------------------ токен

def get_token() -> str:
    tok = os.environ.get("APIFY_TOKEN", "").strip()
    if tok:
        return tok
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("APIFY_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def save_token(token: str) -> None:
    lines = []
    if ENV_FILE.exists():
        lines = [l for l in ENV_FILE.read_text(encoding="utf-8").splitlines()
                 if not l.strip().startswith("APIFY_TOKEN=")]
    lines.append(f"APIFY_TOKEN={token.strip()}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(ENV_FILE, 0o600)
    os.environ["APIFY_TOKEN"] = token.strip()


# ------------------------------------------------------------------ ссылки

_SHORTCODE_RE = re.compile(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)")


def shortcode_of(url: str | None):
    m = _SHORTCODE_RE.search(url or "")
    return m.group(1) if m else None


def normalize_post_url(url: str | None) -> str:
    url = (url or "").strip()
    code = shortcode_of(url)
    if not code:
        return url.split("?")[0].split("#")[0]
    return f"https://www.instagram.com/p/{code}/"


def clean_username(s: str | None) -> str:
    s = (s or "").strip()
    m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", s)
    if m:
        s = m.group(1)
    return s.lstrip("@").strip().strip("/").lower()


# ------------------------------------------------------------------ даты

def to_utc_iso(value) -> str:
    if value in (None, ""):
        return ""
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            v = int(value)
            if v > 10**11:  # миллисекунды
                v //= 1000
            dt = datetime.fromtimestamp(v, tz=timezone.utc)
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        return ""


# ------------------------------------------------------------------ Apify

class ApifyError(RuntimeError):
    pass


class Apify:
    current_run: str | None = None
    last_cost: float = 0.0

    def __init__(self, token: str):
        if not token:
            raise ApifyError("Нет токена Apify. Укажите его в «Настройках».")
        self.http = httpx.Client(base_url=API, timeout=60,
                                 headers={"Authorization": f"Bearer {token}"})

    def _check(self, r: httpx.Response):
        if r.status_code in (401, 403):
            raise ApifyError(f"Apify отклонил токен ({r.status_code}). Проверьте токен в «Настройках».")
        if r.status_code == 402 or (r.status_code >= 400 and "usage" in r.text.lower()):
            raise ApifyError("Похоже, закончились кредиты Apify. Уже собранное сохранено, "
                             "запуск можно повторить позже — готовые посты не перекачиваются.")
        if r.status_code >= 400:
            raise ApifyError(f"Apify {r.status_code}: {r.text[:300]}")
        return r.json()

    def me(self) -> dict:
        return self._check(self.http.get("/users/me"))["data"]

    def limits(self) -> dict:
        """Расход за текущий месяц и месячный лимит аккаунта Apify."""
        return self._check(self.http.get("/users/me/limits"))["data"]

    def start(self, actor: str, payload: dict, max_charge_usd: float | None = None) -> dict:
        params = {}
        if max_charge_usd:
            params["maxTotalChargeUsd"] = max_charge_usd
        return self._check(self.http.post(f"/acts/{actor}/runs", params=params, json=payload))["data"]

    def run(self, run_id: str) -> dict:
        return self._check(self.http.get(f"/actor-runs/{run_id}"))["data"]

    def abort(self, run_id: str) -> None:
        try:
            self.http.post(f"/actor-runs/{run_id}/abort")
        except httpx.HTTPError:
            pass

    def dataset_count(self, ds_id: str) -> int:
        try:
            return int(self._check(self.http.get(f"/datasets/{ds_id}"))["data"].get("itemCount") or 0)
        except (ApifyError, httpx.HTTPError):
            return 0

    def items(self, ds_id: str) -> list:
        out, offset = [], 0
        while True:
            r = self.http.get(f"/datasets/{ds_id}/items",
                              params={"clean": "true", "format": "json", "offset": offset, "limit": 1000})
            batch = self._check(r)
            out.extend(batch)
            if len(batch) < 1000:
                return out
            offset += 1000

    def run_and_wait(self, actor: str, payload: dict, *, on_tick: Callable[[str, int], None],
                     should_stop: Callable[[], bool], max_charge_usd: float | None = None,
                     poll: float = 4.0) -> list:
        run = self.start(actor, payload, max_charge_usd)
        rid, ds = run["id"], run["defaultDatasetId"]
        self.current_run = rid
        while True:
            if should_stop():
                self.abort(rid)
                raise ApifyError("Остановлено пользователем.")
            run = self.run(rid)
            status = run.get("status")
            on_tick(status, self.dataset_count(ds))
            if status in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
                break
            time.sleep(poll)
        items = self.items(ds)
        # некоторые сборщики (apidojo) кладут ответы в отдельный именованный датасет
        extra = ((run.get("storageIds") or {}).get("datasets") or {})
        for name, other in extra.items():
            if other and other != ds:
                items.extend(self.items(other))
        self.current_run = None
        self.last_cost = float(run.get("usageTotalUsd") or 0)
        if status != "SUCCEEDED" and not items:
            raise ApifyError(f"Запуск {actor} завершился со статусом {status}.")
        return items


# ------------------------------------------------------------------ нормализация

def _first(d: dict, *keys):
    for k in keys:
        cur = d
        for part in k.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur not in (None, ""):
            return cur
    return None


_COMMENT_ID_RE = re.compile(r"/c/(\d+)")
_REPLY_URL_RE = re.compile(r"/c/([^/?]+)/r/([^/?]+)")


def normalize_post(item: dict) -> dict | None:
    url = _first(item, "url", "postUrl", "inputUrl")
    code = _first(item, "shortCode", "shortcode", "code") or shortcode_of(url)
    if not code:
        return None
    return {
        "url": f"https://www.instagram.com/p/{code}/",
        "shortcode": code,
        "account": clean_username(_first(item, "ownerUsername", "owner.username", "username")),
        "ts": to_utc_iso(_first(item, "timestamp", "takenAt", "taken_at", "date")),
        "caption": (_first(item, "caption", "text") or "")[:4000],
        "likes": _first(item, "likesCount", "likeCount", "like_count"),
        "comments_count": _first(item, "commentsCount", "commentCount", "comment_count"),
    }


def iter_comments(items: Iterable, fallback_post: str | None = None):
    """Плоский поток комментариев и ответов из ответа любого из сборщиков.
    Ответы бывают вложенными (replies / childComments) или отдельными строками с parent id."""
    seen = set()

    def walk(c, parent_id=None, post_url=None):
        if not isinstance(c, dict) or c.get("error") or c.get("errorDescription"):
            return
        cid = str(_first(c, "id", "pk", "commentId", "comment_id", "node.id") or "")
        p_url = _first(c, "postUrl", "post_url", "inputSource", "inputUrl", "sourceUrl", "commentUrl", "url", "post.url")
        p_code = _first(c, "postShortcode", "postId", "shortCode", "shortcode", "media_code", "post.shortcode")
        if p_code and (str(p_code).isdigit() or not re.fullmatch(r"[A-Za-z0-9_-]{5,20}", str(p_code))):
            p_code = None
        post = normalize_post_url(p_url) if shortcode_of(p_url) else (
            f"https://www.instagram.com/p/{p_code}/" if p_code else (post_url or fallback_post))
        parent = parent_id or _first(c, "parentCommentId", "parent_comment_id", "parentId", "parent_id",
                                     "replied_to_comment_id", "repliedToCommentId", "replyToCommentId",
                                     "parentComment.id")
        if not parent:
            m = _REPLY_URL_RE.search(_first(c, "commentUrl") or "")
            parent = m.group(1) if m else None
        if not parent:
            pcu = _first(c, "parentCommentUrl")
            m = _COMMENT_ID_RE.search(pcu or "")
            parent = m.group(1) if m else None
        user = clean_username(_first(c, "ownerUsername", "owner.username", "username", "user.username",
                                     "author.username", "authorUsername", "node.owner.username"))
        text = _first(c, "text", "message", "comment", "content", "node.text") or ""
        key = cid or (user, text, _first(c, "timestamp"))
        if parent and str(parent) == cid:
            parent = None
        if key not in seen and (user or text):
            seen.add(key)
            yield {
                "id": cid or f"h{abs(hash(key))}",
                "post_url": post or "",
                "parent_id": str(parent) if parent else None,
                "username": user,
                "full_name": _first(c, "owner.full_name", "ownerFullName", "user.fullName", "user.full_name", "fullName") or "",
                "text": str(text).strip(),
                "ts": to_utc_iso(_first(c, "timestamp", "created_at", "createdAt", "created_at_utc",
                                        "takenAt", "date", "node.created_at")),
                "likes": _first(c, "likesCount", "likeCount", "like_count", "comment_like_count") or 0,
            }
        for k in ("replies", "childComments", "child_comments", "preview_child_comments"):
            for r in c.get(k) or []:
                yield from walk(r, parent_id=cid or None, post_url=post)

    for it in items or []:
        yield from walk(it)


def save_raw(kind: str, items: list) -> Path:
    raw = ROOT / "data" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    p = raw / f"{kind}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json"
    p.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return p
