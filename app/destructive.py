"""Этап 3: поиск деструктивных комментариев по словарю.

Логика поиска целиком в find_destructive.py (тот же файл, что и консольный скрипт
в comments_parser/). Здесь только связка с базой: словарь лежит в
data/Словарь_деструктива.xlsx (заменяется кнопкой в интерфейсе), комментарии
берутся из SQLite.
"""
from __future__ import annotations

import shutil
import threading
from collections import Counter
from pathlib import Path

from . import find_destructive as fd
from . import store
from .apify_client import ROOT

DICT_PATH = ROOT / "data" / "Словарь_деструктива.xlsx"
HEADERS = fd.HEADERS
UNCONFIRMED = fd.UNCONFIRMED

_lock = threading.Lock()
_cache: dict = {"mtime": None, "dict": None}


class DictError(Exception):
    pass


def _load(path: Path) -> "fd.Dictionary":
    # find_destructive при ошибках формата вызывает sys.exit(<текст>) — превращаем в понятную ошибку
    try:
        d = fd.Dictionary.from_excel(path)
    except SystemExit as e:
        raise DictError(str(e.code))
    except Exception as e:  # noqa: BLE001
        raise DictError(f"Не удалось прочитать словарь: {e}")
    if not d.entries:
        raise DictError("В словаре нет ни одной фразы (нужен лист «Словарь» с колонками "
                        "«фраза», «формы», «категория», «подтверждение»).")
    return d


def dictionary():
    """Словарь из data/, перечитывается, если файл поменялся. None — словаря нет."""
    if not DICT_PATH.exists():
        return None
    m = DICT_PATH.stat().st_mtime
    with _lock:
        if _cache["mtime"] != m:
            _cache["dict"], _cache["mtime"] = _load(DICT_PATH), m
        return _cache["dict"]


def dict_info() -> dict:
    try:
        d = dictionary()
    except DictError as e:
        return {"ok": False, "error": str(e), "file": DICT_PATH.name}
    if d is None:
        return {"ok": False, "error": "Словарь не загружен", "file": DICT_PATH.name}
    cats = Counter(e.category for e in d.entries)
    return {"ok": True, "file": DICT_PATH.name, "phrases": len(d.entries),
            "categories": [{"name": k, "n": n} for k, n in cats.most_common()]}


def replace_dict(tmp: Path) -> dict:
    """Проверяет присланный словарь и, если он читается, кладёт его вместо текущего."""
    _load(tmp)
    DICT_PATH.parent.mkdir(exist_ok=True)
    if DICT_PATH.exists():
        shutil.copy2(DICT_PATH, DICT_PATH.with_name(DICT_PATH.stem + "_прежний.xlsx"))
    shutil.copyfile(tmp, DICT_PATH)
    return dict_info()


def scan(wide: bool = False) -> list[dict]:
    """Все комментарии из базы с признаками деструктива. Одна строка = комментарий + категория."""
    d = dictionary()
    if d is None:
        return []
    out = []
    for c in store.all_comments_for_export():
        text = c["text"] or ""
        if not text:
            continue
        for cat, (kw, cf) in fd.group_by_category(d.find(text, wide)).items():
            u = c["username"] or ""
            out.append({"id": c["id"], "post_url": c["post_url"], "account": c["account"] or "",
                        "username": u, "profile": f"https://www.instagram.com/{u}/" if u else "",
                        "text": text, "ts": c["ts"] or "", "parent_id": c["parent_id"],
                        "reply_to": c["reply_to"], "keywords": ", ".join(kw), "category": cat,
                        "confirm": ", ".join(cf)})
    return out


def summary(rows: list[dict]) -> dict:
    return {"rows": len(rows), "comments": len({r["id"] for r in rows}),
            "authors": len({r["username"] for r in rows if r["username"]}),
            "categories": [{"name": k, "n": n} for k, n in Counter(r["category"] for r in rows).most_common()],
            "top_authors": [{"username": u, "n": n} for u, n in
                            Counter(r["username"] for r in rows if r["username"]).most_common(20)]}
