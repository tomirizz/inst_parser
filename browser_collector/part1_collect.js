// Часть 1: qriim_mvdrk — 20 постов, 2123 комментариев по файлу
window.AFM_TAG='part1';
window.AFM_POSTS=[{"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/DhAIptrNceO/", "shortcode": "DhAIptrNceO", "expected": 21}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/DhACHcANyuJ/", "shortcode": "DhACHcANyuJ", "expected": 73}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg_zOnat7k_/", "shortcode": "Dg_zOnat7k_", "expected": 3}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg_nfB5Nj3L/", "shortcode": "Dg_nfB5Nj3L", "expected": 34}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg_evzag9bd/", "shortcode": "Dg_evzag9bd", "expected": 41}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg-uCY_tRUz/", "shortcode": "Dg-uCY_tRUz", "expected": 28}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg-Z4E0NtRQ/", "shortcode": "Dg-Z4E0NtRQ", "expected": 63}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg-PvuANm6u/", "shortcode": "Dg-PvuANm6u", "expected": 87}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg99TbfI7mm/", "shortcode": "Dg99TbfI7mm", "expected": 3}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg9oPnigxtC/", "shortcode": "Dg9oPnigxtC", "expected": 30}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg9ETf9gwoo/", "shortcode": "Dg9ETf9gwoo", "expected": 1656}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg7hNV7gPs3/", "shortcode": "Dg7hNV7gPs3", "expected": 2}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg7gS5TAeoy/", "shortcode": "Dg7gS5TAeoy", "expected": 10}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg65JFztT99/", "shortcode": "Dg65JFztT99", "expected": 2}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg63szwN-Y5/", "shortcode": "Dg63szwN-Y5", "expected": 0}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg60_xQNvf_/", "shortcode": "Dg60_xQNvf_", "expected": 7}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg6ixZ3tYVx/", "shortcode": "Dg6ixZ3tYVx", "expected": 9}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg425I_ge0N/", "shortcode": "Dg425I_ge0N", "expected": 17}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg4ltClA_ej/", "shortcode": "Dg4ltClA_ej", "expected": 21}, {"account": "qriim_mvdrk", "url": "https://www.instagram.com/p/Dg4K7puAufV/", "shortcode": "Dg4K7puAufV", "expected": 16}];
/* ===== АФМ: сбор комментариев и ответов из обычного браузера (Instagram открыт и вы вошли) =====
   Как запустить: откройте https://www.instagram.com/ в Chrome, войдите, нажмите Cmd+Option+J
   (Консоль), вставьте ВЕСЬ этот файл и нажмите Enter. Если Chrome не даёт вставить — напечатайте
   в консоли  allow pasting  , Enter, и вставьте ещё раз.
   Вкладку не закрывайте, не уходите с instagram.com и не сворачивайте окно до конца сбора.
   Остановить: afmStop()      Скачать то, что уже собрано: afmSave()
*/
(async () => {
  if (window.__afmRunning) { console.warn('Сбор уже идёт в этой вкладке.'); return; }
  if (!location.hostname.endsWith('instagram.com')) { alert('Откройте www.instagram.com и запустите здесь.'); return; }
  window.__afmRunning = true;
  window.__afmStopFlag = false;

  const CFG = {
    reqPause: [2500, 5000],      // пауза между запросами, мс
    postPause: [15000, 30000],   // пауза между постами
    longEvery: 15, longPause: [120000, 240000], // длинный перерыв каждые 15 постов
    saveEvery: 10,               // авто-скачивание файла каждые N постов
  };
  const POSTS = window.AFM_POSTS || [];
  const TAG = window.AFM_TAG || 'all';
  const STORE = 'afm_comments_' + TAG;

  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const rnd = ([a, b]) => a + Math.random() * (b - a);
  const log = (...a) => console.log('%c[АФМ]', 'color:#c13584;font-weight:bold', ...a);
  const ALPH = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
  const mediaId = code => { let id = 0n; for (const ch of code.slice(0, 11)) id = id * 64n + BigInt(ALPH.indexOf(ch)); return id.toString(); };
  const cookie = n => (document.cookie.match('(^|;)\\s*' + n + '=([^;]+)') || [])[2] || '';
  if (!cookie('ds_user_id')) { alert('Вы не вошли в Instagram в этой вкладке. Войдите и запустите снова.'); window.__afmRunning = false; return; }

  let results = {};
  try { results = JSON.parse(localStorage.getItem(STORE) || '{}'); } catch (e) {}
  const persist = () => { try { localStorage.setItem(STORE, JSON.stringify(results)); } catch (e) { /* мало места — не страшно, файлы всё равно скачиваются */ } };

  function download() {
    const posts = Object.values(results);
    const stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, '-');
    const blobJ = new Blob([JSON.stringify({ tag: TAG, saved_at: new Date().toISOString(), posts })], { type: 'application/json' });
    // CSV для Excel: те же колонки, что лист «Комментарии»
    const esc = v => '"' + String(v ?? '').replace(/"/g, '""') + '"';
    const fmt = ts => ts ? new Date((ts + 5 * 3600) * 1000).toISOString().slice(0, 16).replace('T', ' ') : '';
    const lines = [['аккаунт', 'ссылка на пост', 'тип', 'ответ кому', 'никнейм автора комментария', 'ссылка на профиль автора', 'текст комментария', 'дата комментария', 'лайки'].map(esc).join(';')];
    for (const p of posts) {
      const parents = p.rows.filter(r => r.type === 'комментарий').sort((a, b) => a.ts - b.ts);
      const kids = {}; p.rows.filter(r => r.type === 'ответ').forEach(r => (kids[r.parent_id] ||= []).push(r));
      const ordered = []; parents.forEach(c => { ordered.push(c); (kids[c.id] || []).sort((a, b) => a.ts - b.ts).forEach(k => ordered.push(k)); });
      for (const r of ordered) lines.push([p.account, p.url, r.type, r.parent_user, r.user, r.user ? `https://www.instagram.com/${r.user}/` : '', r.text, fmt(r.ts), r.likes].map(esc).join(';'));
    }
    const blobC = new Blob(['﻿' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
    for (const [b, ext] of [[blobJ, 'json'], [blobC, 'csv']]) {
      const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = `afm_comments_${TAG}_${stamp}.${ext}`;
      document.body.appendChild(a); a.click(); a.remove();
    }
    log(`Скачано: ${posts.length} постов, ${posts.reduce((s, p) => s + p.rows.length, 0)} строк (JSON + CSV).`);
  }
  window.afmSave = download;
  window.afmStop = () => { window.__afmStopFlag = true; log('Остановлюсь после текущего запроса…'); };
  window.afmReset = () => { localStorage.removeItem(STORE); results = {}; log('Прогресс очищен.'); };

  class Stop extends Error {}
  async function api(path) {
    for (let attempt = 0; attempt < 2; attempt++) {
      if (window.__afmStopFlag) throw new Stop('остановлено вами');
      await sleep(rnd(CFG.reqPause));
      const r = await fetch(path, { credentials: 'include', headers: {
        'X-IG-App-ID': '936619743392459', 'X-CSRFToken': cookie('csrftoken'), 'X-Requested-With': 'XMLHttpRequest', 'Accept': '*/*' } });
      const txt = await r.text();
      let j = null; try { j = JSON.parse(txt); } catch (e) {}
      if (r.status === 404) return { __notFound: true };
      if (!j && /<html/i.test(txt)) throw new Stop('Instagram просит войти (вместо данных пришла страница входа). Войдите в аккаунт и запустите снова.');
      if (r.status === 429 || (j && /feedback_required|checkpoint|challenge|login_required|spam/i.test((j.message || '') + (j.status || '')))) {
        throw new Stop(`Instagram притормозил (${r.status}: ${j ? j.message : txt.slice(0, 80)})`);
      }
      if (r.ok && j && j.status !== 'fail') return j;
      if (r.status === 401 || r.status === 403) throw new Stop(`доступ закрыт (${r.status}: ${j ? j.message : ''}). Проверьте, что вы вошли.`);
      log(`  ответ ${r.status}, повторю через минуту…`, j || txt.slice(0, 120));
      await sleep(60000);
    }
    throw new Stop('два сбоя подряд');
  }

  const toRow = (c, parent) => ({
    id: String(c.pk ?? c.id), type: parent ? 'ответ' : 'комментарий',
    parent_id: parent ? String(parent.pk ?? parent.id) : '', parent_user: parent ? (parent.user?.username || '').toLowerCase() : '',
    user: (c.user?.username || '').toLowerCase(), name: c.user?.full_name || '', text: c.text || '',
    ts: c.created_at || c.created_at_utc || null, likes: c.comment_like_count ?? 0,
  });

  async function collectPost(item, st) {
    const id = mediaId(item.shortcode);
    const seen = new Set(st.rows.map(r => r.id));
    const add = row => { if (!seen.has(row.id)) { seen.add(row.id); st.rows.push(row); } };
    const threads = [];
    let qs = '', pages = 0, lastCursor = null, missing = 0;
    while (true) {
      const j = await api(`/api/v1/media/${id}/comments/?can_support_threading=true&permalink_enabled=false${qs}`);
      if (j.__notFound) { st.status = 'not_found'; return; }
      pages++;
      if (pages === 1 && j.comment_count != null) st.expected = j.comment_count;
      for (const c of j.comments || []) {
        add(toRow(c));
        (c.preview_child_comments || []).forEach(k => add(toRow(k, c)));
        if ((c.child_comment_count || 0) > (c.preview_child_comments || []).length) threads.push(c);
      }
      let cursor = null;
      if (j.has_more_headload_comments && j.next_min_id) { cursor = j.next_min_id; qs = '&min_id=' + encodeURIComponent(cursor); }
      else if (j.has_more_comments && j.next_max_id) { cursor = j.next_max_id; qs = '&max_id=' + encodeURIComponent(cursor); }
      if (!cursor || cursor === lastCursor || !(j.comments || []).length) break;
      lastCursor = cursor;
      if (pages % 5 === 0) log(`  страниц ${pages}, строк ${st.rows.length}…`);
      persist();
    }
    for (const c of threads) {
      const cid = String(c.pk ?? c.id);
      let q = '', guard = 0, got = st.rows.filter(r => r.parent_id === cid).length;
      while (guard++ < 50) {
        const j = await api(`/api/v1/media/${id}/comments/${cid}/child_comments/${q}`);
        if (j.__notFound) break;
        (j.child_comments || []).forEach(k => add(toRow(k, c)));
        if (j.has_more_tail_child_comments && j.next_max_child_cursor) q = '?max_id=' + encodeURIComponent(j.next_max_child_cursor);
        else if (j.has_more_head_child_comments && j.next_min_child_cursor) q = '?min_id=' + encodeURIComponent(j.next_min_child_cursor);
        else break;
      }
      got = st.rows.filter(r => r.parent_id === cid).length;
      if (c.child_comment_count > got) missing += c.child_comment_count - got;
    }
    st.note = missing ? `не хватает примерно ${missing} ответов` : '';
    st.status = 'done';
  }

  const todo = POSTS.filter(p => (p.expected ?? 1) > 0 && !(results[p.shortcode] && results[p.shortcode].status !== 'partial'));
  log(`Постов в списке: ${POSTS.length}. Уже собрано: ${POSTS.length - todo.length - POSTS.filter(p => p.expected === 0).length}. Без комментариев: ${POSTS.filter(p => p.expected === 0).length}. Осталось: ${todo.length}.`);
  log('Не закрывайте вкладку и не сворачивайте окно. Остановить: afmStop()  Скачать собранное: afmSave()');
  let doneNow = 0, stopReason = '';
  for (let i = 0; i < todo.length; i++) {
    const item = todo[i];
    if (i > 0) {
      const long = doneNow % CFG.longEvery === 0;
      const ms = rnd(long ? CFG.longPause : CFG.postPause);
      log(long ? `Длинный перерыв ${Math.round(ms / 60000)} мин…` : `Пауза ${Math.round(ms / 1000)} с…`);
      const until = Date.now() + ms; while (Date.now() < until && !window.__afmStopFlag) await sleep(1000);
      if (window.__afmStopFlag) { stopReason = 'остановлено вами'; break; }
    }
    log(`[${i + 1}/${todo.length}] ${item.account} ${item.url} (в файле: ${item.expected ?? '?'} комм.)`);
    const st = results[item.shortcode] = { shortcode: item.shortcode, url: item.url, account: item.account, expected: item.expected, rows: [], status: 'partial', note: '' };
    try {
      await collectPost(item, st);
      log(`  готово: ${st.rows.length} строк (ответов ${st.rows.filter(r => r.type === 'ответ').length})${st.note ? ', ' + st.note : ''}`);
    } catch (e) {
      st.note = 'Сбор прерван на середине. ' + e.message;
      stopReason = e instanceof Stop ? e.message : 'ошибка: ' + e.message;
      if (!(e instanceof Stop)) console.error(e);
    }
    st.collected_at = new Date().toISOString();
    persist(); doneNow++;
    if (stopReason) break;
    if (doneNow % CFG.saveEvery === 0) download();
  }
  download();
  window.__afmRunning = false;
  if (stopReason) {
    console.warn(`[АФМ] ОСТАНОВКА: ${stopReason}\nСобранное скачано. Если Instagram ругается — не запускайте снова минимум час. ` +
      'Повторный запуск продолжит с места остановки (собранные посты не качаются заново).');
  } else log('ВСЁ ГОТОВО. Файлы .csv (открывается в Excel) и .json — в «Загрузках».');
})();
