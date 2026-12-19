"""Тесты поиска по словарю. Запуск: python -m pytest tests -q"""
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import find_destructive as fd  # noqa: E402

ROWS = [
    # фраза, формы, категория, подтверждение, язык
    ("кол", "кол; колом", "угрозы", None, "рус"),
    ("убить", "убить; убью; убил", "угрозы", "тварь; надо", "рус"),
    ("аль-каида", "аль-каида; аль каида", "экстремизм", None, "рус"),
    ("өлтір", "өлтір; olтир", "экстремизм", None, "каз"),
    ("жек", "жек", "экстремизм", None, "каз"),
    ("закладка", "закладка; закладки", "наркотики", "купить", "рус"),
    ("сдохнуть", "сдохнуть; сдохни", "угрозы", "сдохнуть; пусть", "рус"),
]
D = fd.Dictionary(ROWS)


def cats(text, wide=False):
    return fd.group_by_category(D.find(text, wide))


def test_whole_word_only():
    assert cats("на колу") == {} and cats("колесо сломалось") == {}
    assert "угрозы" in cats("посадить на кол!")


def test_confirmation_required():
    assert cats("я его убью") == {}
    kw, cf = cats("Убью тебя, тварь")["угрозы"]
    assert kw == ["убью"] and cf == ["тварь"]


def test_confirmation_by_word_start():
    assert cats("убил бы этих тварей")["угрозы"][1] == ["тварей"]


def test_keyword_is_not_its_own_confirmation():
    assert cats("сдохни") == {}
    assert cats("пусть сдохнет, сдохни")["угрозы"][1] == ["пусть"]


def test_wide_mode_marks_unconfirmed():
    assert cats("я его убью", wide=True)["угрозы"][1] == [fd.UNCONFIRMED]


def test_hyphen_and_yo_and_case():
    assert "экстремизм" in cats("АЛЬ-КАИДА")
    assert "экстремизм" in cats("аль—каида")


def test_kazakh_prefix_but_not_short_forms():
    assert cats("полиция шақырсаң өлтіреміз")["экстремизм"][0] == ["өлтіреміз"]
    assert cats("жеке кәсіпкер") == {}


def test_multicategory_gives_row_per_category(tmp_path):
    rows = fd.find_destructive(
        [("p", "u", "pr", "кол и закладка, купить где?")], D)
    assert sorted(r[5] for r in rows) == ["наркотики", "угрозы"]


def test_end_to_end_keeps_other_sheets(tmp_path):
    path = tmp_path / "c.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Комментарии"
    ws.append(["ссылка на пост", "никнейм автора комментария", "ссылка на профиль автора",
               "текст комментария", "дата комментария"])
    ws.append(["https://www.instagram.com/p/A/", "bad", "https://www.instagram.com/bad/",
               "=на кол его", "2026-01-01 10:00"])
    ws.append(["https://www.instagram.com/p/A/", "ok", "https://www.instagram.com/ok/",
               "молодцы", "2026-01-01 10:00"])
    wb.save(path)
    rows = fd.find_destructive(fd.read_comments(path), D)
    fd.write_excel(path, rows)
    wb = load_workbook(path)
    assert wb.sheetnames == ["Комментарии", "Деструктив"]
    out = list(wb["Деструктив"].iter_rows(values_only=True))
    assert out[0][:6] == tuple(fd.HEADERS[:6])
    assert out[1] == ("https://www.instagram.com/p/A/", "bad", "https://www.instagram.com/bad/",
                      "=на кол его", "кол", "угрозы", None)
    assert len(out) == 2


# --- после ревью: подтверждения, казахские окончания, нормализация текста
R2 = [
    ("жек", "жек", "экстремизм", "өлтір; жек көр; жою", "каз"),
    ("убить", "убить; убили", "угрозы", "найду; тварь", "рус"),
    ("игил", "игил", "экстремизм", "стать; совершу", "рус"),
    ("сдохнуть", "сдохнуть", "угрозы", "пусть", "рус"),
    ("негр", "негр", "экстремизм", None, "рус"),
    ("суицид", "суицид", "суицид", None, "рус"),
    ("барыга", "барыга; барыг", "наркотики", "барыга", "рус"),
    ("сирия", "сирия; seriya", "экстремизм", None, "рус"),
    ("өлтір", "өлтір; oltir", "экстремизм", None, "каз"),
]
D2 = fd.Dictionary(R2)


def c2(text, wide=False):
    return fd.group_by_category(D2.find(text, wide))


def test_multiword_confirmation_may_contain_keyword():
    assert c2("мен ақ жігіттерді жек көремін")["экстремизм"][1] == ["жек көремін"]
    assert c2("жек") == {}


def test_short_kazakh_confirmation_by_prefix():
    assert c2("оларды жек көремін")["экстремизм"][1] == ["жек көремін"]
    assert c2("оларды жек өлтіреміз")["экстремизм"][1] == ["өлтіреміз"]


def test_short_russian_stems_need_real_ending():
    assert c2("Тела найдены, убили двоих") == {}
    assert c2("Хорошая статья про ИГИЛ") == {}
    assert c2("сдохнуть можно, пустой день") == {}
    assert c2("найду и убью, убили бы") != {}            # «найду» как есть
    assert c2("убили этих тварей")["угрозы"][1] == ["тварей"]
    assert c2("ИГИЛ, совершения терактов")["экстремизм"][1] == ["совершения"]


def test_keyword_repeat_confirms_as_dictionary_intends():
    assert c2("барыга") == {}
    assert "наркотики" in c2("барыг ловят, барыга сидит")


def test_kazakh_suffix_on_russian_word_and_russian_case():
    assert c2("мені негрдің ұрығына")["экстремизм"][0] == ["негрдің"]
    assert c2("близка к суициду")["суицид"][0] == ["суициду"]
    assert c2("суицидальный") == {}                     # не любое продолжение
    assert c2("негрды") == {}                           # казахский суффикс — только в казахском тексте


def test_unicode_lookalikes_mentions_apostrophes():
    import unicodedata
    assert c2(unicodedata.normalize("NFD", "близка к суициду")) != {}
    assert fd.tokenize("кәпiрлер мəнгiлiк") == ["кәпірлер", "мәнгілік"]   # латинские i, ə
    assert c2("@seriya_news молодцы") == {}
    assert "экстремизм" in c2("o'ltiremiz")
