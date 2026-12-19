#!/usr/bin/env python3
"""
Этап 2. Парсер комментариев Instagram (с ответами) через Apify.

Берёт ссылки на посты (из листа «Посты» Excel-файла или из .txt, по ссылке в строке),
запускает сборщик apify/instagram-comment-scraper по каждому посту и пишет лист
«Комментарии»: ссылка на пост | никнейм | ссылка на профиль | текст | дата.

Токен Apify берётся ТОЛЬКО из переменной окружения APIFY_TOKEN (в код не вшивается).

Примеры:
  # тест на 2 постах, не больше 20 комментариев на пост
  python parse_comments.py --input posts.xlsx --output comments.xlsx --limit-posts 2 --max-comments 20

  # всё по своим постам
  python parse_comments.py --input posts.xlsx --output comments.xlsx --max-comments 300

  # без Apify, из уже сохранённых ответов (папка raw/) — бесплатно
  python parse_comments.py --input posts.xlsx --output comments.xlsx --offline

Сырые ответы Apify сохраняются в raw/<shortcode>.json. При повторном запуске пост,
для которого файл уже есть, повторно НЕ скачивается (кредиты не тратятся).
Чтобы перекачать пост, удалите его файл из raw/.

Нужен только openpyxl:  pip install openpyxl
"""
import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font

ACTOR_ID = "apify~instagram-comment-scraper"
API = "https://api.apify.com/v2"
HEADERS = ["ссылка на пост", "никнейм автора комментария", "ссылка на профиль автора",
           "текст комментария", "дата комментария", "ответ на комментарий (автор)"]
SHEET = "Комментарии"

# ---------------------------------------------------------------- ссылки

_SHORTCODE_RE = re.compile(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)")


def shortcode_of(url: str):
    m = _SHORTCODE_RE.search(url or "")
    return m.group(1) if m else None


def normalize_post_url(url: str) -> str:
    """Единый вид ссылки на пост: https://www.instagram.com/p/<shortcode>/

    Убирает ?igsh=, ?utm_..., #..., ник перед /p/, превращает /reel/ и /tv/ в /p/
    (Instagram открывает любой пост по /p/<shortcode>/). Ту же функцию стоит
    применить к листу «Посты», чтобы ссылки совпали.
    """
    url = (url or "").strip()
    code = shortcode_of(url)
    if not code:
        return url.split("?")[0].split("#")[0]
    return f"https://www.instagram.com/p/{code}/"


def profile_url(username: str) -> str:
    return f"https://www.instagram.com/{username}/" if username else ""


# ---------------------------------------------------------------- даты

def format_date(value, tz_hours: float) -> str:
    """ISO-строка / unix-время → 'YYYY-MM-DD HH:MM' в часовом поясе UTC+tz_hours."""
    if value in (None, ""):
        return ""
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            ts = int(value)
            if ts > 10**11:  # миллисекунды
                ts //= 1000
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return str(value)
    return dt.astimezone(timezone(timedelta(hours=tz_hours))).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- вход

def read_text_any(path: Path) -> str:
    """Текст в UTF-8 / UTF-16 («Юникод» в Блокноте) / Windows-1251."""
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if data and data.count(0) > len(data) // 4:          # UTF-16 без BOM
        return data.decode("utf-16-be" if data[0] == 0 else "utf-16-le", "replace")
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


def read_post_urls(path: Path):
    """Ссылки из .txt (по одной в строке) или из Excel (лист «Посты», колонка «ссылка на пост»)."""
    if not path.exists():
        sys.exit(f"Нет файла {path}")
    if path.suffix.lower() in (".txt", ".csv"):
        text = read_text_any(path)
        raw = [l.strip().split(",")[0].split(";")[0].strip() for l in text.splitlines()]
    else:
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb["Посты"] if "Посты" in wb.sheetnames else wb.worksheets[0]
        rows = ws.iter_rows(values_only=True)
        first = next(rows, None)
        if first is None:
            return []
        header = [str(h or "").strip().lower() for h in first]
        col = next((i for i, h in enumerate(header) if "ссылка" in h and "пост" in h), None)
        if col is None:
            col = next((i for i, h in enumerate(header) if "url" in h or "ссылка" in h), 0)
        raw = [str(r[col]).strip() for r in rows if r and col < len(r) and r[col]]
    seen, urls, not_posts = set(), [], 0
    for u in raw:
        if "instagram.com" not in u:
            continue
        if not shortcode_of(u):  # ссылка на профиль/сторис, а не на пост
            not_posts += 1
            continue
        n = normalize_post_url(u)
        if n not in seen:
            seen.add(n)
            urls.append(n)
    if not_posts:
        print(f"Пропущено {not_posts} ссылок Instagram, которые не ведут на пост (/p/, /reel/, /tv/).")
    return urls


# ---------------------------------------------------------------- Apify
#
# Запуск асинхронный: POST /runs → опрос статуса этого же запуска → выгрузка датасета.
# Так нет лимита 300 с у run-sync, а при обрыве сети или Ctrl+C тот же запуск
# дожидается (его id лежит в raw/<shortcode>.run.json), а не оплачивается заново.

FINISHED_OK = "SUCCEEDED"
FINISHED_BAD = ("FAILED", "TIMED-OUT", "ABORTED")
POLL_WAIT = 60          # waitForFinish у GET /actor-runs, сек (максимум Apify — 60)
NET_RETRIES = 8         # подряд неудачных обращений к Apify, после которых пост пропускается
RETRY_CODES = (408, 429, 500, 502, 503, 504)
# Типы ошибок Apify, означающие «денег/лимита на аккаунте нет» (а не временный сбой)
NO_CREDIT_TYPES = ("not-enough-usage-to-run-paid-actor", "platform-feature-disabled",
                   "monthly-usage-limit-exceeded", "usage-limit-exceeded", "payment-required")
NO_CREDIT_PHRASES = ("not enough usage", "usage limit", "monthly usage", "insufficient credit",
                     "not enough credit", "run out of credit")


class StopFetching(Exception):
    """Дальше качать нельзя (кредиты кончились, токен отклонён): пишем Excel из собранного."""


class ApiError(Exception):
    """Ответ Apify 4xx, повтор которого бесполезен (404, 400...). Не OSError — не ретраится."""

    def __init__(self, code, msg):
        super().__init__(f"{code}: {msg}")
        self.code = code


class Retryable(OSError):
    """Временная ошибка Apify (429, 5xx, нехватка памяти под параллельные запуски)."""


def _error_type(msg):
    try:
        return (json.loads(msg).get("error") or {}).get("type") or ""
    except (ValueError, AttributeError):
        return ""


def looks_like_no_credits(msg, err_type=""):
    m = (msg or "").lower()
    return err_type in NO_CREDIT_TYPES or any(k in m for k in NO_CREDIT_PHRASES)


def _api(token, method, path, body=None, params=None, timeout=POLL_WAIT + 30, with_headers=False):
    qs = ("?" + urllib.parse.urlencode(params)) if params else ""
    req = urllib.request.Request(
        f"{API}{path}{qs}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return (data, resp.headers) if with_headers else data
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:500]
        etype = _error_type(msg)
        if looks_like_no_credits(msg, etype):
            raise StopFetching(f"Похоже, закончились кредиты Apify ({e.code} {etype}): {msg[:300]}") from None
        if e.code in RETRY_CODES or etype == "actor-memory-limit-exceeded":
            raise Retryable(f"Apify {e.code} {etype}: {msg[:200]}") from None
        if e.code == 401:
            raise StopFetching(f"Apify отклонил токен ({e.code}): {msg[:300]}") from None
        raise ApiError(e.code, msg[:300]) from None


def _retry(what, fn, tries=NET_RETRIES):
    """Повторяет fn при сетевых/временных ошибках; ApiError и StopFetching — сразу наверх."""
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except (OSError, http.client.HTTPException, ValueError) as e:
            if attempt == tries:
                raise
            print(f"  {what}: {e!r} (попытка {attempt})")
            time.sleep(min(5 * attempt, 60))


def actor_input(post_url, max_comments, replies_option):
    body = {"directUrls": [post_url], "resultsLimit": max_comments}
    if replies_option:
        body[replies_option] = True
    return body


def start_run(token, post_url, max_comments, replies_option, timeout):
    data = _api(token, "POST", f"/acts/{ACTOR_ID}/runs",
                body=actor_input(post_url, max_comments, replies_option),
                params={"timeout": timeout})
    return data["data"]


def wait_run(token, run_id, deadline):
    """Опрашивает запуск, пока он не закончится. Ошибки сети — повтор опроса того же запуска."""
    while True:
        run = _retry("сеть при опросе запуска", lambda: _api(
            token, "GET", f"/actor-runs/{run_id}", params={"waitForFinish": POLL_WAIT})["data"])
        if run.get("status") == FINISHED_OK or run.get("status") in FINISHED_BAD:
            return run
        if time.time() > deadline:
            raise TimeoutError(f"запуск {run_id} всё ещё {run.get('status')}")


def fetch_items(token, dataset_id):
    """Все элементы датасета. Короткая страница ещё не конец (clean=true пропускает пустые),
    поэтому читаем до пустой страницы."""
    items, offset, page = [], 0, 1000
    while True:
        chunk = _retry("сеть при выгрузке", lambda: _api(
            token, "GET", f"/datasets/{dataset_id}/items",
            params={"clean": "true", "format": "json", "offset": offset, "limit": page}, timeout=120))
        if not chunk:
            return items
        items.extend(chunk)
        offset += page


def token_tag(token):
    return hashlib.sha256(token.encode()).hexdigest()[:12]


def run_actor(token, post_url, max_comments, replies_option, timeout, pending: Path = None):
    """Возвращает (items, run). Если есть pending-файл с тем же запросом и токеном — ждёт тот запуск."""
    params = {"max_comments": max_comments, "replies": replies_option or ""}
    if pending and pending.exists():
        try:
            saved = json.loads(pending.read_text(encoding="utf-8"))
            if saved.get("params") == params and saved.get("token") in (None, token_tag(token)):
                print(f"  продолжаю ранее начатый запуск {saved['run_id']}")
                run = wait_run(token, saved["run_id"], time.time() + timeout + 600)
                ds = run.get("defaultDatasetId")
                return (fetch_items(token, ds) if ds else []), run
        except (ValueError, KeyError):
            pass
        except ApiError as e:   # запуск/датасет удалён, чужой токен и т.п. — начинаем заново
            print(f"  ранее начатый запуск недоступен ({e}), запускаю новый")
        pending.unlink(missing_ok=True)

    # Повтор только если запрос точно не дошёл (ошибка соединения/429/5xx). Если ответ потерялся
    # после отправки, повтор мог бы оплатить второй запуск — такое случается редко.
    run = _retry("ошибка при запуске", lambda: start_run(token, post_url, max_comments,
                                                         replies_option, timeout), tries=3)
    if pending:
        pending.write_text(json.dumps({"run_id": run["id"], "params": params,
                                       "token": token_tag(token)}), encoding="utf-8")
    run = wait_run(token, run["id"], time.time() + timeout + 600)
    ds = run.get("defaultDatasetId")
    return (fetch_items(token, ds) if ds else []), run


# ---------------------------------------------------------------- кэш raw/

def load_cache(path: Path):
    """→ (items, meta) или (None, None). Старый формат (просто список) → meta = {}."""
    if not path.exists():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        print(f"  {path} повреждён, пост нужно скачать заново")
        return None, None
    if isinstance(data, list):
        return data, {}
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"], data.get("meta") or {}
    return None, None


def save_cache(path: Path, items, meta):
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps({"meta": meta, "items": items}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:   # файл занят (антивирус, синхронизация) — прогон не роняем
        print(f"  не удалось записать кэш {path}: {e!r}")


def cache_problem(items, meta, max_comments, replies_option):
    """Почему кэш не подходит под текущий запрос ('' — подходит)."""
    if not meta:
        return ""                              # старый кэш без сведений о лимите: верим
    if not meta.get("complete", True):
        return f"прошлый запуск не завершился ({meta.get('status')})"
    if replies_option and not meta.get("replies"):
        return "в кэше собрано без ответов"
    cached_limit = meta.get("max_comments") or 0
    top = sum(1 for c in flatten(items) if not c.get("_parent_id"))
    if max_comments > cached_limit and top >= cached_limit:
        return f"в кэше только {top} комментариев (лимит был {cached_limit})"
    return ""


def is_error_item(it):
    return isinstance(it, dict) and bool(it.get("error") or it.get("errorDescription"))


# ---------------------------------------------------------------- разбор ответа

def flatten(items):
    """Комментарии и ответы в один список. Ответы бывают и вложенными (replies/childComments),
    и отдельными элементами — обрабатываем оба варианта, дубли по id убираем."""
    out, seen = [], set()

    def add(c, parent_id=None):
        if not isinstance(c, dict):
            return
        if is_error_item(c):
            return
        cid = c.get("id") or c.get("pk")
        key = cid or (c.get("ownerUsername"), c.get("text"), c.get("timestamp"))
        if key in seen:
            return
        seen.add(key)
        c = dict(c)
        c["_parent_id"] = (parent_id or c.get("parentId") or c.get("parentCommentId")
                           or c.get("parent_comment_id") or c.get("parentCommentUrl"))
        out.append(c)
        for k in ("replies", "childComments", "child_comments"):
            for r in c.get(k) or []:
                add(r, parent_id=cid)

    for it in items or []:
        add(it)
    return out


def username_of(c):
    owner = c.get("owner") if isinstance(c.get("owner"), dict) else {}
    return (c.get("ownerUsername") or owner.get("username") or c.get("username") or "").strip()


def to_rows(post_url, comments, tz_hours):
    by_key = {}
    for c in comments:
        for k in (c.get("id"), c.get("pk"), c.get("commentUrl"), c.get("url")):
            if k:
                by_key[str(k)] = username_of(c)
    rows = []
    for c in comments:
        user = username_of(c)
        parent = c.get("_parent_id")
        reply_to = (by_key.get(str(parent)) or "(ответ)") if parent else ""
        rows.append([
            post_url,
            user,
            profile_url(user),
            (c.get("text") or "").strip(),
            format_date(c.get("timestamp") or c.get("created_at"), tz_hours),
            reply_to,
        ])
    return rows


# ---------------------------------------------------------------- выход

def clean_cell(v):
    """Убирает управляющие символы, которые Excel не допускает (иначе openpyxl падает)."""
    return ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v


def write_excel(path: Path, rows):
    """Пишет лист «Комментарии». Если файл уже есть (например, шаблон с листом «Посты»),
    заменяет только лист «Комментарии», остальные листы не трогает."""
    if path.exists():
        wb = load_workbook(path)
        if SHEET in wb.sheetnames:
            idx = wb.sheetnames.index(SHEET)
            del wb[SHEET]
            ws = wb.create_sheet(SHEET, idx)
        else:
            ws = wb.create_sheet(SHEET)
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = SHEET
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append([clean_cell(v) for v in r])
        for cell in ws[ws.max_row]:
            # «=))», «=D» и т.п. — это текст, а не формула Excel
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.data_type = "s"
    for col, width in zip("ABCDEF", (45, 25, 45, 80, 18, 25)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return safe_save(wb, path)


def safe_save(wb, path: Path) -> Path:
    """Сохраняет книгу; если файл открыт в Excel (Windows не даёт писать) —
    сохраняет рядом под другим именем, чтобы результат прогона не пропал."""
    try:
        wb.save(path)
        return path
    except PermissionError:
        alt = path.with_name(f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S}{path.suffix}")
        wb.save(alt)
        print(f"Не удалось записать {path} (файл открыт в Excel?). Сохранено в {alt}")
        return alt


# ---------------------------------------------------------------- main

def top_level_count(items):
    return sum(1 for c in flatten(items) if not c.get("_parent_id"))


def save_fetched(url, cache: Path, pending: Path, items, run, args, problems, old_items=None):
    """Кэширует ответ Apify и возвращает элементы, которые идут в Excel.
    Незавершённый запуск помечается (пост потом перекачается); если он принёс меньше,
    чем старый кэш, остаётся старый кэш."""
    status = run.get("status")
    complete = status == FINISHED_OK
    good = [it for it in items if not is_error_item(it)]
    pending.unlink(missing_ok=True)
    if not complete or not good:
        if old_items is not None and top_level_count(old_items) >= top_level_count(items):
            why = f"статус {status}" if not complete else "только ошибки"
            print(f"  перекачка не удалась ({why}), оставлен прежний кэш")
            problems.append((url, f"перекачка не удалась ({why}), взят прежний кэш"))
            return old_items
    if not complete:
        msg = run.get("statusMessage") or ""
        print(f"  запуск закончился со статусом {status}: {msg[:200]} — "
              f"взято {len(good)} записей, в следующий раз пост перекачается")
        problems.append((url, f"неполный сбор ({status})"))
    errors_only = bool(items) and not good
    if not errors_only:  # ошибки не кэшируем, иначе пост больше никогда не перекачается
        save_cache(cache, items, {
            "max_comments": args.max_comments, "replies": args.replies_option or "",
            "complete": complete, "status": status, "run_id": run.get("id"),
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return items


def main():
    ap = argparse.ArgumentParser(description="Парсер комментариев Instagram через Apify (этап 2)")
    ap.add_argument("--input", required=True, help="Excel с листом «Посты» или .txt со ссылками")
    ap.add_argument("--output", default="comments.xlsx", help="куда писать лист «Комментарии»")
    ap.add_argument("--raw-dir", default="raw", help="папка для сырых ответов Apify (кэш)")
    ap.add_argument("--max-comments", type=int, default=100,
                    help="максимум комментариев на пост (ответы считаются сверх этого). По умолчанию 100")
    ap.add_argument("--limit-posts", type=int, default=0, help="взять только первые N постов (для теста)")
    ap.add_argument("--replies-option", default="includeNestedComments",
                    help="имя опции ответов в сборщике (includeNestedComments; пусто — без ответов)")
    ap.add_argument("--tz", type=float, default=5,
                    help="часовой пояс дат, часы от UTC (по умолчанию 5 — Казахстан). 0 = UTC")
    ap.add_argument("--timeout", type=int, default=1800,
                    help="таймаут одного запуска сборщика, сек (по умолчанию 1800)")
    ap.add_argument("--offline", action="store_true", help="не ходить в Apify, только raw/")
    args = ap.parse_args()

    urls = read_post_urls(Path(args.input))
    if args.limit_posts:
        urls = urls[: args.limit_posts]
    if not urls:
        sys.exit("Не нашёл ни одной ссылки на пост Instagram во входном файле.")

    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token and not args.offline:
        sys.exit("Задайте токен: export APIFY_TOKEN=... (Windows: set APIFY_TOKEN=...) "
                 "— его можно взять в Apify Console → Settings → API & Integrations.")

    raw_dir = Path(args.raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    all_rows, problems, legacy = [], [], 0
    stop_reason = None
    print(f"Постов: {len(urls)}. Лимит комментариев на пост: {args.max_comments}.")

    for i, url in enumerate(urls, 1):
        code = shortcode_of(url) or re.sub(r"\W+", "_", url)
        cache, pending = raw_dir / f"{code}.json", raw_dir / f"{code}.run.json"
        items, meta = load_cache(cache)
        src, old_items = "кэш", None
        if items is not None and not args.offline:
            why = cache_problem(items, meta, args.max_comments, args.replies_option)
            if why:
                print(f"[{i}/{len(urls)}] {url}: перекачиваю — {why}")
                old_items, items = items, None
        if items is not None and meta == {}:
            legacy += 1
        if items is None and (args.offline or stop_reason):
            if old_items is not None:
                items, src = old_items, "кэш (старый)"
            else:
                problems.append((url, "нет в raw/ (офлайн-режим)" if args.offline else stop_reason))
                print(f"[{i}/{len(urls)}] {url}: пропущен, нет кэша")
                continue
        if items is None:
            try:
                items, run = run_actor(token, url, args.max_comments, args.replies_option,
                                       args.timeout, pending)
            except StopFetching as e:
                stop_reason = "не собран: " + str(e)[:120]
                print(f"\n{e}\nОстальные посты берутся только из кэша; перезапуск продолжит с места остановки.")
                problems.append((url, stop_reason))
                if old_items is None:
                    continue
                items, src = old_items, "кэш (старый)"
            except (OSError, http.client.HTTPException, ValueError, KeyError, TimeoutError, ApiError) as e:
                problems.append((url, f"Apify не ответил: {e!r}"[:200]))
                print(f"[{i}/{len(urls)}] {url}: Apify не ответил ({e!r})")
                if old_items is None:
                    continue
                items, src = old_items, "кэш (старый)"
            else:
                src = "Apify"
                items = save_fetched(url, cache, pending, items, run, args, problems, old_items)
                if run.get("status") != FINISHED_OK and looks_like_no_credits(run.get("statusMessage")):
                    stop_reason = "не собран: закончились кредиты Apify"

        errors = [it for it in items if is_error_item(it)]
        comments = flatten(items)
        if errors and not comments:
            problems.append((url, str(errors[0].get("errorDescription") or errors[0].get("error"))))
        n_replies = sum(1 for c in comments if c.get("_parent_id"))
        rows = to_rows(url, comments, args.tz)
        all_rows.extend(rows)
        print(f"[{i}/{len(urls)}] {url}: {len(rows)} строк (ответов {n_replies}) [{src}]")

    out = write_excel(Path(args.output), all_rows)
    print(f"\nГотово: {len(all_rows)} строк → {out}, лист «{SHEET}».")
    if legacy:
        print(f"{legacy} постов взято из старого кэша без сведений о лимите. Если тот прогон был "
              f"тестовым (--max-comments меньше нынешнего), удалите эти файлы из {raw_dir}/.")
    if problems:
        print("Проблемы:")
        for u, p in problems:
            print(f"  {u}: {p}")
    if stop_reason:
        sys.exit(2)

if __name__ == "__main__":
    main()
