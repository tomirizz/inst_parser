/* Общий код: навигация, сбор, таблица комментариев, настройки. */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = new Intl.NumberFormat("ru-RU");
const TZ = 5;

function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(new Date(iso).getTime() + TZ * 3600e3);
  return d.toISOString().slice(0, 16).replace("T", " ");
}
function shortcode(url) { const m = /\/p\/([^/]+)/.exec(url || ""); return m ? m[1] : url; }

const plural = (n, one, few, many) => {
  const m = n % 10, h = n % 100;
  if (m === 1 && h !== 11) return one;
  if (m >= 2 && m <= 4 && (h < 12 || h > 14)) return few;
  return many;
};
/** Число со словом в нужной форме: pl(5, ["пост", "поста", "постов"]) → «5 постов». */
const pl = (n, forms) => `${nf.format(n)} ${plural(n, ...forms)}`;
const W = {
  comment: ["комментарий", "комментария", "комментариев"],
  commentGen: ["комментария", "комментариев", "комментариев"],   // «до 1 комментария, до 5 комментариев»
  reply: ["ответ", "ответа", "ответов"],
  replyGen: ["ответа", "ответов", "ответов"],
  post: ["пост", "поста", "постов"],
  account: ["аккаунт", "аккаунта", "аккаунтов"],
  link: ["ссылка", "ссылки", "ссылок"],
};

/* Человеческие даты: «16 дек, 14:54» по времени Казахстана и «2 ч назад». */
const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
function fmtHuman(iso) {
  if (!iso) return "";
  const d = new Date(new Date(iso).getTime() + TZ * 3600e3), p2 = (x) => String(x).padStart(2, "0");
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}, ${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`;
}
function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return "только что";
  const m = Math.round(s / 60); if (m < 60) return `${m} мин назад`;
  const h = Math.round(m / 60); if (h < 24) return `${h} ч назад`;
  const d = Math.round(h / 24); if (d === 1) return "вчера";
  return `${d} ${plural(d, "день", "дня", "дней")} назад`;
}
const daysSince = (iso) => (iso ? (Date.now() - new Date(iso).getTime()) / 864e5 : Infinity);
function isoDay(daysAgo) {
  const d = new Date(Date.now() - daysAgo * 864e5), p2 = (x) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
}

async function api(path, opts = {}) {
  const r = await fetch(path, opts.body && !(opts.body instanceof FormData)
    ? { ...opts, headers: { "Content-Type": "application/json" }, body: JSON.stringify(opts.body) } : opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = data.detail;
    throw new Error(Array.isArray(d) ? d.map((x) => x.msg).join("; ") : d || `Ошибка ${r.status}`);
  }
  return data;
}

/** Всплывающее сообщение; actions — кнопки [{label, run}], с ними сообщение держится дольше. */
function toast(msg, kind = "", actions = []) {
  const el = document.createElement("div");
  el.className = "toast" + (kind ? ` toast--${kind}` : "");
  const text = document.createElement("span");
  text.textContent = msg;
  el.append(text);
  if (actions.length) {
    const row = document.createElement("div");
    row.className = "toast-actions";
    actions.forEach((a) => {
      const b = document.createElement("button");
      b.className = "toast-btn"; b.textContent = a.label;
      b.onclick = () => { a.run(); el.remove(); };
      row.append(b);
    });
    el.append(row);
  }
  $("#toasts").append(el);
  setTimeout(() => el.remove(), actions.length ? 12000 : 5000);
}

/** Окно подтверждения. typeWord — слово, которое нужно ввести (для необратимых действий). */
function askConfirm({ title, html, ok = "Подтвердить", danger = false, typeWord = "" }) {
  const dlg = $("#confirm-dialog"), okBtn = $("#confirm-ok"), field = $("#confirm-type-field"), input = $("#confirm-type");
  $("#confirm-title").textContent = title;
  $("#confirm-body").innerHTML = html;
  okBtn.textContent = ok;
  okBtn.className = "btn " + (danger ? "btn--danger-solid" : "btn--primary");
  field.hidden = !typeWord;
  input.value = "";
  okBtn.disabled = !!typeWord;
  input.oninput = () => { okBtn.disabled = input.value.trim().toLowerCase() !== typeWord; };
  input.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); if (!okBtn.disabled) dlg.close("ok"); } };
  $("#confirm-type-label").textContent = typeWord ? `Чтобы подтвердить, введите слово «${typeWord}»` : "";
  return new Promise((resolve) => {
    dlg.returnValue = "";
    dlg.onclose = () => resolve(dlg.returnValue === "ok");
    dlg.showModal();
    (typeWord ? input : $("#confirm-cancel")).focus();
  });
}

/* ---------------- навигация ---------------- */
const pages = {};
let currentPage = null;
function show(name) {
  if (name === "collect") name = "home";          // старые ссылки ведут на главную
  const wantSettings = name === "settings";
  if (wantSettings || !$(`#page-${name}`)) name = "home";
  $$(".nav-item").forEach((b) => b.setAttribute("aria-current", b.dataset.page === name ? "page" : "false"));
  $$(".page").forEach((p) => p.classList.toggle("is-active", p.id === `page-${name}`));
  currentPage = name;
  pages[name]?.();
  if (wantSettings) openSettings();
  return name;
}
/** Переход с записью в историю браузера: кнопка «Назад» возвращает на прошлую страницу. */
function go(name) {
  const n = show(name);
  if (location.hash.slice(1) !== n) history.pushState(null, "", `#${n}`);
}
window.addEventListener("popstate", () => { const n = location.hash.slice(1) || "home"; if (n !== currentPage) show(n); });
window.addEventListener("hashchange", () => { const n = location.hash.slice(1) || "home"; if (n !== currentPage) show(n); });
$$(".nav-item").forEach((b) => b.addEventListener("click", () => go(b.dataset.page)));
document.addEventListener("click", (e) => { const a = e.target.closest("[data-goto]"); if (a) { e.preventDefault(); go(a.dataset.goto); } });

/* ---------------- статус и итоги ---------------- */
let STATUS = null;
async function refreshStatus() {
  STATUS = await api("/api/status");
  renderTotals();
  renderHomeStatus();
  $("#token-warning").hidden = STATUS.token;
  $("#tok-state").className = "badge " + (STATUS.token ? "badge--success" : "badge--warning");
  $("#tok-state").textContent = STATUS.token ? "Токен задан" : "Токена нет";
  $("#tok-hint").textContent = STATUS.token_hint;
  const eng = $("#engine");
  if (!eng.options.length) {
    eng.innerHTML = Object.keys(STATUS.engines).map((k) => `<option value="${k}">${esc(ENGINE_INFO[k]?.name || k)}</option>`).join("");
    applyEngine();
  }
  setStartState();
}

function renderTotals() {
  const s = STATUS.stats, lr = STATUS.last_run;
  const delta = lr && lr.added > 0 ? `+${nf.format(lr.added)} за последний сбор` : "";
  const cards = [
    { n: s.comments, label: plural(s.comments, ...W.comment), go: "comments", title: "Открыть таблицу комментариев",
      sub: [s.replies ? `и ${pl(s.replies, W.reply)}` : "", delta].filter(Boolean).join(" · ") },
    { n: s.authors, label: plural(s.authors, "автор", "автора", "авторов"), go: "graph", title: "Открыть граф авторов", sub: "" },
    { n: s.posts_scraped, label: plural(s.posts_scraped, "пост собран", "поста собрано", "постов собрано"), go: "comments",
      title: "Открыть таблицу комментариев", sub: `из ${nf.format(s.posts)} ${plural(s.posts, "найденного", "найденных", "найденных")}` },
    { n: s.accounts, label: plural(s.accounts, ...W.account), act: "accounts", title: "Перейти к списку аккаунтов", sub: "" },
  ];
  $("#totals").innerHTML = cards.map((c) => `
    <button class="total" ${c.go ? `data-goto="${c.go}"` : `data-act="${c.act}"`} title="${c.title}">
      <span class="total-num">${nf.format(c.n)}</span><span class="total-label">${c.label}</span>${c.sub ? `<span class="total-sub">${esc(c.sub)}</span>` : ""}</button>`).join("");
}
$("#totals").addEventListener("click", (e) => {
  if (!e.target.closest('[data-act="accounts"]')) return;
  setSource("accounts");
  $("#source-card").scrollIntoView({ behavior: "smooth", block: "start" });
  setTimeout(() => $("#acc-filter").focus({ preventScroll: true }), 350);
});

function renderHomeStatus() {
  const lr = STATUS.last_run, last = STATUS.stats.last_scraped, el = $("#home-status");
  if (lr && lr.finished) {
    const how = { stopped: "остановлен, ", error: "с ошибкой, " }[lr.state] || "";
    el.innerHTML = `Последний сбор <span title="${esc(fmtDate(lr.finished))} (UTC+5)">${esc(fmtHuman(lr.finished))}, ${esc(ago(lr.finished))}</span>: `
      + `${how}+${esc(pl(lr.added, W.comment))}, $${(lr.cost || 0).toFixed(2)}`;
  } else if (last) {
    el.innerHTML = `Данные обновлены <span title="${esc(fmtDate(last))} (UTC+5)">${esc(fmtHuman(last))}, ${esc(ago(last))}</span>`;
  } else {
    el.textContent = "Сбора ещё не было. Отметьте аккаунты ниже и запустите сбор.";
  }
}

/* ---------------- баланс Apify ---------------- */
let USAGE = null, PLAN = "";
async function loadUsage() {
  if (!STATUS?.token) { USAGE = null; renderUsage(); return; }
  USAGE = await api("/api/apify/usage").catch((e) => ({ ok: false, error: e.message }));
  if (USAGE.ok && USAGE.plan !== PLAN) { PLAN = USAGE.plan; applyEngine(); }
  renderUsage();
  updateEstimate();
}
function renderUsage() {
  let short = "", full = "";
  if (USAGE?.ok) {
    short = USAGE.limit ? `В Apify осталось $${USAGE.left.toFixed(2)} из $${USAGE.limit.toFixed(2)}` : `Потрачено в Apify: $${USAGE.used.toFixed(2)}`;
    full = USAGE.limit
      ? `На счёте Apify осталось $${USAGE.left.toFixed(2)} из $${USAGE.limit.toFixed(2)} на этот месяц (потрачено $${USAGE.used.toFixed(2)})`
      : `Потрачено в Apify за месяц: $${USAGE.used.toFixed(2)}`;
    if (PLAN) full += `, план ${PLAN}`;
    if (USAGE.cycle_end) full += `. Новый месяц Apify с ${fmtHuman(USAGE.cycle_end).split(",")[0]}`;
  } else if (USAGE) short = full = "Баланс Apify сейчас недоступен";
  $("#apify-left").textContent = short;
  $("#apify-left").title = full;
  $("#tok-usage").textContent = full;
}

/* ---------------- сборщики ---------------- */
// freeMax / freeReplies — ограничения бесплатного плана Apify (проверено на практике)
const ENGINE_INFO = {
  official: { name: "Apify, официальный", freeMax: 15, freeReplies: false,
    hint: "Около $0.0026 за комментарий" },
  apidojo: { name: "apidojo, с ответами", freeWarn: true,
    hint: "Собирает и ответы",
    freeHint: "На бесплатном плане отдаёт только 10 комментариев, дальше пустые заглушки: нужен платный план" },
  supreme: { name: "supreme_coder, дешёвый",
    hint: "Около $0.001 за комментарий, но бывает очень медленным и иногда зависает" },
};
const isFree = () => !PLAN || /free/i.test(PLAN);   // план ещё неизвестен — считаем бесплатным, так безопаснее
function caps() {
  const eng = $("#engine").value || "official", info = ENGINE_INFO[eng] || {}, free = isFree();
  return { eng, info, max: free && info.freeMax ? info.freeMax : 5000, replies: !(free && info.freeReplies === false) };
}
/** Подстроить поля под возможности выбранного сборщика, а не только написать о них. */
function applyEngine() {
  const c = caps(), mc = $("#max-c"), r = $("#replies");
  mc.max = c.max;
  if (+mc.value > c.max) { mc.dataset.want = mc.value; mc.value = c.max; }
  else if (mc.dataset.want) { mc.value = Math.min(+mc.dataset.want, c.max); if (+mc.dataset.want <= c.max) delete mc.dataset.want; }
  $("#max-c-hint").textContent = c.max < 5000 ? `На бесплатном плане не больше ${c.max}` : "";
  const eh = $("#engine-hint");
  eh.textContent = [c.info.hint, isFree() && c.info.freeHint].filter(Boolean).join(" ");
  eh.classList.toggle("field-hint--warn", isFree() && !!c.info.freeWarn);
  if (!c.replies) {
    if (!r.disabled) r.dataset.was = r.checked ? "1" : "0";
    r.checked = false; r.disabled = true;
  } else if (r.disabled) {
    r.disabled = false; r.checked = r.dataset.was !== "0";
  }
  $("#max-r").disabled = !r.checked;
  $("#replies-note").hidden = c.replies;
  $("#replies-fields").hidden = !c.replies;
  updateEstimate();
}
$("#engine").addEventListener("change", applyEngine);
$("#replies").addEventListener("change", (e) => { $("#max-r").disabled = !e.target.checked; updateEstimate(); });
$("#replies-switch").onclick = () => { $("#engine").value = "apidojo"; $("#replies").dataset.was = "1"; applyEngine(); };
$("#max-c").addEventListener("input", (e) => delete e.target.dataset.want);

/* ---------------- проверка полей ---------------- */
const NUM_FIELDS = ["#posts-per", "#max-c", "#max-r", "#budget"];
function fieldError(el) {
  if (el.disabled || el.closest("[hidden]")) return "";
  const v = el.value.trim();
  if (v === "") return el.id === "budget" ? "" : "Заполните поле";   // пустой лимит = без лимита
  const n = Number(v);
  if (!Number.isFinite(n)) return "Нужно число";
  if (el.id !== "budget" && !Number.isInteger(n)) return "Нужно целое число";
  if (n < +el.min || n > +el.max) return `Допустимо от ${nf.format(+el.min)} до ${nf.format(+el.max)}`;
  return "";
}
function validateAll() {
  let first = null;
  NUM_FIELDS.forEach((s) => {
    const el = $(s), msg = fieldError(el), err = $(`${s}-error`);
    el.classList.toggle("is-invalid", !!msg);
    el.setAttribute("aria-invalid", msg ? "true" : "false");
    if (err) { err.hidden = !msg; err.textContent = msg; }
    if (msg && !first) first = el;
  });
  return first;
}

/* ---------------- аккаунты для сбора ---------------- */
let ACCOUNTS = [], accFilter = "all", SPHERE_COLOR = {};
const STALE_DAYS = 7;
const selected = new Set(JSON.parse(localStorage.getItem("sel-accounts") || "[]"));
const saveSel = () => localStorage.setItem("sel-accounts", JSON.stringify([...selected]));
const accState = (a) => (!a.last_scraped ? "never" : daysSince(a.last_scraped) > STALE_DAYS ? "stale" : "fresh");
const NO_SPHERE = "Без сферы";

async function loadAccounts() {
  ACCOUNTS = await api("/api/accounts");
  const names = new Set(ACCOUNTS.map((a) => a.username));
  [...selected].forEach((u) => names.has(u) || selected.delete(u));
  saveSel();
  const spheres = [...new Set(ACCOUNTS.map((a) => a.sphere).filter(Boolean))].sort((a, b) => a.localeCompare(b, "ru"));
  SPHERE_COLOR = Object.fromEntries(spheres.map((s, i) => [s, `var(--cat-${(i % 10) + 1})`]));
  $("#spheres").innerHTML = spheres.map((s) => `<option value="${esc(s)}">`).join("");
  renderAccounts();
  const sel = $("#c-account"), keep = sel.value;
  sel.innerHTML = `<option value="">Все аккаунты</option>` + ACCOUNTS.map((a) => `<option value="${esc(a.username)}">${esc(a.title || a.username)} (@${esc(a.username)})</option>`).join("");
  sel.value = keep;
  const dsel = $("#d-account"), dkeep = dsel.value;
  dsel.innerHTML = sel.innerHTML; dsel.value = dkeep;
}
const accQuery = () => $("#acc-filter").value.trim().toLowerCase();
const matchQuery = (a, q) => !q || `${a.username} ${a.title || ""} ${a.sphere || ""}`.toLowerCase().includes(q);
const visibleAccounts = () => { const q = accQuery(); return ACCOUNTS.filter((a) => matchQuery(a, q) && (accFilter === "all" || accState(a) === accFilter)); };

function renderAccounts() {
  const q = accQuery(), byQ = ACCOUNTS.filter((a) => matchQuery(a, q));
  const cnt = { all: byQ.length, never: byQ.filter((a) => accState(a) === "never").length, stale: byQ.filter((a) => accState(a) === "stale").length };
  const NAMES = { all: "Все", never: "Не собирались", stale: "Давно не обновлялись" };
  [...$("#acc-state").options].forEach((o) => { o.textContent = `${NAMES[o.value]} (${cnt[o.value]})`; });
  const groups = new Map();
  visibleAccounts().forEach((a) => { const k = a.sphere || NO_SPHERE; groups.set(k, [...(groups.get(k) || []), a]); });
  const keys = [...groups.keys()].sort((a, b) => (a === NO_SPHERE) - (b === NO_SPHERE) || a.localeCompare(b, "ru"));
  $("#acc-list").innerHTML = keys.map((k) => {
    const items = groups.get(k).sort((a, b) => (a.title || a.username).localeCompare(b.title || b.username, "ru"));
    const n = items.filter((a) => selected.has(a.username)).length;
    const state = n === 0 ? "none" : n === items.length ? "all" : "some";
    return `<div class="acc-group" role="group" aria-label="${esc(k)}">
      <label class="acc-group-head"><input type="checkbox" class="acc-grp" data-sphere="${esc(k)}" data-state="${state}" ${state === "all" ? "checked" : ""}
        aria-label="Выбрать все аккаунты группы «${esc(k)}»"><span class="grow">${esc(k)}</span></label>
      ${items.map((a) => {
        const st = accState(a);
        const meta = [a.n_comments ? `${nf.format(a.n_comments)} комм.` : "", a.last_scraped ? ago(a.last_scraped) : "не собирался"].filter(Boolean).join(" · ");
        return `<label class="acc-row"><input type="checkbox" value="${esc(a.username)}" ${selected.has(a.username) ? "checked" : ""}>
          <span class="acc-main"><span class="acc-title">${esc(a.title || "@" + a.username)}</span>
            <span class="acc-sub">${a.title ? `<span class="acc-nick">@${esc(a.username)}</span>` : ""}<span class="acc-meta acc-meta--${st}"
              ${a.last_scraped ? `title="Последний сбор: ${esc(fmtDate(a.last_scraped))} (UTC+5)"` : ""}>${esc(meta)}</span></span></span></label>`;
      }).join("")}</div>`;
  }).join("") || `<div class="muted acc-empty">${q || accFilter !== "all" ? "Ничего не найдено" : "Список пуст. Добавьте аккаунт ниже или загрузите список из Excel."}</div>`;
  $$(".acc-grp").forEach((cb) => { cb.indeterminate = cb.dataset.state === "some"; });
  $("#acc-selected").textContent = `Выбрано ${selected.size} из ${ACCOUNTS.length}`;
  updateEstimate();
}
$("#acc-list").addEventListener("change", (e) => {
  const t = e.target;
  if (t.type !== "checkbox") return;
  if (t.classList.contains("acc-grp")) {
    const k = t.dataset.sphere;
    visibleAccounts().filter((a) => (a.sphere || NO_SPHERE) === k).forEach((a) => (t.checked ? selected.add(a.username) : selected.delete(a.username)));
  } else {
    t.checked ? selected.add(t.value) : selected.delete(t.value);
  }
  saveSel(); renderAccounts();
});
$("#acc-filter").addEventListener("input", renderAccounts);
$("#acc-state").addEventListener("change", (e) => { accFilter = e.target.value; renderAccounts(); });
$("#acc-all").onclick = () => { visibleAccounts().forEach((a) => selected.add(a.username)); saveSel(); renderAccounts(); };
$("#acc-none").onclick = () => { selected.clear(); saveSel(); renderAccounts(); };

/* Добавление аккаунта вручную — сразу сохраняется в базу */
const USER_RE = /^[a-z0-9._]{1,30}$/;
const cleanUser = (s) => s.trim().replace(/.*instagram\.com\//i, "").replace(/[/?#].*$/, "").replace(/^@/, "").toLowerCase();
function addError(msg) { const el = $("#acc-add-error"); el.hidden = !msg; el.textContent = msg; $("#acc-add").classList.toggle("is-invalid", !!msg); }
async function addAccount() {
  const user = cleanUser($("#acc-add").value);
  if (!user) return addError("Введите ник или ссылку на профиль");
  if (!USER_RE.test(user)) return addError("Ник Instagram: до 30 символов, латиница, цифры, точка и подчёркивание");
  addError("");
  const b = $("#acc-add-btn"); b.setAttribute("aria-busy", "true");
  try {
    const existed = ACCOUNTS.some((a) => a.username === user);
    const a = await api("/api/accounts", { method: "POST", body: { username: user, title: $("#acc-add-title").value, sphere: $("#acc-add-sphere").value } });
    selected.add(a.username); saveSel();
    ["#acc-add", "#acc-add-title", "#acc-add-sphere"].forEach((s) => { $(s).value = ""; });
    toast(existed ? `@${a.username} уже был в списке — отмечен` : `Аккаунт @${a.username} добавлен и отмечен`);
    await loadAccounts(); refreshStatus();
  } catch (e) { addError(e.message); } finally { b.removeAttribute("aria-busy"); }
}
$("#acc-add-btn").onclick = addAccount;
$("#acc-add").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addAccount(); } });
$("#acc-add").addEventListener("input", () => addError(""));

/* ---------------- источник ---------------- */
let source = "accounts";
function setSource(src) {
  source = src;
  $$("#source-tabs button").forEach((x) => x.setAttribute("aria-selected", x.dataset.src === src));
  $("#src-accounts").hidden = src !== "accounts";
  $("#src-links").hidden = src !== "links";
  $("#posts-group").hidden = src !== "accounts";
  $("#pinned-field").hidden = src !== "accounts";
  updateEstimate();
}
$$("#source-tabs button").forEach((b) => b.addEventListener("click", () => setSource(b.dataset.src)));

/* Ссылки: распознаём, убираем дубли и показываем, какие строки не подошли */
const POST_RE = /instagram\.com\/(?:[A-Za-z0-9_.]+\/)?(?:p|reel|reels|tv)\/([A-Za-z0-9_-]+)/i;
function parseLinks() {
  const seen = new Set(), links = [], bad = [];
  let dups = 0;
  $("#links").value.split("\n").forEach((line, i) => line.split(/\s+/).filter(Boolean).forEach((tok) => {
    const m = POST_RE.exec(tok);
    if (!m) { bad.push({ line: i + 1, text: tok }); return; }
    if (seen.has(m[1])) { dups++; return; }
    seen.add(m[1]); links.push(`https://www.instagram.com/p/${m[1]}/`);
  }));
  return { links, bad, dups };
}
const getLinks = () => parseLinks().links;
function renderLinkCheck() {
  const el = $("#links-check");
  if (!$("#links").value.trim()) { el.innerHTML = `<span class="muted">Подходят ссылки на посты, reels и IGTV.</span>`; return; }
  const { links, bad, dups } = parseLinks();
  const cut = (s) => (s.length > 60 ? s.slice(0, 57) + "…" : s);
  el.innerHTML = `<div class="row">
      <span class="${links.length ? "ok" : "muted"}">${pl(links.length, W.link)} к сбору</span>
      ${dups ? `<span class="muted">· повторов убрано: ${dups}</span>` : ""}
      ${bad.length ? `<span class="warn">· не распознано: ${bad.length}</span>` : ""}
      ${bad.length || dups ? `<button class="link-btn" id="links-clean">Оставить только нужные</button>` : ""}</div>
    ${bad.length ? `<ul class="link-bad">${bad.slice(0, 5).map((b) => `<li>строка ${b.line}: <span class="mono">${esc(cut(b.text))}</span></li>`).join("")}
      ${bad.length > 5 ? `<li>и ещё ${bad.length - 5}</li>` : ""}</ul>` : ""}`;
}
$("#links-check").addEventListener("click", (e) => {
  if (e.target.id !== "links-clean") return;
  $("#links").value = getLinks().join("\n");
  $("#links").dispatchEvent(new Event("input"));
});
$("#links").addEventListener("input", () => { renderLinkCheck(); updateEstimate(); });
$("#links-file").addEventListener("change", async (e) => {
  const fd = new FormData(); fd.append("file", e.target.files[0]);
  try {
    const { links } = await api("/api/links/from-xlsx", { method: "POST", body: fd });
    $("#links").value = links.join("\n"); $("#links").dispatchEvent(new Event("input"));
    toast(`Найдено ссылок: ${links.length}`);
  } catch (err) { toast(err.message, "danger"); }
  e.target.value = "";
});

/* ---------------- период «не старше» ---------------- */
function markNewer() {
  const v = $("#newer").value;
  $$("#newer-pills button").forEach((b) => b.setAttribute("aria-pressed", (+b.dataset.days ? isoDay(+b.dataset.days) : "") === v));
}
function setNewerDays(days) { $("#newer").value = days ? isoDay(days) : ""; markNewer(); }
$("#newer-pills").addEventListener("click", (e) => { const b = e.target.closest("button[aria-pressed]"); if (b) { setNewerDays(+b.dataset.days); updateEstimate(); } });
$("#newer").addEventListener("input", () => { markNewer(); updateEstimate(); });

const wantReplies = () => { const r = $("#replies"); return r.disabled ? r.dataset.was !== "0" : r.checked; };
const wantMaxC = () => +($("#max-c").dataset.want || $("#max-c").value);

/* ---------------- запоминание параметров ---------------- */
const PARAMS_KEY = "collect-params";
let paramsReady = false;
function saveParams() {
  if (!paramsReady) return;
  const days = $$("#newer-pills button").find((b) => b.getAttribute("aria-pressed") === "true")?.dataset.days;
  localStorage.setItem(PARAMS_KEY, JSON.stringify({
    posts: $("#posts-per").value, maxc: wantMaxC(), maxr: $("#max-r").value, replies: wantReplies(),
    engine: $("#engine").value, days: days ?? null, newer: $("#newer").value, skipPinned: $("#skip-pinned").checked,
    budget: $("#budget").value,
  }));   // «собрать заново» не запоминаем, чтобы случайно не заплатить дважды в следующий раз
}
function restoreParams() {
  let p = null;
  try { p = JSON.parse(localStorage.getItem(PARAMS_KEY) || "null"); } catch { /* испорченная запись */ }
  if (p) {
    if (p.engine && ENGINE_INFO[p.engine]) $("#engine").value = p.engine;
    if (p.posts) $("#posts-per").value = p.posts;
    if (p.maxc) { $("#max-c").max = 5000; $("#max-c").value = p.maxc; }
    if (p.maxr !== undefined) $("#max-r").value = p.maxr;
    const r = $("#replies"); if (r.disabled) r.dataset.was = p.replies ? "1" : "0"; else r.checked = !!p.replies;
    if (p.days != null) setNewerDays(+p.days); else { $("#newer").value = p.newer || ""; markNewer(); }
    $("#skip-pinned").checked = p.skipPinned !== false;
    if (p.budget !== undefined) $("#budget").value = p.budget;
  }
  paramsReady = true;
  applyEngine();
}

/* ---------------- план сбора и оценка расхода ---------------- */
let EST = { cost: 0, overBudget: false, overBalance: false };
function updateEstimate() {
  const byAcc = source === "accounts", c = caps(), info = c.info;
  const nAcc = selected.size, per = +$("#posts-per").value || 0, links = getLinks().length;
  const nPosts = byAcc ? nAcc * per : links;
  const want = +$("#max-c").value || 0, cm = Math.min(want, c.max);
  const repliesOn = $("#replies").checked && c.replies, r = repliesOn ? (+$("#max-r").value || 0) : 0;
  const newer = $("#newer").value, force = $("#force").checked, skipPinned = $("#skip-pinned").checked;
  const budget = +$("#budget").value || 0;
  // Грубая оценка: ответы есть примерно у 10% комментариев.
  const comments = nPosts * cm, replies = repliesOn ? Math.round(comments * 0.1 * Math.min(r, 5)) : 0;
  const perC = { apidojo: (n) => nPosts * 0.0075 + Math.max(0, n - nPosts * 15) * 0.0005, official: (n) => n * 0.0026, supreme: (n) => n * 0.001 };
  const cost = (byAcc ? nPosts * 0.0027 : 0) + (perC[c.eng] || perC.official)(comments + replies);

  const steps = [];
  if (byAcc) steps.push(nAcc
    ? `Для ${pl(nAcc, ["аккаунта", "аккаунтов", "аккаунтов"])} берём по ${per} ${plural(per, "последнему посту", "последних поста", "последних постов")}${newer ? `, опубликованных не раньше ${newer.split("-").reverse().join(".")}` : ""}${skipPinned ? ", закреплённые пропускаем" : ""}. Всего до ${pl(nPosts, W.post)}.`
    : "Отметьте хотя бы один аккаунт в списке.");
  else steps.push(links ? `Берём ${pl(links, W.post)} по вставленным ссылкам.` : "Вставьте ссылки на посты.");
  steps.push(force ? "Уже собранные посты собираем заново, чтобы подтянуть новые комментарии." : "Посты, которые уже есть в базе, пропускаем.");
  steps.push(`С каждого поста забираем до ${cm} ${plural(cm, ...W.commentGen)} через сборщик «${info.name || c.eng}», по 5 постов за запрос.`);
  steps.push(!c.replies ? "Ответы не собираем: этот сборщик на бесплатном плане их не отдаёт."
    : !repliesOn ? "Ответы на комментарии не собираем."
    : `К каждому комментарию добавляем до ${r} ${plural(r, ...W.replyGen)}.`);
  if (budget) steps.push(`Если расход дойдёт до $${budget.toFixed(2)}, сбор остановится, собранное сохранится.`);
  steps.push("Всё сохраняется в базу, после этого обновятся таблица комментариев и граф.");
  $("#plan").innerHTML = steps.map((t) => `<li>${esc(t)}</li>`).join("");

  const overBudget = !!(nPosts && budget && cost > budget);
  const overBalance = !!(nPosts && USAGE?.ok && USAGE.left != null && cost > USAGE.left);
  EST = { cost, overBudget, overBalance, budget };
  $("#estimate").innerHTML = nPosts
    ? `<div class="estimate-head"><span class="estimate-title">Примерная стоимость</span><b class="estimate-total">$${cost.toFixed(2)}</b><span class="estimate-caption">по текущим настройкам</span></div>
       <div class="estimate-lines" role="list" aria-label="Объём сбора">
         <div class="estimate-line" role="listitem"><span class="estimate-name">Посты</span><span class="estimate-detail">${pl(nPosts, W.post)}${byAcc ? ` · ${pl(nAcc, W.account)}` : " · по ссылкам"}</span></div>
         <div class="estimate-line" role="listitem"><span class="estimate-name">Комментарии</span><span class="estimate-detail">до ${pl(comments, W.commentGen)}</span></div>
         <div class="estimate-line" role="listitem"><span class="estimate-name">Ответы</span><span class="estimate-detail">${repliesOn ? `ориентировочно до ${pl(replies, W.replyGen)}` : "не собираются"}</span></div>
       </div>
       <p class="estimate-note${overBudget || overBalance ? " estimate-note--warning" : ""}">${overBudget ? `Выше лимита: сбор остановится примерно на $${budget.toFixed(2)}.` : overBalance ? `На счёте Apify осталось $${USAGE.left.toFixed(2)}, может не хватить.` : "Оценка приблизительная: фактический объём зависит от данных в Instagram."}</p>`
    : `<div class="estimate-head"><span class="estimate-title">Примерная стоимость</span><b class="estimate-total">—</b></div>
       <div class="estimate-empty">${byAcc ? "Отметьте аккаунты в списке" : "Вставьте ссылки на посты"}</div>`;
  saveParams();
  setStartState();
}
["#posts-per", "#max-c", "#max-r", "#budget"].forEach((s) => $(s).addEventListener("input", updateEstimate));
["#force", "#skip-pinned"].forEach((s) => $(s).addEventListener("change", updateEstimate));

let jobRunning = false;
function startBlocker() {
  if (jobRunning) return "Сбор уже идёт";
  if (!STATUS?.token) return "Сначала добавьте токен Apify в настройках внизу страницы";
  if (source === "accounts" && !selected.size) return "Отметьте хотя бы один аккаунт";
  if (source === "links" && !getLinks().length) return "Вставьте хотя бы одну ссылку на пост";
  const bad = validateAll();
  if (bad) return `Проверьте поле «${bad.dataset.name}»`;
  return "";
}
function setStartState() {
  const why = startBlocker();
  $("#start").disabled = !!why;
  $("#start-reason").textContent = why;
  $("#start-reason").hidden = !why;
}

/* ---------------- запуск / прогресс ---------------- */
$("#start").onclick = async () => {
  if (startBlocker()) return;
  if (EST.overBudget || EST.overBalance) {
    const ok = await askConfirm({
      title: "Оценка выше лимита",
      html: `<p>Сбор может стоить до <b>$${EST.cost.toFixed(2)}</b>.</p>`
        + (EST.overBudget ? `<p>Он остановится, когда расход дойдёт до $${EST.budget.toFixed(2)}. Лимит проверяется между запросами в Apify, поэтому возможен небольшой перерасход. Собранное сохранится.</p>` : "")
        + (EST.overBalance ? `<p>На счёте Apify в этом месяце осталось $${USAGE.left.toFixed(2)}: когда деньги закончатся, Apify остановит сбор.</p>` : ""),
      ok: "Всё равно запустить",
    });
    if (!ok) return;
  }
  const c = caps();
  const body = {
    accounts: source === "accounts" ? [...selected] : [],
    links: source === "links" ? getLinks() : [],
    link_account: "",
    posts_per_account: +$("#posts-per").value, newer_than: $("#newer").value, skip_pinned: $("#skip-pinned").checked,
    engine: c.eng, max_comments: Math.min(+$("#max-c").value, c.max), max_replies: +$("#max-r").value || 0,
    replies: $("#replies").checked && c.replies, force: $("#force").checked, budget_usd: +$("#budget").value || 0,
  };
  $("#start").setAttribute("aria-busy", "true");
  try { await api("/api/job", { method: "POST", body }); pollJob(); }
  catch (e) { toast(e.message, "danger"); $("#start").removeAttribute("aria-busy"); }
};
$("#stop").onclick = () => api("/api/job/stop", { method: "POST" });

function jobFinished(j) {
  const added = `+${pl(j.added, W.comment)}, ≈ $${(j.cost || 0).toFixed(2)}`;
  const msg = j.state === "done" ? `Сбор завершён: ${added}`
    : j.state === "stopped" ? `Сбор остановлен${j.budget_hit ? " по лимиту расхода" : ""}: ${added}`
    : "Сбор завершился с ошибкой, подробности в журнале";
  const showLog = () => { go("home"); $("#job-card details").open = true; $("#job-card").scrollIntoView({ behavior: "smooth", block: "center" }); };
  toast(msg, j.state === "error" ? "danger" : "", j.state === "error" ? [{ label: "Открыть журнал", run: showLog }]
    : [{ label: "Комментарии", run: () => go("comments") }, { label: "Граф", run: () => go("graph") }]);
}

let pollTimer = null, lastJobState = null;
function renderJob(j) {
  const running = j.state === "running";
  $("#job-card").hidden = false;
  $("#job-stage").textContent = j.stage;
  const badge = { running: ["Идёт", "badge--accent"], done: ["Готово", "badge--success"], error: ["Ошибка", "badge--danger"], stopped: ["Остановлено", "badge--warning"] }[j.state];
  $("#job-badge").className = "badge " + badge[1]; $("#job-badge").textContent = badge[0];
  const pct = j.total ? Math.round((j.done / j.total) * 100) : 0;
  $("#job-bar").style.width = (running && !j.total ? 30 : pct) + "%";
  $("#job-progress").classList.toggle("progress--indeterminate", running && !j.total);
  const money = `$${(j.cost || 0).toFixed(3)}${j.budget ? ` из $${j.budget.toFixed(2)}` : ""}`;
  $("#job-count").textContent = j.total ? `${j.done} из ${j.total} · +${pl(j.added, W.comment)} · ${money} · ${j.elapsed} с` : "";
  $("#job-live").textContent = j.live || "";
  const log = $("#job-log"), atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 8;
  log.textContent = j.log.join("\n"); if (atBottom) log.scrollTop = log.scrollHeight;
  $("#job-done").hidden = j.state !== "done" && j.state !== "stopped";
  // компактный статус в меню — виден на всех страницах
  $("#side-job").hidden = !running;
  if (running) {
    $("#side-job-title").textContent = j.stage;
    $("#side-job-bar").style.width = (j.total ? pct : 30) + "%";
    $("#side-job-meta").textContent = `${j.total ? `${j.done}/${j.total} · ` : ""}${money}`;
  }
}
async function pollJob() {
  clearTimeout(pollTimer);
  const j = await api("/api/job").catch(() => null);
  const running = j?.state === "running";
  if (j && j.state !== "idle") renderJob(j);
  if (lastJobState === "running" && j && !running) {
    jobFinished(j);
    refreshStatus(); loadAccounts(); loadUsage(); window.Graph?.invalidate();
  }
  if (j) lastJobState = j.state;
  jobRunning = running;
  $("#start").toggleAttribute("aria-busy", running);
  $("#start").textContent = running ? "Идёт сбор…" : "Запустить сбор";
  $("#stop").hidden = !running;
  setStartState();
  pollTimer = setTimeout(pollJob, running ? 2000 : 6000);   // в простое тоже проверяем: сбор мог начаться в другой вкладке
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && currentPage === "home" && STATUS) refreshStatus(); });

/* ---------------- таблица комментариев ---------------- */
let cOffset = 0; const C_LIMIT = 100; let cTimer;
async function loadComments() {
  const p = new URLSearchParams({ q: $("#c-q").value, account: $("#c-account").value, author: $("#c-author").value.trim(), offset: cOffset, limit: C_LIMIT });
  const { total, items } = await api("/api/comments?" + p);
  $("#c-body").innerHTML = items.map((c) => `<tr>
    <td class="mono">${esc(fmtDate(c.ts))}</td>
    <td>${c.account ? "@" + esc(c.account) : ""}</td>
    <td><a href="${esc(c.post_url)}" target="_blank" rel="noopener" class="mono">${esc(shortcode(c.post_url))}</a></td>
    <td><a href="https://www.instagram.com/${esc(c.username)}/" target="_blank" rel="noopener">${esc(c.username)}</a></td>
    <td class="text">${c.parent_id ? `<span class="reply-mark" title="ответ">↳ ${c.reply_to ? "@" + esc(c.reply_to) : ""}</span>` : ""}${esc(c.text)}</td>
    <td class="mono">${c.likes || ""}</td></tr>`).join("") || `<tr><td colspan="6"><div class="empty"><div class="empty-title">Комментариев нет</div>Запустите сбор или измените фильтр</div></td></tr>`;
  $("#c-total").textContent = total ? `${cOffset + 1}–${Math.min(cOffset + C_LIMIT, total)} из ${nf.format(total)}` : "";
  $("#c-prev").disabled = cOffset === 0; $("#c-next").disabled = cOffset + C_LIMIT >= total;
}
["#c-q", "#c-author"].forEach((s) => $(s).addEventListener("input", () => { clearTimeout(cTimer); cTimer = setTimeout(() => { cOffset = 0; loadComments(); }, 250); }));
$("#c-account").addEventListener("change", () => { cOffset = 0; loadComments(); });
$("#c-prev").onclick = () => { cOffset = Math.max(0, cOffset - C_LIMIT); loadComments(); };
$("#c-next").onclick = () => { cOffset += C_LIMIT; loadComments(); };

/* ---------------- деструктив (этап 3) ---------------- */
let dOffset = 0, dCat = "", dTimer; const D_LIMIT = 100;
async function loadDestructive() {
  const wide = $("#d-wide").checked;
  const p = new URLSearchParams({ q: $("#d-q").value.trim(), account: $("#d-account").value, category: dCat, wide, offset: dOffset, limit: D_LIMIT });
  $("#d-xlsx").href = "/api/export/xlsx" + (wide ? "?wide=true" : "");
  let r;
  try { r = await api("/api/destructive?" + p); } catch (e) { toast(e.message, "danger"); return; }
  const info = r.dict, s = r.summary;
  $("#d-nodict").hidden = info.ok;
  $("#d-nodict-text").textContent = info.ok ? "" : `${info.error}. Загрузите Excel со словарём кнопкой «Заменить словарь».`;
  $("#d-dict").textContent = info.ok
    ? `Словарь: ${nf.format(info.phrases)} фраз. Найдено ${nf.format(s.comments)} ${plural(s.comments, "комментарий", "комментария", "комментариев")} от ${nf.format(s.authors)} ${plural(s.authors, "автора", "авторов", "авторов")}`
    : "Словарь не загружен";
  const cats = [{ name: "", n: s.rows }].concat(s.categories);
  $("#d-cats").innerHTML = info.ok ? cats.map((c) => `<button class="badge ${c.name === dCat ? "badge--accent" : ""}" data-cat="${esc(c.name)}" aria-pressed="${c.name === dCat}">${esc(c.name || "все")} · ${nf.format(c.n)}</button>`).join("") : "";
  $("#d-body").innerHTML = r.items.map((c) => `<tr>
    <td class="mono">${esc(fmtDate(c.ts))}</td>
    <td>${c.account ? "@" + esc(c.account) : ""}</td>
    <td><a href="${esc(c.post_url)}" target="_blank" rel="noopener" class="mono">${esc(shortcode(c.post_url))}</a></td>
    <td><a href="${esc(c.profile)}" target="_blank" rel="noopener">${esc(c.username)}</a></td>
    <td class="text">${c.parent_id ? `<span class="reply-mark" title="ответ">↳ ${c.reply_to ? "@" + esc(c.reply_to) : ""}</span>` : ""}${esc(c.text)}</td>
    <td>${esc(c.keywords)}</td>
    <td><span class="badge badge--danger">${esc(c.category)}</span></td>
    <td>${c.confirm === "нет (проверить)" ? `<span class="badge badge--warning">${esc(c.confirm)}</span>` : esc(c.confirm)}</td></tr>`).join("")
    || `<tr><td colspan="8"><div class="empty"><div class="empty-title">Ничего не найдено</div>${info.ok ? "В собранных комментариях нет слов из словаря. Попробуйте «Без подтверждения тоже» или соберите больше комментариев" : "Сначала загрузите словарь"}</div></td></tr>`;
  $("#d-total").textContent = r.total ? `${dOffset + 1}–${Math.min(dOffset + D_LIMIT, r.total)} из ${nf.format(r.total)}` : "";
  $("#d-prev").disabled = dOffset === 0; $("#d-next").disabled = dOffset + D_LIMIT >= r.total;
}
$("#d-cats").addEventListener("click", (e) => { const b = e.target.closest("[data-cat]"); if (!b) return; dCat = b.dataset.cat; dOffset = 0; loadDestructive(); });
$("#d-q").addEventListener("input", () => { clearTimeout(dTimer); dTimer = setTimeout(() => { dOffset = 0; loadDestructive(); }, 250); });
["#d-account", "#d-wide"].forEach((s) => $(s).addEventListener("change", () => { dOffset = 0; dCat = ""; loadDestructive(); }));
$("#d-prev").onclick = () => { dOffset = Math.max(0, dOffset - D_LIMIT); loadDestructive(); };
$("#d-next").onclick = () => { dOffset += D_LIMIT; loadDestructive(); };
$("#d-dict-file").addEventListener("change", async (e) => {
  const fd = new FormData(); fd.append("file", e.target.files[0]);
  try { const r = await api("/api/destructive/dict", { method: "POST", body: fd }); toast(`Словарь заменён: ${nf.format(r.phrases)} фраз. Прежний сохранён как data/Словарь_деструктива_прежний.xlsx`); dOffset = 0; dCat = ""; loadDestructive(); }
  catch (err) { toast(err.message, "danger"); }
  e.target.value = "";
});

/* ---------------- настройки ---------------- */
function openSettings() {
  $("#settings").open = true;
  setTimeout(() => { $("#settings").scrollIntoView({ behavior: "smooth", block: "start" }); }, 50);
  setTimeout(() => $("#tok").focus({ preventScroll: true }), 450);
}
$("#goto-token").onclick = openSettings;
$("#tok-show").onclick = (e) => {
  const on = $("#tok").type === "password";
  $("#tok").type = on ? "text" : "password";
  e.currentTarget.textContent = on ? "Скрыть" : "Показать";
  e.currentTarget.setAttribute("aria-pressed", on);
};
$("#tok").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#tok-save").click(); });
$("#tok-save").onclick = async () => {
  const b = $("#tok-save");
  if (!$("#tok").value.trim()) { toast("Вставьте токен в поле выше", "danger"); $("#tok").focus(); return; }
  b.setAttribute("aria-busy", "true");
  try {
    const r = await api("/api/settings/token", { method: "POST", body: { token: $("#tok").value } });
    toast(`Токен сохранён. Аккаунт Apify: ${r.user}, план: ${r.plan || "—"}`);
    $("#tok").value = "";
    await refreshStatus(); loadUsage();
  } catch (e) { toast(e.message, "danger"); } finally { b.removeAttribute("aria-busy"); }
};
$("#tok-check").onclick = async () => {
  const b = $("#tok-check"); b.setAttribute("aria-busy", "true");
  try {
    const r = await api("/api/settings/check");
    r.ok ? toast(`Токен работает. Аккаунт: ${r.user}, план: ${r.plan || "—"}`) : toast(r.error, "danger");
    if (r.ok) loadUsage();
  } catch (e) { toast(e.message, "danger"); } finally { b.removeAttribute("aria-busy"); }
};
$("#acc-file").addEventListener("change", async (e) => {
  const fd = new FormData(); fd.append("file", e.target.files[0]);
  try { const r = await api("/api/accounts/import", { method: "POST", body: fd }); toast(`Загружено аккаунтов: ${r.imported}`); loadAccounts(); refreshStatus(); }
  catch (err) { toast(err.message, "danger"); }
  e.target.value = "";
});
$("#clear").onclick = async () => {
  await refreshStatus();
  const s = STATUS.stats;
  const ok = await askConfirm({
    title: "Удалить собранные данные?", ok: "Удалить", danger: true, typeWord: "удалить",
    html: `<p>Из базы будут удалены ${esc(pl(s.comments, W.comment))}, ${esc(pl(s.replies, W.reply))} и ${esc(pl(s.posts, W.post))}. Отменить это нельзя.</p>
      <p class="muted">Список аккаунтов и история запусков останутся. Сырые ответы Apify в папке data/raw/ не удаляются.</p>
      <p><a class="btn btn--sm" href="/api/export/xlsx">Сначала скачать Excel</a></p>`,
  });
  if (!ok) return;
  try { await api("/api/data/clear", { method: "POST" }); toast("Данные удалены"); refreshStatus(); loadAccounts(); window.Graph?.invalidate(); }
  catch (e) { toast(e.message, "danger"); }
};

/* ---------------- старт ---------------- */
pages.home = () => { if (STATUS) refreshStatus(); };
pages.comments = () => loadComments();
pages.destructive = () => loadDestructive();
pages.graph = () => window.Graph?.show();

(async () => {
  renderLinkCheck();
  await refreshStatus();
  restoreParams();
  await loadAccounts();
  if (!STATUS.token) $("#settings").open = true;
  show(location.hash.slice(1) || "home");
  pollJob();
  loadUsage();
})();
