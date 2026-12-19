"""Этап 3 в приложении: словарь из data/, поиск по базе, лист «Деструктив» в Excel.

    python -m pytest tests -q
"""
import io
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _dict_xlsx(path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Словарь"
    ws.append(["фраза", "формы", "категория", "подтверждение", "язык"])
    ws.append(["суицид", "суицид; суицида", "суицид", "", "рус"])
    ws.append(["убить", "убить; убью", "угрозы", "тебя; вас", "рус"])
    wb.save(path)


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("COMMENTS_DB", str(tmp_path / "c.db"))
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]
    from app import destructive, store
    monkeypatch.setattr(destructive, "DICT_PATH", tmp_path / "Словарь.xlsx")
    _dict_xlsx(destructive.DICT_PATH)
    store.upsert_posts([{"url": "https://www.instagram.com/p/X/", "shortcode": "X", "account": "acc",
                         "ts": "", "caption": "", "likes": 0, "comments_count": 3}], "2026-12-19")
    store.upsert_comments([
        {"id": "1", "post_url": "https://www.instagram.com/p/X/", "parent_id": None, "username": "a",
         "full_name": "", "text": "мысли про суицида", "ts": "2026-12-19T10:00:00Z", "likes": 0},
        {"id": "2", "post_url": "https://www.instagram.com/p/X/", "parent_id": None, "username": "b",
         "full_name": "", "text": "убью тебя", "ts": "2026-12-19T10:01:00Z", "likes": 0},
        {"id": "3", "post_url": "https://www.instagram.com/p/X/", "parent_id": None, "username": "c",
         "full_name": "", "text": "убью время", "ts": "2026-12-19T10:02:00Z", "likes": 0},
    ])
    return destructive


def test_scan_and_confirmation(app_env):
    rows = app_env.scan()
    assert {(r["username"], r["category"]) for r in rows} == {("a", "суицид"), ("b", "угрозы")}
    wide = app_env.scan(wide=True)
    assert ("c", app_env.UNCONFIRMED) in {(r["username"], r["confirm"]) for r in wide}


def test_excel_has_destructive_sheet(app_env):
    from app import exporter
    wb = load_workbook(io.BytesIO(exporter.build_xlsx()))
    ws = wb["Деструктив"]
    assert [c.value for c in ws[1]][:7] == app_env.HEADERS
    assert ws.max_row == 3


def test_bad_dict_is_rejected(app_env, tmp_path):
    bad = tmp_path / "bad.xlsx"
    wb = Workbook()
    wb.active.append(["текст", "категория"])
    wb.save(bad)
    with pytest.raises(app_env.DictError):
        app_env.replace_dict(bad)
    assert app_env.dict_info()["ok"]
