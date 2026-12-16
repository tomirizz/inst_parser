"""Фоновая задача парсинга: аккаунты → посты → комментарии с ответами.

Одна задача за раз. Прогресс и журнал читает интерфейс через /api/job.
Пост, у которого комментарии уже собраны, повторно не скачивается (если не включено «пересобрать»).
"""
from __future__ import annotations

import json
import threading
import time
import traceback
from datetime import datetime, timezone

from . import store
from .apify_client import (ENGINES, POSTS_ACTOR, Apify, ApifyError, comments_input, get_token,
                           iter_comments, normalize_post, normalize_post_url, save_raw, shortcode_of)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Job:
    def __init__(self, params: dict):
        self.params = params
        self.state = "running"          # running | done | error | stopped
        self.stage = "Подготовка"
        self.done = 0
        self.total = 0
        self.live = ""                  # строка о текущем запуске Apify
        self.log: list[str] = []
        self.started = time.time()
        self.started_iso = now_iso()
        self.finished = None
        self.budget = float(params.get("budget_usd") or 0)   # лимит расхода на весь сбор, 0 = без лимита
        self.budget_hit = False
        self.n_posts = 0
        self.added_comments = 0
        self.cost = 0.0
        self._stop = threading.Event()
        self.client: Apify | None = None

    def say(self, msg: str):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log.append(f"{stamp}  {msg}")
        self.log = self.log[-400:]

    def stop(self):
        self._stop.set()
        if self.client and self.client.current_run:
            self.client.abort(self.client.current_run)

    def snapshot(self) -> dict:
        return {"state": self.state, "stage": self.stage, "done": self.done, "total": self.total,
                "live": self.live, "log": self.log[-120:], "added": self.added_comments, "cost": round(self.cost, 4),
                "budget": self.budget, "budget_hit": self.budget_hit,
                "elapsed": int((self.finished or time.time()) - self.started)}

    def _over_budget(self) -> bool:
        """Лимит проверяется перед каждым запуском в Apify: перерасход возможен только в пределах одного запуска."""
        if self.budget and self.cost >= self.budget:
            if not self.budget_hit:
                self.say(f"Достигнут лимит расхода ${self.budget:.2f} (потрачено ≈ ${self.cost:.3f}). "
                         f"Сбор остановлен, собранное сохранено.")
            self.budget_hit = True
        return self.budget_hit

    # ------------------------------------------------------------------ шаги

    def _tick(self, label):
        def f(status, n):
            self.live = f"{label}: Apify {status}, получено {n}"
        return f

    def _collect_posts(self, accounts: list[str]) -> list[str]:
        p = self.params
        urls = []
        self.stage = "Сбор постов аккаунтов"
        self.total, self.done = len(accounts), 0
        for acc in accounts:
            if self._stop.is_set() or self._over_budget():
                break
            store.ensure_account(acc)
            payload = {"username": [acc], "resultsLimit": int(p.get("posts_per_account") or 10),
                       "dataDetailLevel": "basicData", "skipPinnedPosts": bool(p.get("skip_pinned", True))}
            if p.get("newer_than"):
                payload["onlyPostsNewerThan"] = p["newer_than"]
            self.say(f"@{acc}: запрашиваю посты (до {payload['resultsLimit']})")
            try:
                items = self.client.run_and_wait(POSTS_ACTOR, payload, on_tick=self._tick(f"@{acc}"),
                                                 should_stop=self._stop.is_set)
            except ApifyError as e:
                self.say(f"@{acc}: ошибка — {e}")
                if "токен" in str(e) or "кредит" in str(e):
                    raise
                self.done += 1
                continue
            self.cost += self.client.last_cost
            save_raw(f"posts_{acc}", items)
            posts = [x for x in (normalize_post(i) for i in items if isinstance(i, dict)) if x]
            for x in posts:      # совместные посты: аккаунт = тот, у кого мы их собирали
                x["account"] = acc
            store.upsert_posts(posts, scraped_at=None)
            urls += [x["url"] for x in posts]
            self.say(f"@{acc}: постов {len(posts)}")
            self.done += 1
        return urls

    def _collect_comments(self, urls: list[str]):
        p = self.params
        engine = p.get("engine") or "official"
        actor = ENGINES[engine]["actor"]
        max_c = int(p.get("max_comments") or 50)
        replies = bool(p.get("replies", True))
        max_r = int(p.get("max_replies") or 10)
        batch = max(1, int(p.get("batch") or 5))

        if not p.get("force"):
            have = store.scraped_posts()
            skipped = [u for u in urls if u in have]
            urls = [u for u in urls if u not in have]
            if skipped:
                self.say(f"Пропускаю {len(skipped)} постов: комментарии уже собраны (включите «пересобрать», чтобы обновить)")
        self.stage = "Сбор комментариев"
        self.total, self.done = len(urls), 0
        self.n_posts = len(urls)
        for i in range(0, len(urls), batch):
            if self._stop.is_set() or self._over_budget():
                break
            part = urls[i:i + batch]
            label = f"посты {i + 1}–{i + len(part)} из {len(urls)}"
            self.say(f"{label}: запускаю {actor}")
            try:
                items = self.client.run_and_wait(actor, comments_input(engine, part, max_c, replies, max_r),
                                                 on_tick=self._tick(label), should_stop=self._stop.is_set,
                                                 max_charge_usd=p.get("max_charge_usd") or None)
            except ApifyError as e:
                self.say(f"{label}: ошибка — {e}")
                if "токен" in str(e) or "кредит" in str(e) or "Остановлено" in str(e):
                    raise
                self.done += len(part)
                continue
            self.cost += self.client.last_cost
            save_raw(f"comments_{engine}", items)
            fallback = part[0] if len(part) == 1 else None
            rows = list(iter_comments(items, fallback_post=fallback))
            known = set(part)
            for r in rows:
                if r["post_url"] not in known and len(part) == 1:
                    r["post_url"] = part[0]
            demo = [it for it in items if isinstance(it, dict) and it.get("demo")]
            if demo:
                self.say(f"  {label}: сборщик вернул {len(demo)} заглушек «demo» вместо данных — это лимит "
                         f"бесплатного плана. Выберите «apify официальный» или перейдите на платный план.")
            errors = [it for it in items if isinstance(it, dict) and (it.get("error") or it.get("errorDescription"))]
            for e in errors[:3]:
                self.say(f"  Apify: {e.get('errorDescription') or e.get('error')}")
            added = store.upsert_comments(rows)
            self.added_comments += added
            ts = now_iso()
            got = {r["post_url"] for r in rows}
            for u in part:      # пост без единого комментария не отмечаем: при следующем запуске попробуем снова
                if u in got:
                    store.mark_post_scraped(u, ts)
            n_rep = sum(1 for r in rows if r["parent_id"])
            per_post = {}
            for r in rows:
                per_post[r["post_url"]] = per_post.get(r["post_url"], 0) + 1
            self.say(f"{label}: комментариев {len(rows) - n_rep}, ответов {n_rep} "
                     f"({', '.join(f'{shortcode_of(k)}: {v}' for k, v in per_post.items()) or 'пусто'})")
            self.done += len(part)

    def run(self):
        p = self.params
        try:
            self.client = Apify(get_token())
            urls = [normalize_post_url(u) for u in p.get("links") or [] if shortcode_of(u)]
            if urls:
                store.upsert_posts([{"url": u, "shortcode": shortcode_of(u), "account": p.get("link_account") or "",
                                     "ts": "", "caption": "", "likes": None, "comments_count": None}
                                    for u in urls], scraped_at=None)
            accounts = [a for a in p.get("accounts") or [] if a]
            if accounts:
                urls += self._collect_posts(accounts)
            urls = list(dict.fromkeys(urls))
            if not urls and self.budget_hit:
                raise ApifyError("Лимит расхода исчерпан на сборе постов.")
            if not urls:
                raise ApifyError("Нет постов для сбора комментариев.")
            self._collect_comments(urls)
            self.state = "stopped" if self._stop.is_set() or self.budget_hit else "done"
            self.say(("Готово." if self.state == "done" else "Остановлено.") + f" Потрачено в Apify ≈ ${self.cost:.3f}")
        except ApifyError as e:
            self.state = "stopped" if self._stop.is_set() else "error"
            self.say(str(e))
        except Exception as e:  # noqa
            self.state = "error"
            self.say(f"Сбой: {e}")
            self.say(traceback.format_exc()[-800:])
        finally:
            self.live = ""
            self.stage = {"done": "Готово", "error": "Ошибка", "stopped": "Остановлено"}.get(self.state, self.stage)
            if self.budget_hit:
                self.stage = f"Остановлено: достигнут лимит ${self.budget:.2f}"
            self.finished = time.time()
            try:
                store.add_run(self.started_iso, now_iso(), self.state, len(p.get("accounts") or []), self.n_posts,
                              self.added_comments, round(self.cost, 4), json.dumps(p, ensure_ascii=False))
            except Exception as e:  # noqa — история запусков не должна ронять сбор
                self.say(f"Не удалось записать запуск в историю: {e}")


_current: Job | None = None


def start(params: dict) -> Job:
    global _current
    if _current and _current.state == "running":
        raise RuntimeError("Уже идёт сбор. Дождитесь окончания или остановите его.")
    _current = Job(params)
    threading.Thread(target=_current.run, daemon=True).start()
    return _current


def current() -> Job | None:
    return _current
