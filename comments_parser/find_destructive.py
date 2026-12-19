#!/usr/bin/env python3
"""
Этап 3. Выявление деструктивного поведения по словарю.

Берёт лист «Комментарии» (выход parse_comments.py) и словарь деструктива
(лист «Словарь»: фраза | формы | категория | подтверждение | язык | обоснование),
находит в комментариях слова из словаря и пишет лист «Деструктив»:
  ссылка на пост | никнейм автора комментария | ссылка на профиль автора |
  текст комментария | найденное ключевое слово | категория | подтверждение

Как работает поиск:
  * текст приводится к нижнему регистру, ё→е, дефисы → пробелы, ищутся ЦЕЛЫЕ слова
    (форма «кол» не срабатывает на «колесо»), многословные формы — подряд идущими словами;
  * если у фразы заполнена колонка «подтверждение», совпадение засчитывается, только
    когда в том же комментарии есть хотя бы одно слово подтверждения (по началу слова:
    «убить» ловит и «убить», и «убил»/«убью», если это формы из словаря);
  * если подтверждение пустое, достаточно самого слова;
  * с флагом --wide берутся и слова без подтверждения, в колонке «подтверждение»
    у них стоит «нет (проверить)» — удобно фильтровать;
  * казахские формы ищутся по началу слова (агглютинация: «өлтір» → «өлтіреміз»).
Одна строка = комментарий + категория; несколько найденных слов одной категории
перечисляются через запятую.

Примеры:
  python find_destructive.py --comments comments.xlsx --dict Словарь_деструктива.xlsx
      (лист «Деструктив» добавится в comments.xlsx, остальные листы не трогаются)
  python find_destructive.py --comments comments.xlsx --dict dict.xlsx --output result.xlsx
  python find_destructive.py --eval Тестовая_выборка.xlsx --dict dict.xlsx
      (проверка на размеченной выборке: точность/полнота по категориям)

Нужен только openpyxl:  pip install openpyxl
"""
import argparse
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font

OUT_SHEET = "Деструктив"
IN_SHEET = "Комментарии"
DICT_SHEET = "Словарь"
HEADERS = ["ссылка на пост", "никнейм автора комментария", "ссылка на профиль автора",
           "текст комментария", "найденное ключевое слово", "категория", "подтверждение"]

# ---------------------------------------------------------------- нормализация

# Казахский агглютинативный: «өлтір» должно ловить «өлтіреміз», «чурк» — «чуркалардың».
# Поэтому казахские формы ищутся по началу слова (если в форме не меньше PREFIX_MIN букв;
# короткие вроде «жек», «қыр» — только целым словом, иначе «жеке», «қырық» дадут мусор).
PREFIX_MIN = 4
UNCONFIRMED = "нет (проверить)"

_TOKEN_RE = re.compile(r"[\w*]+")
_HYPHENS = str.maketrans({c: " " for c in "-‐‑‒–—―_"})
_MENTION_RE = re.compile(r"@[\w.]+")
_APOSTROPHE_RE = re.compile(r"(?<=[^\W\d_])['’ʼ`´](?=[^\W\d_])")   # o'ltiremiz -> oltiremiz
_CYRILLIC_RE = re.compile(r"[а-яәғқңөұүһі]")
_LATIN_RE = re.compile(r"[a-zə]")
# Латинские буквы-двойники внутри кириллического слова («кәпiрлер» с латинской i, «мəнгiлiк»).
# Латинская i → казахская і, если в слове есть другие казахские буквы, иначе → русская и
# («убiть» → «убить»). h не трогаем: это может быть и «н», и казахская «һ».
_LOOKALIKE = str.maketrans("aceopxyəkmtb", "асеорхуәкмтв")
KAZ_LETTERS = set("әғқңөұүһі")


def _fix_mixed(tok):
    if _LATIN_RE.search(tok) and _CYRILLIC_RE.search(tok):
        tok = tok.translate(_LOOKALIKE)
        tok = tok.replace("i", "і" if any(ch in KAZ_LETTERS for ch in tok) else "и")
    return tok


def tokenize(text) -> list:
    """Слова текста в нижнем регистре; ё→е; «*» внутри слова сохраняется (su***d).
    @упоминания выбрасываются (ник «seriya_news» — не слово «сирия»), Unicode
    приводится к NFC, латинские двойники в кириллическом слове заменяются кириллицей."""
    if not text:
        return []
    t = unicodedata.normalize("NFC", str(text)).lower().replace("ё", "е")
    t = _MENTION_RE.sub(" ", t)
    t = _APOSTROPHE_RE.sub("", t).translate(_HYPHENS)
    toks = (_fix_mixed(tok.strip("*")) for tok in _TOKEN_RE.findall(t))
    return [tok for tok in toks if tok]


def is_kazakh(tok) -> bool:
    return any(ch in KAZ_LETTERS for ch in tok)


# Русские окончания: подтверждение «тварь» ловит «твари/тварей», но «найду» не ловит
# «найдены», а «стать» не ловит «статья». Для слов на «ь» набор уже (иначе «пусть»
# поймает «пустой»).
_RU_ENDINGS = frozenset(
    "а я о е и ы у ю ь й ом ем ой ей ою ею ам ям ах ях ами ями ов ев ью ые ий ый ая ое ую "
    "ого его ому ему ым им ых их ешь ет ете ут ют ишь ит ите ат ят ал ала ало али ил ила ило или "
    "ла ло ли л".split())
_RU_SOFT_ENDINGS = frozenset("ь и ей ью я ям ями ях е ю".split())
_RU_VOWELS = "ьйаяоеиыуюъ"


def ru_word_matches(tok, word):
    """Слово подтверждения (рус.) совпадает с токеном с учётом окончания."""
    if tok == word:
        return True
    if len(word) < 4:
        return False
    if word[-1] in _RU_VOWELS:
        stem, endings = word[:-1], (_RU_SOFT_ENDINGS if word[-1] == "ь" else _RU_ENDINGS)
    else:
        stem, endings = word, _RU_ENDINGS
    if len(stem) < 3 or not tok.startswith(stem):
        return False
    # длинная основа («соверш», «смерт») — по началу слова, как раньше: «совершения», «смертная»;
    # короткая («найд», «стат», «пуст») — только с окончанием, иначе «найдены», «статья», «пустой»
    return len(stem) >= 5 or tok[len(stem):] in endings


def kz_word_matches(tok, word):
    """Казахское слово подтверждения — по началу слова (агглютинация: «көр» → «көремін»)."""
    return tok == word or (len(word) >= 3 and tok.startswith(word))


def split_list(cell) -> list:
    return [p.strip() for p in str(cell or "").split(";") if p.strip()]


# ---------------------------------------------------------------- словарь

class Entry:
    __slots__ = ("phrase", "category", "lang", "kaz", "confirm")

    def __init__(self, phrase, category, lang, kaz, confirm):
        self.phrase, self.category, self.lang, self.kaz = phrase, category, lang, kaz
        # confirm: [(токены, loose)] — loose=True: слово из колонки «подтверждение»,
        # ищется с окончаниями; False: форма из словаря, ищется точно
        self.confirm = confirm


# Казахские окончания после русского слова: «негрдің», «нигерлері», «чуркалар».
_KAZ_SUFFIXES = tuple(
    "лар лер дар дер тар тер дың дің тың тің ның нің ға ге қа ке на не да да де та те "
    "дан ден тан тен нан нен мен бен пен ды ді ты ті ны ні сы сі ым ім ың ің".split())
# Русские падежные окончания для словарной формы на согласную: «суицид» → «суициду».
_RU_NOUN_ENDINGS = frozenset("а у ом е ы ов ам ами ах ой ем и ей ям ями ях".split())


def _keyword_word_ok(tok, w, kaz, kz_text):
    """Слово текста tok совпадает со словом формы w. kz_text — в тексте есть казахские буквы."""
    if tok == w:
        return True
    if len(w) < PREFIX_MIN or not tok.startswith(w):
        return False
    if kaz:
        return True
    rest = tok[len(w):]
    if is_kazakh(rest) or (kz_text and rest.startswith(_KAZ_SUFFIXES)):
        return True
    return len(w) >= 5 and w[-1] not in _RU_VOWELS and rest in _RU_NOUN_ENDINGS


class Dictionary:
    def __init__(self, rows):
        """rows: (фраза, формы, категория, подтверждение, язык)."""
        self.entries = []
        self.index = defaultdict(list)          # первое слово формы -> [(токены формы, Entry)]
        self.prefix_index = defaultdict(list)   # первые 3 буквы -> [(токены формы, Entry)]
        forms_of = defaultdict(set)             # фраза -> все формы (для подтверждений)
        raw = []
        for phrase, forms, category, confirm, lang in rows:
            if not phrase or not category:
                continue
            phrase = " ".join(tokenize(phrase))
            if not phrase:
                continue
            form_list = split_list(forms) + [phrase]
            token_forms = {tuple(tokenize(f)) for f in form_list}
            token_forms.discard(())
            forms_of[phrase] |= token_forms
            lang = str(lang or "").strip()
            kaz = "каз" in lang.lower() or "kaz" in lang.lower() or is_kazakh(phrase)
            raw.append((phrase, token_forms, str(category).strip(), split_list(confirm), lang, kaz))
        for phrase, token_forms, category, confirm, lang, kaz in raw:
            patterns = {}
            for c in confirm:
                ct = tuple(tokenize(c))
                if not ct:
                    continue
                patterns[ct] = True
                for f in forms_of.get(" ".join(ct), ()):
                    patterns.setdefault(f, False)
            e = Entry(phrase, category, lang, kaz, sorted(patterns.items()))
            self.entries.append(e)
            for tf in token_forms:
                self.index[tf[0]].append((tf, e))
                if len(tf[0]) >= PREFIX_MIN:
                    self.prefix_index[tf[0][:3]].append((tf, e))

    @classmethod
    def from_excel(cls, path: Path):
        wb, header, rows = open_sheet(path, DICT_SHEET)

        def col(name):
            if name not in header:
                sys.exit(f"В словаре нет колонки «{name}». Есть: {header}")
            return header.index(name)

        ip, iff, ic, icf = col("фраза"), col("формы"), col("категория"), col("подтверждение")
        il = header.index("язык") if "язык" in header else None
        get = lambda r, i: r[i] if i is not None and i < len(r) else None  # noqa: E731
        data = [(get(r, ip), get(r, iff), get(r, ic), get(r, icf), get(r, il) or "")
                for r in rows if r]
        wb.close()
        return cls(data)

    # ------------------------------------------------------------ поиск

    def find(self, text, wide=False):
        """Возвращает [(Entry, найденная форма, слово-подтверждение или '')].
        wide=True: слова без найденного подтверждения тоже возвращаются,
        с пометкой UNCONFIRMED в поле подтверждения."""
        toks = tokenize(text)
        if not toks:
            return []
        kz_text = any(is_kazakh(t) for t in toks)
        candidates = []                         # (Entry, форма, позиции)
        for i, t in enumerate(toks):
            found = set()
            for tf, e in self.index.get(t, ()):
                n = len(tf)
                if tuple(toks[i:i + n]) == tf:
                    candidates.append((e, " ".join(tf), frozenset(range(i, i + n))))
                    found.add((id(e), tf))
            for tf, e in self.prefix_index.get(t[:3], ()):
                n = len(tf)
                if (id(e), tf) in found or i + n > len(toks):
                    continue
                if all(_keyword_word_ok(toks[i + k], tf[k], e.kaz, kz_text) for k in range(n)):
                    candidates.append((e, " ".join(toks[i:i + n]), frozenset(range(i, i + n))))
        # Само найденное слово себя не подтверждает, а второе вхождение — может:
        # в словаре это заложено намеренно («өлтір» в подтверждениях «өлтір»).
        hits, seen = [], set()
        for e, form, pos in candidates:
            if id(e) in seen:
                continue
            conf = ""
            if e.confirm:
                conf = self._confirmation(toks, e, pos)
                if not conf:
                    if not wide:
                        continue
                    conf = UNCONFIRMED
            seen.add(id(e))
            hits.append((e, form, conf))
        return hits

    @staticmethod
    def _confirmation(toks, e, exclude):
        """Первое по тексту слово подтверждения (вне самого ключевого слова) или ''.
        Многословное подтверждение может включать ключевое слово («жек көр» для «жек»),
        но не может состоять только из него."""
        for i in range(len(toks)):
            for p, loose in e.confirm:
                n = len(p)
                if i + n > len(toks):
                    continue
                span = set(range(i, i + n))
                if span <= exclude:
                    continue
                ok = True
                for k in range(n):
                    tok, w = toks[i + k], p[k]
                    if tok == w:
                        continue
                    if not loose or i + k in exclude:
                        ok = False
                    elif e.kaz or is_kazakh(tok) or is_kazakh(w):
                        ok = kz_word_matches(tok, w)
                    else:
                        ok = ru_word_matches(tok, w)
                    if not ok:
                        break
                if ok:
                    return " ".join(toks[i:i + n])
        return ""


def group_by_category(hits):
    """[(Entry, форма, подтв.)] -> {категория: (ключевые слова, подтверждения)}."""
    out = {}
    for e, form, conf in hits:
        kw, cf = out.setdefault(e.category, ([], []))
        if form not in kw:
            kw.append(form)
        if conf and conf not in cf:
            cf.append(conf)
    for kw, cf in out.values():          # есть настоящее подтверждение — пометка не нужна
        if len(cf) > 1 and UNCONFIRMED in cf:
            cf.remove(UNCONFIRMED)
    return out


# ---------------------------------------------------------------- вход / выход

def open_sheet(path: Path, sheet=None, data_only=True):
    """→ (книга, заголовок в нижнем регистре, итератор строк). Понятные ошибки вместо трейсбека."""
    if not path.exists():
        sys.exit(f"Нет файла {path}")
    try:
        wb = load_workbook(path, read_only=True, data_only=data_only)
    except Exception as e:  # noqa: BLE001 — битый/не тот формат
        sys.exit(f"Не удалось открыть {path.name} как Excel (.xlsx): {e}")
    ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    first = next(rows, None)
    if first is None:
        sys.exit(f"Лист «{ws.title}» в {path.name} пустой")
    return wb, [str(h or "").strip().lower() for h in first], rows


def read_comments(path: Path):
    # data_only=False: комментарий «=))» мог попасть в файл как формула — берём сам текст
    wb, header, rows = open_sheet(path, IN_SHEET, data_only=False)

    def find_col(*must):
        return next((i for i, h in enumerate(header) if all(m in h for m in must)), None)

    i_post = find_col("ссылка", "пост")
    i_nick = find_col("никнейм")
    i_prof = find_col("профил")
    i_text = find_col("текст")
    if i_text is None:
        sys.exit(f"В {path.name} не найдена колонка с текстом комментария. Есть: {header}")
    get = lambda r, i: (r[i] if i is not None and i < len(r) else "") or ""  # noqa: E731
    out = [(get(r, i_post), get(r, i_nick), get(r, i_prof), get(r, i_text)) for r in rows if r]
    wb.close()
    return out


def find_destructive(comments, dictionary, wide=False):
    rows = []
    for post, nick, prof, text in comments:
        for cat, (kw, cf) in group_by_category(dictionary.find(text, wide)).items():
            rows.append([post, nick, prof, text, ", ".join(kw), cat, ", ".join(cf)])
    return rows


def clean_cell(v):
    return ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v


def write_excel(path: Path, rows):
    """Пишет лист «Деструктив»; если файл есть, заменяет только этот лист."""
    if path.exists():
        wb = load_workbook(path)
        if OUT_SHEET in wb.sheetnames:
            idx = wb.sheetnames.index(OUT_SHEET)
            del wb[OUT_SHEET]
            ws = wb.create_sheet(OUT_SHEET, idx)
        else:
            ws = wb.create_sheet(OUT_SHEET)
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = OUT_SHEET
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append([clean_cell(v) for v in r])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.data_type = "s"
    for col, width in zip("ABCDEFG", (45, 25, 45, 80, 25, 16, 20)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return safe_save(wb, path)


def safe_save(wb, path: Path) -> Path:
    """Если файл открыт в Excel (Windows не даёт писать) — сохраняет рядом под другим именем."""
    try:
        wb.save(path)
        return path
    except PermissionError:
        alt = path.with_name(f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S}{path.suffix}")
        wb.save(alt)
        print(f"Не удалось записать {path} (файл открыт в Excel?). Сохранено в {alt}")
        return alt


# ---------------------------------------------------------------- проверка на выборке

def evaluate(sample_path: Path, dictionary, errors_path: Path = None, wide=False):
    """Выборка: текст | деструктив (да/нет) | категория | язык | вид | примечание."""
    wb, header, rows = open_sheet(sample_path)
    missing = [c for c in ("текст", "деструктив", "категория") if c not in header]
    if missing:
        sys.exit(f"В выборке нет колонок {missing}. Есть: {header}")
    it, iy, ic = header.index("текст"), header.index("деструктив"), header.index("категория")
    ik = header.index("вид") if "вид" in header else None
    data = [r for r in rows if r and any(r)]
    wb.close()

    tp, fp, fn = Counter(), Counter(), Counter()
    by_kind = defaultdict(Counter)
    errors = []
    for r in data:
        text, gold_yes, gold_cat = r[it], str(r[iy]).strip().lower() == "да", r[ic]
        kind = r[ik] if ik is not None else ""
        cats = group_by_category(dictionary.find(text, wide))
        found = set(cats)
        flagged = bool(found)
        by_kind[kind]["всего"] += 1
        by_kind[kind]["найдено"] += flagged
        for c in found:
            if gold_yes and c == gold_cat:
                tp[c] += 1
            else:
                fp[c] += 1
                errors.append(["ложное срабатывание", kind, gold_cat, c, ", ".join(cats[c][0]),
                               ", ".join(cats[c][1]), text])
        if gold_yes and gold_cat not in found:
            fn[gold_cat] += 1
            errors.append(["пропуск", kind, gold_cat, ", ".join(found), "", "", text])

    print(f"Выборка: {len(data)} текстов\n")
    print(f"{'категория':<15}{'верно':>7}{'ложно':>7}{'пропуск':>9}{'точность':>10}{'полнота':>9}")
    for c in sorted(set(tp) | set(fp) | set(fn)):
        p = tp[c] / (tp[c] + fp[c]) if tp[c] + fp[c] else 0
        rc = tp[c] / (tp[c] + fn[c]) if tp[c] + fn[c] else 0
        print(f"{c:<15}{tp[c]:>7}{fp[c]:>7}{fn[c]:>9}{p:>10.0%}{rc:>9.0%}")
    T, F, N = sum(tp.values()), sum(fp.values()), sum(fn.values())
    print(f"{'ИТОГО':<15}{T:>7}{F:>7}{N:>9}{T / max(T + F, 1):>10.0%}{T / max(T + N, 1):>9.0%}")
    print("\nДоля текстов с находками по виду:")
    for k, c in by_kind.items():
        print(f"  {str(k or '—'):<12} {c['найдено']:>4} из {c['всего']:<4} ({c['найдено'] / c['всего']:.0%})")

    if errors_path:
        wb = Workbook()
        ws = wb.active
        ws.title = "Ошибки"
        ws.append(["тип", "вид", "категория (разметка)", "категория (скрипт)",
                   "ключевое слово", "подтверждение", "текст"])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for e in errors:
            ws.append([clean_cell(v) for v in e])
        ws.column_dimensions["G"].width = 100
        ws.auto_filter.ref = ws.dimensions
        print(f"\nОшибки записаны в {safe_save(wb, errors_path)}")


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Поиск деструктивных комментариев по словарю (этап 3)")
    ap.add_argument("--dict", required=True, help="Excel-словарь (лист «Словарь»)")
    ap.add_argument("--comments", help="Excel с листом «Комментарии» (выход parse_comments.py)")
    ap.add_argument("--output", help="куда писать лист «Деструктив» (по умолчанию — в --comments)")
    ap.add_argument("--eval", help="размеченная выборка для проверки качества вместо поиска")
    ap.add_argument("--errors", help="с --eval: Excel со списком ошибок")
    ap.add_argument("--wide", action="store_true",
                    help="брать и слова без подтверждения (помечаются «нет (проверить)»): "
                         "находок примерно вдвое больше, но и ложных больше")
    args = ap.parse_args()

    dictionary = Dictionary.from_excel(Path(args.dict))
    print(f"Словарь: {len(dictionary.entries)} фраз")

    if args.eval:
        evaluate(Path(args.eval), dictionary, Path(args.errors) if args.errors else None,
                 args.wide)
        return
    if not args.comments:
        ap.error("нужен --comments (или --eval)")
    comments = read_comments(Path(args.comments))
    rows = find_destructive(comments, dictionary, args.wide)
    out = Path(args.output or args.comments)
    out = write_excel(out, rows)
    n_comments = len({(r[0], r[1], r[3]) for r in rows})
    print(f"Комментариев: {len(comments)}, с признаками деструктива: {n_comments} "
          f"(строк в листе: {len(rows)})")
    for cat, n in Counter(r[5] for r in rows).most_common():
        print(f"  {cat}: {n}")
    print(f"Записано в {out}, лист «{OUT_SHEET}»")


if __name__ == "__main__":
    main()
