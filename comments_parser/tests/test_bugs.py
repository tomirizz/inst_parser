"""Регрессионные тесты на найденные баги. Запуск: python -m pytest tests -q"""
import json
import socket
import sys
import threading
import xml.dom.minidom
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import parse_comments as pc  # noqa: E402
import build_graph as bg  # noqa: E402

POST = "https://www.instagram.com/p/ABC123/"


# --- 1. Комментарий «=))» превращается в формулу Excel
def test_comment_starting_with_equals_stays_text(tmp_path):
    out = tmp_path / "c.xlsx"
    pc.write_excel(out, [[POST, "user", "", "=))) отлично", ""]])
    cell = load_workbook(out)["Комментарии"]["D2"]
    assert cell.data_type == "s" and cell.value == "=))) отлично"


# --- 2. Управляющие символы в тексте роняют запись Excel в самом конце прогона
def test_control_chars_do_not_crash_write(tmp_path):
    out = tmp_path / "c.xlsx"
    pc.write_excel(out, [[POST, "user", "", "текст\x08с\x00мусором", ""]])
    assert "текст" in load_workbook(out)["Комментарии"]["D2"].value


# --- 3. Обрыв соединения: тот же запуск Apify опрашивается снова, новый не оплачивается
class FakeApify(BaseHTTPRequestHandler):
    """Минимальный Apify: POST /acts/../runs, GET /actor-runs/<id>, GET /datasets/<id>/items."""
    starts = 0
    polls = 0
    bodies = []
    items = []
    status = "SUCCEEDED"
    status_message = ""
    reset_first_poll = False
    start_code = 201
    start_error = {"error": {"type": "not-enough-usage-to-run-paid-actor", "message": "Not enough usage"}}
    start_fail_times = 1000
    known_runs = None          # None — любой id существует; иначе множество id

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        cls = FakeApify
        cls.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        if cls.start_code != 201 and cls.start_fail_times > 0:
            cls.start_fail_times -= 1
            return self._send(cls.start_code, cls.start_error)
        cls.starts += 1
        self._send(201, {"data": {"id": f"run{cls.starts}", "status": "RUNNING",
                                  "defaultDatasetId": "ds"}})

    def do_GET(self):
        cls = FakeApify
        if self.path.startswith("/v2/actor-runs/"):
            cls.polls += 1
            if cls.reset_first_poll and cls.polls == 1:
                self.send_response(200)
                self.send_header("Content-Length", "1000")
                self.end_headers()
                self.wfile.write(b"{")
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            run_id = self.path.split("/")[3].split("?")[0]
            if cls.known_runs is not None and run_id not in cls.known_runs | {f"run{i}" for i in range(1, cls.starts + 1)}:
                return self._send(404, {"error": {"type": "record-not-found", "message": "Actor run was not found"}})
            return self._send(200, {"data": {"id": run_id, "status": cls.status,
                                             "statusMessage": cls.status_message,
                                             "defaultDatasetId": "ds"}})
        if self.path.startswith("/v2/datasets/ds/items"):
            q = dict(x.split("=") for x in self.path.split("?")[1].split("&"))
            off, lim = int(q.get("offset", 0)), int(q.get("limit", 1000))
            return self._send(200, cls.items[off:off + lim])
        self._send(404, {})

    def log_message(self, *a):
        pass


def _comment(i, **kw):
    c = {"id": str(i), "ownerUsername": f"u{i}", "text": f"t{i}",
         "timestamp": "2026-01-01T00:00:00.000Z"}
    c.update(kw)
    return c


@pytest.fixture
def apify(monkeypatch, tmp_path):
    for k, v in dict(starts=0, polls=0, bodies=[], items=[_comment(1)], status="SUCCEEDED",
                     status_message="", reset_first_poll=False, start_code=201,
                     start_fail_times=1000, known_runs=None,
                     start_error={"error": {"type": "not-enough-usage-to-run-paid-actor",
                                            "message": "Not enough usage"}}).items():
        monkeypatch.setattr(FakeApify, k, v)
    srv = HTTPServer(("127.0.0.1", 0), FakeApify)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(pc, "API", f"http://127.0.0.1:{srv.server_port}/v2")
    monkeypatch.setattr(pc.time, "sleep", lambda s: None)
    monkeypatch.setenv("APIFY_TOKEN", "x")
    inp = tmp_path / "in.txt"
    inp.write_text(POST + "\n", encoding="utf-8")

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["p", "--input", str(inp), "--output", str(tmp_path / "o.xlsx"),
                                          "--raw-dir", str(tmp_path / "raw"), *extra])
        pc.main()
        return list(load_workbook(tmp_path / "o.xlsx")["Комментарии"].iter_rows(values_only=True))

    yield run
    srv.shutdown()


def test_connection_reset_polls_same_run(apify):
    FakeApify.reset_first_poll = True
    rows = apify()
    assert len(rows) == 2 and FakeApify.starts == 1 and FakeApify.polls == 2


def test_request_body_option_names(apify):
    apify("--max-comments", "7")
    assert FakeApify.bodies == [{"directUrls": [POST], "resultsLimit": 7, "includeNestedComments": True}]


def test_cache_refetched_when_limit_grows(apify):
    FakeApify.items = [_comment(i) for i in range(20)]
    apify("--max-comments", "20")
    apify("--max-comments", "20")
    assert FakeApify.starts == 1                     # тот же лимит — из кэша
    FakeApify.items = [_comment(i) for i in range(50)]
    rows = apify("--max-comments", "300")
    assert FakeApify.starts == 2 and len(rows) == 51


def test_cache_kept_when_post_has_fewer_comments(apify):
    FakeApify.items = [_comment(i) for i in range(5)]
    apify("--max-comments", "20")
    apify("--max-comments", "300")
    assert FakeApify.starts == 1


def test_cache_refetched_when_replies_now_wanted(apify):
    apify("--replies-option", "")
    apify()
    assert FakeApify.starts == 2


def test_timed_out_run_used_but_refetched_next_time(apify):
    FakeApify.status = "TIMED-OUT"
    assert len(apify()) == 2
    FakeApify.status = "SUCCEEDED"
    apify()
    assert FakeApify.starts == 2
    apify()
    assert FakeApify.starts == 2


def test_pending_run_resumed_not_restarted(apify, tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "ABC123.run.json").write_text(json.dumps(
        {"run_id": "old7", "params": {"max_comments": 100, "replies": "includeNestedComments"}}))
    assert len(apify()) == 2
    assert FakeApify.starts == 0 and not (raw / "ABC123.run.json").exists()


def test_no_credits_still_writes_excel(apify, tmp_path):
    FakeApify.start_code = 402
    with pytest.raises(SystemExit) as e:
        apify()
    assert e.value.code == 2
    assert (tmp_path / "o.xlsx").exists()


def test_reply_to_column(apify):
    FakeApify.items = [_comment(1, commentUrl="https://ig/c/1"),
                       _comment(2, parentCommentUrl="https://ig/c/1"),
                       _comment(3, replies=[_comment(4)])]
    rows = apify()
    reply_to = {r[1]: r[5] for r in rows[1:]}
    assert reply_to == {"u1": None, "u2": "u1", "u3": None, "u4": "u3"}


# --- 4. Ответ Apify с одной ошибкой кэшируется навсегда
def test_error_only_response_not_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "run_actor", lambda *a: ([{"url": POST, "error": "no_items"}],
                                                     {"status": "SUCCEEDED"}))
    inp = tmp_path / "in.txt"
    inp.write_text(POST + "\n", encoding="utf-8")
    monkeypatch.setenv("APIFY_TOKEN", "x")
    monkeypatch.setattr(sys, "argv", ["p", "--input", str(inp), "--output", str(tmp_path / "o.xlsx"),
                                      "--raw-dir", str(tmp_path / "raw")])
    pc.main()
    assert not (tmp_path / "raw" / "ABC123.json").exists()


def test_utf16_txt_input(tmp_path):
    inp = tmp_path / "in.txt"
    inp.write_text(POST + "\n", encoding="utf-16")
    assert pc.read_post_urls(inp) == [POST]


def test_empty_excel_input(tmp_path):
    f = tmp_path / "e.xlsx"
    Workbook().save(f)
    assert pc.read_post_urls(f) == []


# --- 5. Ссылки на профили принимаются за посты (тратят кредиты, комментарии смешиваются)
def test_profile_links_are_not_posts(tmp_path):
    inp = tmp_path / "in.txt"
    inp.write_text("https://www.instagram.com/akordapress/\n" + POST + "\n", encoding="utf-8")
    assert pc.read_post_urls(inp) == [POST]


# --- 6. Битый файл кэша (обрыв во время записи) роняет каждый следующий запуск
def test_corrupt_cache_is_refetched(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "ABC123.json").write_text("[{\"id\": ", encoding="utf-8")
    monkeypatch.setattr(pc, "run_actor", lambda *a: ([{"id": "1", "ownerUsername": "u", "text": "t"}],
                                                     {"status": "SUCCEEDED"}))
    inp = tmp_path / "in.txt"
    inp.write_text(POST + "\n", encoding="utf-8")
    out = tmp_path / "o.xlsx"
    monkeypatch.setenv("APIFY_TOKEN", "x")
    monkeypatch.setattr(sys, "argv", ["p", "--input", str(inp), "--output", str(out),
                                      "--raw-dir", str(raw)])
    pc.main()
    assert load_workbook(out)["Комментарии"].max_row == 2


# --- 7. Unix-время в миллисекундах не переводится в дату
def test_millisecond_timestamp():
    assert pc.format_date(1767225600000, 0) == "2026-01-01 00:00"


# --- 8. Граф: «(нет в «Посты»)» считается аккаунтом, ник аккаунта с пробелом/@/регистром дублируется
def _book(path, posts, comments):
    wb = Workbook()
    ws = wb.active
    ws.title = "Посты"
    ws.append(["аккаунт", "ссылка на пост"])
    for r in posts:
        ws.append(r)
    ws2 = wb.create_sheet("Комментарии")
    ws2.append(pc.HEADERS)
    for r in comments:
        ws2.append(r)
    wb.save(path)


def _run_graph(tmp_path, monkeypatch, posts, comments):
    f = tmp_path / "b.xlsx"
    _book(f, posts, comments)
    out = tmp_path / "g"
    monkeypatch.setattr(sys, "argv", ["g", "--posts", str(f), "--comments", str(f), "--out", str(out)])
    bg.main()
    return out


def test_orphans_do_not_count_as_account(tmp_path, monkeypatch):
    out = _run_graph(tmp_path, monkeypatch, [["akordapress", POST]], [
        [POST, "bob", "", "a", ""],
        ["https://www.instagram.com/p/ZZZ/", "bob", "", "b", ""],
    ])
    rows = list(__import__("csv").reader(open(str(out) + "_top_authors.csv", encoding="utf-8-sig")))
    assert rows[1][3] == "1", rows


def test_account_names_normalized(tmp_path, monkeypatch):
    p2 = "https://www.instagram.com/p/DEF/"
    out = _run_graph(tmp_path, monkeypatch, [[" @Akordapress", POST], ["akordapress", p2]], [])
    html = Path(str(out) + ".html").read_text(encoding="utf-8")
    assert "Аккаунтов: 1 " in html


def test_graphml_valid_with_quotes(tmp_path, monkeypatch):
    out = _run_graph(tmp_path, monkeypatch, [['Акимат "Алматы"', POST]], [[POST, "bob", "", "a", ""]])
    xml.dom.minidom.parse(str(out) + ".graphml")


def test_html_script_injection(tmp_path, monkeypatch):
    out = _run_graph(tmp_path, monkeypatch, [["x</script><b>", POST]], [])
    html = Path(str(out) + ".html").read_text(encoding="utf-8")
    assert "</script><b>" not in html


# --- после ревью: старый кэш, занятый файл, пустые листы, граф без интернета
def test_legacy_list_cache_still_used(apify, tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "ABC123.json").write_text(json.dumps([_comment(1), _comment(2)]), encoding="utf-8")
    assert len(apify()) == 3 and FakeApify.starts == 0


def test_locked_output_saved_next_to_it(tmp_path, monkeypatch):
    out = tmp_path / "c.xlsx"
    real_save = Workbook.save

    def locked(self, path):
        if Path(path) == out:
            raise PermissionError("locked")
        real_save(self, path)
    monkeypatch.setattr(Workbook, "save", locked)
    saved = pc.write_excel(out, [[POST, "u", "", "t", "", ""]])
    assert saved != out and saved.exists()


def test_destructive_empty_comments_sheet_message(tmp_path):
    import find_destructive as fd
    f = tmp_path / "e.xlsx"
    Workbook().save(f)
    with pytest.raises(SystemExit) as e:
        fd.read_comments(f)
    assert "пустой" in str(e.value)


def test_graph_missing_posts_sheet_message(tmp_path, monkeypatch):
    f = tmp_path / "e.xlsx"
    Workbook().save(f)
    monkeypatch.setattr(sys, "argv", ["g", "--posts", str(f), "--comments", str(f)])
    with pytest.raises(SystemExit) as e:
        bg.main()
    assert "Посты" in str(e.value)


def test_graph_inline_js_and_sri(tmp_path, monkeypatch):
    out = _run_graph(tmp_path, monkeypatch, [["akordapress", POST]], [[POST, "bob", "", "a", ""]])
    assert 'integrity="sha384-' in Path(str(out) + ".html").read_text(encoding="utf-8")
    js = tmp_path / "vis.js"
    js.write_text("var vis={};/*</script>*/", encoding="utf-8")
    f = tmp_path / "b.xlsx"
    monkeypatch.setattr(sys, "argv", ["g", "--posts", str(f), "--comments", str(f), "--out", str(out),
                                      "--inline-js", str(js)])
    bg.main()
    html = Path(str(out) + ".html").read_text(encoding="utf-8")
    assert "var vis={}" in html and "unpkg" not in html.split("<body>")[0]


# --- после второго ревью
def _pending(raw, run_id="old7", token=None):
    raw.mkdir(exist_ok=True)
    d = {"run_id": run_id, "params": {"max_comments": 100, "replies": "includeNestedComments"}}
    if token:
        d["token"] = token
    (raw / "ABC123.run.json").write_text(json.dumps(d))


def test_stale_pending_run_404_starts_new(apify, tmp_path):
    FakeApify.known_runs = set()
    _pending(tmp_path / "raw")
    assert len(apify()) == 2
    assert FakeApify.starts == 1 and not (tmp_path / "raw" / "ABC123.run.json").exists()


def test_pending_run_from_other_token_ignored(apify, tmp_path):
    _pending(tmp_path / "raw", token="someoneelse")
    apify()
    assert FakeApify.starts == 1


def test_post_without_comments_is_cached(apify):
    FakeApify.items = []
    apify()
    apify()
    assert FakeApify.starts == 1


def test_partial_refetch_keeps_bigger_cache(apify, tmp_path):
    FakeApify.items = [_comment(i) for i in range(100)]
    apify("--max-comments", "100")
    FakeApify.status, FakeApify.items = "TIMED-OUT", [_comment(i) for i in range(10)]
    rows = apify("--max-comments", "300")
    assert len(rows) == 101
    cached = json.loads((tmp_path / "raw" / "ABC123.json").read_text(encoding="utf-8"))
    assert len(cached["items"]) == 100


def test_errors_only_refetch_keeps_cache(apify):
    FakeApify.items = [_comment(i) for i in range(100)]
    apify("--max-comments", "100")
    FakeApify.items = [{"error": "no_items"}]
    assert len(apify("--max-comments", "300")) == 101


def test_dataset_paging_past_1000(apify):
    FakeApify.items = [_comment(i) for i in range(2500)]
    assert len(apify("--max-comments", "3000")) == 2501


def test_rate_limit_429_is_retried_not_credits(apify):
    FakeApify.start_code, FakeApify.start_fail_times = 429, 1
    FakeApify.start_error = {"error": {"type": "rate-limit-exceeded",
                                       "message": "You have exceeded the rate limit"}}
    assert len(apify()) == 2 and FakeApify.starts == 1


def test_bad_request_not_retried(apify):
    FakeApify.start_code = 400
    FakeApify.start_error = {"error": {"type": "invalid-input", "message": "bad"}}
    apify()
    assert len(FakeApify.bodies) == 1


def test_wrong_token_writes_excel_and_stops(apify, tmp_path):
    FakeApify.start_code = 401
    FakeApify.start_error = {"error": {"type": "user-or-token-not-found", "message": "token invalid"}}
    with pytest.raises(SystemExit) as e:
        apify()
    assert e.value.code == 2 and (tmp_path / "o.xlsx").exists()
