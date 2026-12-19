"""Локальный веб-интерфейс парсера комментариев.

Запуск из корня проекта:  python3 -m app.server   → http://127.0.0.1:8765
Сервер слушает только 127.0.0.1 (доступен лишь с этого компьютера).
"""
from __future__ import annotations

import re
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import destructive, exporter, jobs, store
from .apify_client import ENGINES, ROOT, Apify, ApifyError, clean_username, get_token, normalize_post_url, save_token

STATIC = Path(__file__).parent / "static"
DEFAULT_ACCOUNTS = ROOT / "Аккаунты_АФМ.xlsx"

@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield


app = FastAPI(title="Комментарии АФМ", lifespan=lifespan)


@app.middleware("http")
async def no_cache(request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def _startup():
    store.conn().close()
    if DEFAULT_ACCOUNTS.exists() and store.stats()["accounts"] == 0:
        try:
            store.import_accounts_xlsx(DEFAULT_ACCOUNTS)
        except Exception as e:  # noqa
            print("Не удалось импортировать аккаунты:", e)


# ------------------------------------------------------------------ статус и настройки

@app.get("/api/status")
def status():
    tok = get_token()
    return {"token": bool(tok), "token_hint": (tok[:10] + "…" + tok[-4:]) if tok else "",
            "stats": store.stats(), "last_run": store.last_run(),
            "engines": {k: v["title"] for k, v in ENGINES.items()}}


class TokenIn(BaseModel):
    token: str


@app.post("/api/settings/token")
def set_token(body: TokenIn):
    tok = body.token.strip()
    if not tok.startswith("apify_api_"):
        raise HTTPException(400, "Токен Apify начинается с apify_api_")
    try:
        me = Apify(tok).me()
    except ApifyError as e:
        raise HTTPException(400, str(e))
    save_token(tok)
    return {"ok": True, "user": me.get("username"), "plan": (me.get("plan") or {}).get("id")}


@app.get("/api/settings/check")
def check_token():
    try:
        me = Apify(get_token()).me()
        return {"ok": True, "user": me.get("username"), "plan": (me.get("plan") or {}).get("id")}
    except ApifyError as e:
        return {"ok": False, "error": str(e)}


@app.get("/api/apify/usage")
def apify_usage():
    """Расход Apify за текущий месяц и месячный лимит — чтобы видеть остаток до запуска."""
    try:
        client = Apify(get_token())
        d = client.limits()
        plan = (client.me().get("plan") or {}).get("id") or ""
    except ApifyError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:  # noqa — нет сети и т. п.
        return {"ok": False, "error": f"Apify недоступен: {e}"}
    used = float((d.get("current") or {}).get("monthlyUsageUsd") or 0)
    limit = float((d.get("limits") or {}).get("maxMonthlyUsageUsd") or 0)
    cycle = d.get("monthlyUsageCycle") or {}
    return {"ok": True, "plan": plan, "used": round(used, 4), "limit": limit, "left": round(max(0.0, limit - used), 4) if limit else None,
            "cycle_end": cycle.get("endAt")}


# ------------------------------------------------------------------ аккаунты

@app.get("/api/accounts")
def accounts():
    return store.accounts()


class AccountIn(BaseModel):
    username: str
    title: str = ""
    sphere: str = ""


@app.post("/api/accounts")
def add_account(body: AccountIn):
    user = clean_username(body.username)
    if not re.fullmatch(r"[a-z0-9._]{1,30}", user):
        raise HTTPException(400, "Ник Instagram: до 30 символов, только латиница, цифры, точка и подчёркивание.")
    return store.add_account(user, body.title, body.sphere)


async def _tmp(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "f.xlsx").suffix or ".xlsx"
    f = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    f.write(await upload.read())
    f.close()
    return Path(f.name)


@app.post("/api/accounts/import")
async def import_accounts(file: UploadFile = File(...)):
    p = await _tmp(file)
    try:
        return {"imported": store.import_accounts_xlsx(p)}
    finally:
        p.unlink(missing_ok=True)


@app.post("/api/links/from-xlsx")
async def links_from_xlsx(file: UploadFile = File(...)):
    p = await _tmp(file)
    try:
        return {"links": store.read_post_links_xlsx(p)}
    finally:
        p.unlink(missing_ok=True)


# ------------------------------------------------------------------ задачи

class JobIn(BaseModel):
    accounts: list[str] = []
    links: list[str] = []
    link_account: str = ""
    posts_per_account: int = 10
    newer_than: str = ""
    skip_pinned: bool = True
    engine: str = "official"
    max_comments: int = 50
    replies: bool = True
    max_replies: int = 10
    batch: int = 5
    force: bool = False
    max_charge_usd: float = 0
    budget_usd: float = 0


@app.post("/api/job")
def start_job(body: JobIn):
    if not get_token():
        raise HTTPException(400, "Сначала укажите токен Apify в «Настройках».")
    if body.engine not in ENGINES:
        raise HTTPException(400, "Неизвестный сборщик")
    for value, lo, hi, name in ((body.posts_per_account, 1, 500, "Постов с аккаунта"),
                                (body.max_comments, 1, 5000, "Комментариев с поста"),
                                (body.max_replies, 0, 200, "Ответов на комментарий")):
        if not lo <= value <= hi:
            raise HTTPException(400, f"«{name}»: допустимо от {lo} до {hi}.")
    if body.budget_usd < 0:
        raise HTTPException(400, "Лимит расхода не может быть отрицательным.")
    try:
        job = jobs.start(body.model_dump())
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return job.snapshot()


@app.get("/api/job")
def job_status():
    j = jobs.current()
    return j.snapshot() if j else {"state": "idle"}


@app.post("/api/job/stop")
def job_stop():
    j = jobs.current()
    if j and j.state == "running":
        j.stop()
    return {"ok": True}


# ------------------------------------------------------------------ данные

@app.get("/api/comments")
def comments(q: str = "", account: str = "", post: str = "", author: str = "", offset: int = 0, limit: int = 100):
    return store.comments_page(q, account, post, author, offset, min(limit, 500))


@app.get("/api/posts")
def posts():
    return store.all_posts()


@app.get("/api/graph")
def graph():
    return store.graph_data()


@app.post("/api/data/clear")
def clear():
    j = jobs.current()
    if j and j.state == "running":
        raise HTTPException(409, "Идёт сбор — сначала остановите его.")
    store.clear_all()
    return {"ok": True}


# ------------------------------------------------------------------ этап 3: деструктив

@app.get("/api/destructive")
def destructive_list(wide: bool = False, category: str = "", account: str = "", q: str = "",
                     offset: int = 0, limit: int = 100):
    info = destructive.dict_info()
    if not info["ok"]:
        return {"dict": info, "summary": destructive.summary([]), "total": 0, "items": []}
    rows = destructive.scan(wide)
    summ = destructive.summary(rows)
    if category:
        rows = [r for r in rows if r["category"] == category]
    if account:
        rows = [r for r in rows if r["account"] == account]
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in r["text"].lower() or ql in r["username"].lower() or ql in r["keywords"]]
    rows.sort(key=lambda r: r["ts"], reverse=True)
    limit = min(limit, 500)
    return {"dict": info, "summary": summ, "total": len(rows), "items": rows[offset:offset + limit]}


@app.get("/api/destructive/dict")
def destructive_dict():
    return destructive.dict_info()


@app.post("/api/destructive/dict")
async def destructive_dict_upload(file: UploadFile = File(...)):
    p = await _tmp(file)
    try:
        return destructive.replace_dict(p)
    except destructive.DictError as e:
        raise HTTPException(400, str(e))
    finally:
        p.unlink(missing_ok=True)


# ------------------------------------------------------------------ экспорт

@app.get("/api/export/xlsx")
def export_xlsx(tz: float = 5, extended: bool = True, wide: bool = False):
    data = exporter.build_xlsx(tz, extended, wide)
    name = f"comments_{datetime.now():%Y-%m-%d_%H%M}.xlsx"
    exports = ROOT / "exports"
    exports.mkdir(exist_ok=True)
    (exports / name).write_bytes(data)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/export/graphml")
def export_graphml():
    return Response(exporter.build_graphml(), media_type="application/xml",
                    headers={"Content-Disposition": 'attachment; filename="comments_graph.graphml"'})


# ------------------------------------------------------------------ статика

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


def main():
    print("Откройте http://127.0.0.1:8765")
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")


if __name__ == "__main__":
    main()
