/* Интерактивный граф: аккаунт → пост → автор комментария (+ ответы автор → автор).
   Граф спокойный: раскладка считается целиком, наложения узлов и подписей раздвигаются,
   и только при смене фильтров узлы один раз плавно переезжают на новые места. Дальше граф стоит на месте. */
(() => {
  if (window.cytoscapeFcose) cytoscape.use(window.cytoscapeFcose);
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  let DATA = null, cy = null, stale = true, view = "full", isolated = null, isoSaved = null, firstLayout = true;
  const st = { accounts: new Set(), minC: 1, minA: 1, top: 300, from: "", to: "", replyEdges: true, labels: true,
               animate: !reduceMotion, hidden: new Set() };
  const accColor = {};   // аккаунт -> цвет из категориальной палитры

  const anim = () => st.animate && !reduceMotion;
  const DUR = () => (anim() ? 480 : 0);

  /* ================= загрузка ================= */
  async function load() {
    DATA = await api("/api/graph");
    stale = false;
    DATA.accounts.forEach((a, i) => (accColor[a.id] = `--cat-${(i % 10) + 1}`));
    accColor["(неизвестно)"] = "--gray-500";
    const prev = JSON.parse(localStorage.getItem("g-accounts") || "null");
    st.accounts = new Set(prev ? prev.filter((a) => DATA.accounts.some((x) => x.id === a)) : DATA.accounts.map((a) => a.id));
    if (!st.accounts.size) DATA.accounts.forEach((a) => st.accounts.add(a.id));
    const maxN = Math.max(1, ...DATA.authors.map((a) => a.n));
    $("#g-min-c").max = Math.min(50, maxN);
    $("#g-min-a").max = Math.max(1, DATA.accounts.length);
    $("#g-top").max = Math.max(20, Math.ceil(DATA.authors.length / 20) * 20);
    if (+$("#g-top").value > +$("#g-top").max) $("#g-top").value = $("#g-top").max;
    st.top = +$("#g-top").value; $("#g-top-v").textContent = st.top;
    renderAccountFilter();
    searchIndex = [
      ...DATA.accounts.map((a) => ({ q: a.id.toLowerCase(), label: "@" + a.id, kind: "account", n: Infinity })),
      ...DATA.authors.map((a) => ({ q: a.id.toLowerCase(), label: a.id, kind: a.accounts.length > 1 ? "cross" : "author", n: a.n })),
      ...DATA.posts.map((p) => ({ q: p.shortcode.toLowerCase(), label: p.shortcode, kind: "post", n: p.n })),
    ];
  }
  let searchIndex = [];

  function renderAccountFilter() {
    const cnt = {};
    DATA.posts.forEach((p) => (cnt[p.account] = (cnt[p.account] || 0) + p.n));
    $("#g-accounts").innerHTML = DATA.accounts.map((a) => `
      <label class="check" title="${esc(a.title)}">
        <input type="checkbox" value="${esc(a.id)}" ${st.accounts.has(a.id) ? "checked" : ""}>
        <i class="dot dot--cat" style="background: var(${accColor[a.id]})"></i>
        <span class="grow">@${esc(a.id)}</span><span class="count">${nf.format(cnt[a.id] || 0)}</span>
      </label>`).join("") || `<div class="muted">Нет данных</div>`;
  }

  /* ================= фильтры → элементы ================= */
  function build() {
    const posts = new Map(DATA.posts.filter((p) => st.accounts.has(p.account)).map((p) => [p.id, p]));
    const from = st.from ? st.from + "T00:00:00Z" : "", to = st.to ? st.to + "T23:59:59Z" : "";
    const pa = DATA.post_author.filter((e) => posts.has(e.post) && (!from || (e.last || "") >= from) && (!to || !e.first || e.first <= to));

    const au = new Map();
    for (const e of pa) {
      const a = au.get(e.author) || { n: 0, accounts: new Set(), posts: new Set() };
      a.n += e.w; a.accounts.add(posts.get(e.post).account); a.posts.add(e.post);
      au.set(e.author, a);
    }
    let keep = [...au.entries()].filter(([, a]) => a.n >= st.minC && a.accounts.size >= st.minA)
      .sort((x, y) => y[1].accounts.size - x[1].accounts.size || y[1].n - x[1].n);
    const total = keep.length;
    keep = keep.slice(0, st.top);
    const kept = new Map(keep);

    const els = [];
    const colorOf = (acc) => css(accColor[acc] || "--gray-500");
    const accNode = (id) => ({ group: "nodes", data: { id: "acc:" + id, label: "@" + id, type: "account", size: 30, fs: 12, ref: id,
                                                       ring: colorOf(id), n: 0 } });
    const authorNode = (u, a) => ({ group: "nodes", data: { id: "user:" + u, label: u, type: a.accounts.size > 1 ? "cross" : "author",
      size: Math.min(30, 8 + Math.sqrt(a.n) * 4) + (a.accounts.size > 1 ? 4 : 0), ref: u, n: a.n, nacc: a.accounts.size } });
    const usedAcc = new Set();

    if (view === "full") {
      const usedPosts = new Set();
      for (const e of pa) if (kept.has(e.author)) usedPosts.add(e.post);
      for (const pid of usedPosts) {
        const p = posts.get(pid); usedAcc.add(p.account);
        els.push({ group: "nodes", data: { id: "post:" + pid, label: p.shortcode, type: "post", size: Math.min(18, 8 + Math.sqrt(p.n) * 1.5), ref: pid, n: p.n, acc: p.account, ts: p.ts || "" } });
        els.push({ group: "edges", data: { id: `e:a:${pid}`, source: "acc:" + p.account, target: "post:" + pid, kind: "published", w: 3, color: colorOf(p.account) } });
      }
      for (const [u, a] of kept) els.push(authorNode(u, a));
      for (const e of pa) if (kept.has(e.author) && usedPosts.has(e.post))
        els.push({ group: "edges", data: { id: `e:c:${e.post}:${e.author}`, source: "post:" + e.post, target: "user:" + e.author, kind: "commented", w: e.w, color: colorOf(posts.get(e.post).account) } });
      // невидимые «якоря»: автор одного аккаунта держится рядом со своим аккаунтом — кластеры без рамок вокруг
      for (const [u, a] of kept) if (a.accounts.size === 1) { const acc = [...a.accounts][0];
        els.push({ group: "edges", data: { id: `e:k:${acc}:${u}`, source: "acc:" + acc, target: "user:" + u, kind: "anchor", w: 1, color: "transparent" } }); }
    } else if (view === "audience") {
      const agg = new Map();
      for (const e of pa) if (kept.has(e.author)) {
        const acc = posts.get(e.post).account, k = acc + "\u0000" + e.author;
        agg.set(k, (agg.get(k) || 0) + e.w); usedAcc.add(acc);
      }
      for (const [u, a] of kept) els.push(authorNode(u, a));
      for (const [k, w] of agg) { const [acc, u] = k.split("\u0000");
        els.push({ group: "edges", data: { id: `e:aa:${k}`, source: "acc:" + acc, target: "user:" + u, kind: "commented", w, color: colorOf(acc) } }); }
    }
    for (const a of usedAcc) els.push(accNode(a));

    if (view === "replies" || st.replyEdges) {
      const pool = view === "replies" ? au : kept;
      const used = new Set(view === "replies" ? [] : kept.keys());
      for (const r of DATA.replies) {
        if (!pool.has(r.from) || !pool.has(r.to)) continue;
        if (view === "replies") for (const u of [r.from, r.to]) if (!used.has(u)) { used.add(u); els.push(authorNode(u, au.get(u))); }
        els.push({ group: "edges", data: { id: `e:r:${r.from}:${r.to}`, source: "user:" + r.from, target: "user:" + r.to, kind: "reply", w: r.w, color: css("--entity-reply") } });
      }
    }
    // скрытые через легенду типы
    const hiddenTypes = st.hidden;
    let out = els;
    if (hiddenTypes.size) {
      const drop = new Set(els.filter((e) => e.group === "nodes" && hiddenTypes.has(e.data.type)).map((e) => e.data.id));
      out = els.filter((e) => e.group === "nodes" ? !drop.has(e.data.id)
        : !(drop.has(e.data.source) || drop.has(e.data.target) || (e.data.kind === "reply" && hiddenTypes.has("reply"))));
    }
    // узлы — раньше рёбер
    out.sort((x, y) => (x.group === "edges") - (y.group === "edges"));
    return { els: out, total, shown: kept.size };
  }

  /* ================= стиль ================= */
  // Подписи — обычный текст без подложки; мелкие появляются только при приближении, чтобы не было каши.
  function style() {
    const surface = css("--color-surface"), text = css("--color-text"), muted = css("--color-text-muted");
    const label = st.labels ? "data(label)" : "";
    const many = cy && cy.edges().length > 3000;
    const fade = anim() ? { "transition-property": "opacity, text-opacity", "transition-duration": 150, "transition-timing-function": "ease-out" } : {};
    return [
      { selector: "node", style: { ...fade,
        width: "data(size)", height: "data(size)", "background-color": css("--entity-author"),
        "border-width": 1, "border-color": surface, label, "font-family": css("--font-sans"), "font-size": 11,
        color: muted, "text-valign": "bottom", "text-margin-y": 4, "min-zoomed-font-size": 8, "text-wrap": "none",
        // тонкий ореол цвета холста: линии под подписью не мешают читать, а «плашки» нет
        "text-outline-color": css("--color-graph-bg"), "text-outline-width": 2, "text-outline-opacity": 0.85,
        "underlay-color": css("--color-accent"), "underlay-opacity": 0, "underlay-padding": 5, "underlay-shape": "ellipse" } },
      { selector: "node[type='cross']", style: { "background-color": css("--entity-cross"), color: text, "font-weight": 500, "z-index": 5 } },
      { selector: "node[type='post']", style: {
        "background-color": css("--entity-post"), shape: "round-rectangle", "underlay-shape": "roundrectangle",
        label: "", "font-family": css("--font-mono"), "font-size": 9 } },
      { selector: "node[type='post'].hl-center, node[type='post']:selected", style: { label } },
      { selector: "node[type='account']", style: {
        width: 30, height: 30, "background-color": "data(ring)", "border-width": 3, "border-color": surface,
        label, color: text, "font-size": "data(fs)", "font-weight": 600, "text-margin-y": 5, "min-zoomed-font-size": 0, "z-index": 10,
        "text-outline-width": 3 } },
      { selector: "edge", style: { ...fade,
        width: "mapData(w, 1, 8, 0.8, 3)", "line-color": "data(color)", opacity: 0.3,
        "curve-style": many ? "haystack" : "straight" } },
      { selector: "edge[kind='anchor']", style: { opacity: 0, events: "no", width: 0 } },
      { selector: "edge[kind='published']", style: { opacity: 0.5, width: 1.2 } },
      { selector: "edge[kind='reply']", style: {
        "line-color": css("--entity-reply"), "curve-style": many ? "haystack" : "bezier", "target-arrow-shape": "triangle",
        "target-arrow-color": css("--entity-reply"), "arrow-scale": 0.7, opacity: 0.7, "line-style": "dashed", "line-dash-pattern": [5, 3],
        width: "mapData(w, 1, 5, 1, 2.5)" } },
      { selector: ".faded", style: { opacity: 0.12, "text-opacity": 0 } },
      { selector: "edge.faded", style: { opacity: 0.04 } },
      { selector: "edge[kind='anchor'].hl, edge[kind='anchor'].faded", style: { opacity: 0 } },
      { selector: "node.quiet", style: { label: "" } },
      { selector: "node.hl", style: { "min-zoomed-font-size": 0, "z-index": 20, color: text } },
      { selector: "node.quiet.hl[type!='post']", style: { label } },
      { selector: "node.hl-center", style: { "underlay-opacity": 0.18, "underlay-padding": 7 } },
      { selector: "edge.hl", style: { opacity: 0.85, "z-index": 20 } },
      { selector: "node:selected", style: { "border-color": css("--color-accent"), "border-width": 3, "underlay-opacity": 0.22, "min-zoomed-font-size": 0 } },
    ];
  }

  /* ================= раскладка ================= */
  const L = window.GraphLayouts;
  const layoutName = () => $("#g-layout").value;

  function fcoseOpts(randomize) {
    const n = cy.nodes().length, big = n > 1500;
    return { name: window.cytoscapeFcose ? "fcose" : "cose", animate: false, fit: false, padding: 48,
      quality: big ? "draft" : "default", randomize, nodeDimensionsIncludeLabels: st.labels && n < 1500,
      nodeSeparation: 90,
      idealEdgeLength: (e) => ({ published: 50, reply: 170, anchor: 130 }[e.data("kind")] || 70),
      edgeElasticity: (e) => ({ published: 0.9, reply: 0.02, anchor: 0.12 }[e.data("kind")] ?? 0.45),
      nodeRepulsion: (nd) => (nd.data("type") === "account" ? 16000 : 6500), gravity: 0.25,
      numIter: big ? 1200 : 2500, tile: true, packComponents: true, uniformNodeDimensions: false };
  }

  /* Считает новые места всех узлов, не двигая граф. */
  function computeTargets({ randomize }) {
    const nodes = cy.nodes(), before = new Map(nodes.map((n) => [n, { ...n.position() }]));
    const ctx = { view, labels: st.labels, order: DATA.accounts.map((a) => a.id) };
    let pos = null;
    const name = layoutName();
    if (name === "tree") pos = L.tree(cy, ctx);
    else if (name === "rings") pos = L.rings(cy, ctx);
    if (!pos) {
      // «Кластеры» (и «Дерево» для вида «Ответы»): считаем встроенной раскладкой и возвращаем узлы на место
      const opts = name === "tree"
        ? { name: "breadthfirst", directed: true, spacingFactor: 1.3, animate: false, fit: false,
            roots: cy.nodes().filter((n) => !n.incomers("edge[kind='reply']").length) }
        : fcoseOpts(randomize);
      cy.layout(opts).run();
      pos = new Map(nodes.map((n) => [n, { ...n.position() }]));
      cy.batch(() => before.forEach((p, n) => n.position(p)));
    }
    // финальный шаг для любой раскладки: ни узлы, ни подписи не налезают друг на друга
    return L.separate(nodes, pos, { labels: st.labels });
  }

  /* Переезд на новые места: один общий цикл анимации для всех узлов и камеры, без пружин и раскачки. */
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  let tween = null;
  function stopTween(finish = true) {
    if (!tween) return;
    cancelAnimationFrame(tween.raf); clearTimeout(tween.guard);
    const t = tween; tween = null;
    if (finish) t.apply(1);
  }
  function animateTo(targets, view, dur = DUR()) {
    stopTween(true);
    const from = [...targets.keys()].map((n) => [n, { ...n.position() }]);
    const v0 = { zoom: cy.zoom(), pan: { ...cy.pan() } }, W = cy.width(), H = cy.height();
    const mid = (v) => ({ x: (W / 2 - v.pan.x) / v.zoom, y: (H / 2 - v.pan.y) / v.zoom });
    const c0 = mid(v0), c1 = view ? mid(view) : c0;
    const apply = (k) => {
      cy.batch(() => from.forEach(([n, p]) => { if (!n.inside()) return; const q = targets.get(n); n.position({ x: p.x + (q.x - p.x) * k, y: p.y + (q.y - p.y) * k }); }));
      if (view) {
        // камера: центр кадра двигается линейно, зум — в логарифме (приближение ощущается равномерным)
        const z = Math.exp(Math.log(v0.zoom) + (Math.log(view.zoom) - Math.log(v0.zoom)) * k);
        const cx = c0.x + (c1.x - c0.x) * k, cyy = c0.y + (c1.y - c0.y) * k;
        cy.viewport({ zoom: z, pan: { x: W / 2 - z * cx, y: H / 2 - z * cyy } });
      }
    };
    if (!dur) { apply(1); return; }
    const t0 = performance.now(), me = { apply };
    const step = (now) => {
      const t = Math.min(1, (now - t0) / dur);
      if (t < 1) { apply(ease(t)); me.raf = requestAnimationFrame(step); }
      else { clearTimeout(me.guard); tween = null; apply(1); }
    };
    me.raf = requestAnimationFrame(step);
    // страховка: если браузер не крутит кадры (вкладка в фоне) — сразу ставим итог
    me.guard = setTimeout(() => { if (tween === me) stopTween(true); }, dur + 400);
    tween = me;
  }
  /* ширина свободной части холста: открытая панель подробностей закрывает правый край */
  const freeWidth = () => (panel.classList.contains("is-open") ? Math.max(cy.width() * 0.4, cy.width() - panel.offsetWidth - 24) : cy.width());
  function fitView(eles, pad = 56, maxZoom = 1.4) {
    const bb = eles.boundingBox(), w = freeWidth(), h = cy.height();
    const zoom = Math.max(cy.minZoom(), Math.min(maxZoom, (w - 2 * pad) / Math.max(bb.w, 1), (h - 2 * pad) / Math.max(bb.h, 1)));
    return { zoom, pan: { x: w / 2 - zoom * (bb.x1 + bb.w / 2), y: h / 2 - zoom * (bb.y1 + bb.h / 2) } };
  }
  function moveCamera(view, dur = DUR()) { animateTo(new Map(), view, dur); }
  /* вид камеры, в который войдут узлы, когда они окажутся на новых местах */
  function fitTargets(targets, eles, pad = 64, maxZoom = 1.4) {
    const xs = [], ys = [];
    eles.nodes().forEach((n) => { const p = targets.get(n) || n.position(), b = L.box(n, st.labels);
      xs.push(p.x - b.w / 2, p.x + b.w / 2); ys.push(p.y - b.h / 2, p.y + b.h / 2 + 2 * b.dy); });
    if (!xs.length) return null;
    const x1 = Math.min(...xs), x2 = Math.max(...xs), y1 = Math.min(...ys), y2 = Math.max(...ys);
    const w = freeWidth(), h = cy.height();
    const zoom = Math.max(cy.minZoom(), Math.min(maxZoom, (w - 2 * pad) / Math.max(x2 - x1, 1), (h - 2 * pad) / Math.max(y2 - y1, 1)));
    return { zoom, pan: { x: w / 2 - zoom * (x1 + x2) / 2, y: h / 2 - zoom * (y1 + y2) / 2 } };
  }

  function runLayout({ randomize = false, fit = true } = {}) {
    if (!cy || !cy.nodes().length) return;
    stopTween(true);
    const big = cy.nodes().length >= 400;
    $("#g-loading").hidden = !big;
    setTimeout(() => {
      let targets = computeTargets({ randomize });
      $("#g-loading").hidden = true;
      // в «Только окружение» общая раскладка запоминается для возврата, а на экране — схема окружения
      if (isolated) { isoSaved = targets; targets = new Map([...targets, ...focusTargets()]); }
      const visible = isolated ? cy.elements(":visible") : cy.elements();
      const camera = fit ? fitTargets(targets, visible) : null;
      animateTo(targets, camera, anim() && cy.nodes().length <= 2500 ? DUR() : 0);
    }, big ? 30 : 0);
  }

  /* ================= отрисовка ================= */
  function render({ relayout = true, randomize = false } = {}) {
    if (!DATA) return;
    if (!cy) init();
    stopTween(true);
    const { els, total, shown } = build();
    $("#g-empty").hidden = !!els.length;

    const want = new Set(els.map((e) => e.data.id));
    const had = cy.nodes().length;
    const removed = cy.nodes().filter((x) => !want.has(x.id())).length;
    const ext = cy.extent(), center = { x: (ext.x1 + ext.x2) / 2, y: (ext.y1 + ext.y2) / 2 };
    const jitter = (k = 40) => (Math.random() - 0.5) * k;
    let added = 0;

    cy.batch(() => {
      cy.elements().filter((x) => !want.has(x.id())).remove();
      for (const e of els) {
        const el = cy.getElementById(e.data.id);
        if (!el.length) continue;
        const { source, target, ...rest } = e.data;
        el.data(rest);
      }
      // новые узлы стартуют рядом с уже стоящими соседями и оттуда переезжают на место
      const fresh = els.filter((e) => !cy.getElementById(e.data.id).length);
      added = fresh.filter((e) => e.group === "nodes").length;
      const neighbor = {};
      for (const e of fresh) if (e.group === "edges") {
        const s = cy.getElementById(e.data.source), t = cy.getElementById(e.data.target);
        if (s.length && !t.length) neighbor[e.data.target] ||= s.position();
        if (t.length && !s.length) neighbor[e.data.source] ||= t.position();
      }
      cy.add(fresh.map((e) => e.group === "nodes"
        ? { ...e, position: neighbor[e.data.id] ? { x: neighbor[e.data.id].x + jitter(), y: neighbor[e.data.id].y + jitter() } : { x: center.x + jitter(200), y: center.y + jitter(200) } }
        : e));
    });
    cy.style(style());

    $("#g-count").textContent = `${pl(cy.nodes().length, ["узел", "узла", "узлов"])} · ${pl(cy.edges("[kind!='anchor']").length, ["связь", "связи", "связей"])} · авторов ${nf.format(shown)} из ${nf.format(total)}`;
    if (isolated) applyIsolation();
    zoomLabels();
    if (relayout && cy.nodes().length) {
      // небольшие изменения — узлы остаются почти на своих местах; крупные — раскладка заново
      const bigChange = added + removed > Math.max(20, had * 0.3);
      runLayout({ randomize: randomize || !had || firstLayout || bigChange, fit: true });
    } else if (cy.nodes().length) {
      // без перестройки: только раздвигаем наложения, если что-то добавилось
      animateTo(L.separate(cy.nodes(), new Map(cy.nodes().map((n) => [n, { ...n.position() }])), { labels: st.labels }), null);
    }
    firstLayout = false;
  }

  /* ================= взаимодействие ================= */
  function init() {
    cy = cytoscape({ container: $("#cy"), minZoom: 0.05, maxZoom: 4,
                     boxSelectionEnabled: false, selectionType: "single",
                     textureOnViewport: false, hideEdgesOnViewport: false, motionBlur: false, pixelRatio: "auto" });
    const tip = $("#g-tip");
    let hoverTimer;
    cy.on("mouseover", "node", (e) => {
      clearTimeout(hoverTimer);
      highlight(e.target);
      showTip(e.target, e.renderedPosition);
      $("#cy").style.cursor = "pointer";
    });
    cy.on("mousemove", "node", (e) => moveTip(e.renderedPosition));
    cy.on("mouseout", "node", () => {
      tip.classList.remove("is-visible");
      $("#cy").style.cursor = "";
      hoverTimer = setTimeout(() => { const s = cy.$("node:selected"); s.length ? highlight(s) : clearHL(); }, 60);
    });
    cy.on("tap", "node", (e) => { highlight(e.target); openPanel(e.target); fadeHint(); });
    cy.on("dbltap", "node", (e) => { toggleIsolation(e.target); fadeHint(); });
    cy.on("dbltap", (e) => { if (e.target === cy && isolated) clearIsolation(); });
    cy.on("tap", (e) => { if (e.target === cy) { clearHL(); closePanel(); } });
    // пользователь сам крутит или тянет — анимация камеры сразу уступает
    $("#cy").addEventListener("wheel", () => stopTween(true), { passive: true });
    $("#cy").addEventListener("pointerdown", () => stopTween(true));
    cy.on("grab", "node", () => tip.classList.remove("is-visible"));
    cy.on("zoom pan", () => tip.classList.remove("is-visible"));
    cy.on("zoom", () => { clearTimeout(zoomTimer); zoomTimer = setTimeout(zoomLabels, 40); });
  }
  /* Подписи по масштабу: издалека видны только названия аккаунтов (их шрифт растёт, чтобы читаться),
     ники авторов появляются, когда приближаешь граф и они становятся читаемого размера. */
  let zoomTimer;
  function zoomLabels() {
    if (!cy) return;
    const z = cy.zoom();
    cy.batch(() => {
      // шрифт аккаунтов растёт при отдалении, но у каждого ровно настолько, чтобы не налезть на соседний аккаунт
      const accs = cy.nodes("[type='account']:visible"), want = Math.min(22, Math.max(12, 11 / z)) / 12;
      const room = new Map(accs.map((a) => [a, want]));
      accs.forEach((a) => accs.forEach((b) => {
        if (a.id() >= b.id()) return;
        const pa = a.position(), pb = b.position(), ba = L.box(a, true), bb = L.box(b, true);   // размеры при 12px
        const s = Math.max(1, Math.max(Math.abs(pa.x - pb.x) / ((ba.w + bb.w) / 2), Math.abs(pa.y - pb.y) / ((ba.h + bb.h) / 2)));
        if (s < room.get(a)) room.set(a, s);
        if (s < room.get(b)) room.set(b, s);
      }));
      accs.forEach((n) => { const fs = Math.round(12 * room.get(n)); if (n.data("fs") !== fs) n.data("fs", fs); });
      cy.nodes("[type='author'],[type='cross']").toggleClass("quiet", z < 0.8);
    });
  }

  const kindName = { account: "Аккаунт", post: "Пост", author: "Автор комментариев", cross: "Автор у нескольких аккаунтов" };
  const mark = (t, color) => `<i class="mark mark--${t}"${color ? ` style="background:${color}"` : ""}></i>`;
  const nodeTitle = (n) => (n.data("type") === "account" ? "@" + n.data("ref") : n.data("label"));

  function showTip(node, p) {
    const d = node.data(), tip = $("#g-tip");
    const m = mark(d.type, d.type === "account" ? d.ring : "");
    let html = "";
    if (d.type === "account") {
      const acc = DATA.accounts.find((a) => a.id === d.ref) || {};
      const posts = DATA.posts.filter((x) => x.account === d.ref);
      html = `<div class="tip-title">${m}@${esc(d.ref)}</div><div class="tip-row">${esc(acc.title || "")}</div>
        <div class="tip-row">постов ${posts.length}, комментариев ${nf.format(posts.reduce((s, x) => s + x.n, 0))}</div>`;
    } else if (d.type === "post") {
      const p0 = DATA.posts.find((x) => x.id === d.ref) || {};
      html = `<div class="tip-title">${m}<span class="mono">${esc(d.label)}</span></div>
        <div class="tip-row">@${esc(p0.account)}, ${esc(fmtDate(p0.ts))}</div><div class="tip-row">комментариев: ${d.n}</div>
        ${p0.caption ? `<div class="tip-row">${esc(p0.caption.slice(0, 120))}${p0.caption.length > 120 ? "…" : ""}</div>` : ""}`;
    } else {
      const a = DATA.authors.find((x) => x.id === d.ref) || { accounts: [], n: 0, n_posts: 0 };
      html = `<div class="tip-title">${m}${esc(d.ref)}</div>
        <div class="tip-row">комментариев ${a.n}, постов ${a.n_posts}, аккаунтов ${a.accounts.length}</div>
        <div class="tip-row">${a.accounts.slice(0, 4).map((x) => "@" + esc(x)).join(", ")}${a.accounts.length > 4 ? "…" : ""}</div>`;
    }
    tip.innerHTML = html; tip.hidden = false; moveTip(p);
    tip.classList.add("is-visible");
  }
  function moveTip(p) {
    const tip = $("#g-tip"), wrap = $("#graph-canvas");
    const x = Math.min(p.x + 16, wrap.clientWidth - tip.offsetWidth - 8), y = Math.min(p.y + 16, wrap.clientHeight - tip.offsetHeight - 8);
    tip.style.left = x + "px"; tip.style.top = y + "px";
  }

  function highlight(node) {
    const hood = node.closedNeighborhood();
    cy.batch(() => {
      cy.elements().removeClass("hl hl-center").addClass("faded");
      hood.removeClass("faded").addClass("hl");
      node.addClass("hl-center");
    });
  }
  function clearHL() { cy && cy.elements().removeClass("faded hl hl-center"); }

  /* «Только окружение»: узел, его соседи, а для поста/аккаунта — и соседи соседей.
     Включается и выключается одной и той же кнопкой (или двойным кликом по узлу). */
  function toggleIsolation(node) { isolated === node.id() ? clearIsolation() : isolate(node); }
  function isolate(node) {
    if (!isoSaved) isoSaved = new Map(cy.nodes().map((n) => [n, { ...n.position() }]));
    isolated = node.id();
    applyIsolation();
    $("#g-isolate-text").textContent = `Окружение ${nodeTitle(node)}`;
    $("#g-isolate").hidden = false;
    const targets = focusTargets();
    animateTo(targets, fitTargets(targets, cy.nodes(":visible"), 44, 1.3), DUR());
    syncIsoButtons();
  }
  /* схема окружения: узел в центре, соседи — кольцами вокруг; подписи не налезают */
  function focusTargets() {
    const c = cy.getElementById(isolated), kept = cy.nodes(":visible");
    if (!c.length || !kept.length) return new Map();
    return L.separate(kept, L.focus(c, kept, st.labels), { labels: st.labels });
  }
  function applyIsolation() {
    const n = cy.getElementById(isolated);
    if (!n.length) return clearIsolation();
    let keep = n.closedNeighborhood();
    // для аккаунта — ещё и авторы его постов; для поста и автора хватает прямых соседей
    if (n.data("type") === "account") keep = keep.union(keep.nodes("[type='post']").connectedEdges("[kind='commented']").connectedNodes());
    keep = keep.union(keep.nodes().edgesWith(keep.nodes()));
    cy.batch(() => {
      cy.elements().style("display", "none"); keep.style("display", "element");
      // в окружении ничего не приглушаем: все видимые узлы подписаны
      keep.removeClass("faded"); keep.nodes().addClass("hl");
    });
  }
  function clearIsolation() {
    const was = isolated;
    isolated = null;
    $("#g-isolate").hidden = true;
    syncIsoButtons();
    if (!cy || !was) return;
    cy.batch(() => cy.elements().style("display", "element"));
    const sel = panel.classList.contains("is-open") && cy.getElementById(panel.dataset.node || "");
    sel && sel.length ? highlight(sel) : clearHL();
    // узлы возвращаются на свои места в общем графе
    const back = new Map();
    if (isoSaved) isoSaved.forEach((p, n) => { if (!n.removed()) back.set(n, p); });
    isoSaved = null;
    animateTo(back, fitTargets(back, cy.elements()), DUR());
  }
  function syncIsoButtons() {
    $$("[data-isolate]").forEach((b) => {
      const on = isolated === b.dataset.isolate;
      b.setAttribute("aria-pressed", String(on));
      b.textContent = on ? "Показать весь граф" : "Только окружение";
    });
  }
  $("#g-isolate-off").onclick = clearIsolation;

  function focus(q, open = true) {
    q = q.trim().toLowerCase().replace(/^@/, "");
    if (!cy || !q) return;
    let n = cy.getElementById("user:" + q);
    if (!n.length) n = cy.getElementById("acc:" + q);
    if (!n.length) n = cy.getElementById("post:" + (DATA.posts.find((p) => p.shortcode.toLowerCase() === q)?.id || ""));
    if (!n.length) return open && toast("Не найдено на графе: проверьте фильтры или «топ авторов»");
    if (isolated && n.style("display") === "none") clearIsolation();
    cy.$(":selected").unselect(); n.select();
    highlight(n);
    if (open) openPanel(n, { zoom: Math.max(cy.zoom(), 1.2) });
    else moveCamera(centerOn(n, Math.max(cy.zoom(), 1.2)));
  }

  const fadeHint = () => { $("#g-hint").style.opacity = 0; };
  setTimeout(fadeHint, 9000);

  /* ================= панель подробностей ================= */
  const panel = $("#detail");
  function closePanel() {
    if (!panel.classList.contains("is-open")) return;
    panel.classList.remove("is-open"); cy?.$(":selected").unselect();
  }
  /* Камера так, чтобы узел оказался в центре свободной части холста (слева от панели) */
  function centerOn(node, zoom = cy.zoom()) {
    const H = cy.height(), free = freeWidth();
    const p = node.position();
    return { zoom, pan: { x: free / 2 - zoom * p.x, y: H / 2 - zoom * p.y } };
  }
  function chip(acc) {
    return `<a href="#" class="chip" data-focus="${esc(acc)}"><i class="mark mark--account" style="background: var(${accColor[acc] || "--gray-500"})"></i>@${esc(acc)}</a>`;
  }
  /* Комментарий: кто и когда → текст → где (аккаунт, пост, лайки) */
  function commentHTML(c, reply = false) {
    return `<div class="comment${reply ? " comment--reply" : ""}">
      <div class="comment-meta"><a href="#" data-focus="${esc(c.username)}" class="comment-author">${esc(c.username)}</a>
        ${c.reply_to ? `<span>ответ @${esc(c.reply_to)}</span>` : ""}<span class="grow"></span>
        <time class="comment-date">${esc(fmtDate(c.ts))}</time></div>
      <div class="comment-text">${esc(c.text)}</div>
      <div class="comment-foot">${c.account ? `<span>@${esc(c.account)}</span>` : ""}
        <a href="${esc(c.post_url)}" target="_blank" rel="noopener">пост ${esc(shortcode(c.post_url))}</a>
        ${c.likes ? `<span title="Лайки"><svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M8 13.5S2.5 10.2 2.5 6.3A2.8 2.8 0 0 1 8 5a2.8 2.8 0 0 1 5.5 1.3C13.5 10.2 8 13.5 8 13.5Z"/></svg> ${c.likes}</span>` : ""}</div></div>`;
  }
  function threaded(items) {
    const byParent = {}; items.forEach((c) => { if (c.parent_id) (byParent[c.parent_id] ||= []).push(c); });
    const ids = new Set(items.map((c) => c.id));
    const roots = items.filter((c) => !c.parent_id || !ids.has(c.parent_id));
    return roots.map((c) => commentHTML(c, !!c.parent_id) + (byParent[c.id] || []).sort((a, b) => (a.ts > b.ts ? 1 : -1)).map((r) => commentHTML(r, true)).join("")).join("");
  }
  /* Единая структура панели для любого узла:
     вид узла и крестик → заголовок → подзаголовок → цифры → кнопки в один ряд → содержимое */
  function panelHTML({ node, title, mono = false, sub = "", stats = [], actions = "", body = "" }) {
    const t = node.data("type");
    const isoOn = isolated === node.id();
    return `<div class="dp-head">
        <div class="dp-top"><span class="dp-kind">${mark(t, t === "account" ? node.data("ring") : "")}${kindName[t]}</span>
          <button class="icon-btn" data-close aria-label="Закрыть" title="Закрыть (Esc)"><svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg></button></div>
        <h2 class="dp-title${mono ? " mono" : ""}">${title}</h2>
        ${sub ? `<div class="dp-sub">${sub}</div>` : ""}
        ${stats.length ? `<dl class="dp-stats">${stats.map(([v, l]) => `<div><dt>${v}</dt><dd>${l}</dd></div>`).join("")}</dl>` : ""}
        <div class="dp-actions">${actions}
          <button class="btn btn--sm" data-isolate="${esc(node.id())}" aria-pressed="${isoOn}">${isoOn ? "Показать весь граф" : "Только окружение"}</button></div>
      </div>
      <div class="dp-body">${body}</div>`;
  }
  const section = (title, html) => `<section class="dp-section"><h3>${title}</h3>${html}</section>`;
  const loading = `<div class="muted">Загрузка…</div>`;

  async function openPanel(node, { zoom } = {}) {
    const t = node.data("type"), ref = node.data("ref");
    panel.classList.add("is-open");
    // узел уезжает в свободную часть холста, только если его закрыла панель (или явно просили приблизить)
    const rp = node.renderedPosition(), covered = rp.x > cy.width() - panel.offsetWidth - 40;
    if (zoom || covered) moveCamera(centerOn(node, zoom || cy.zoom()));
    const token = (panel.dataset.node = node.id());

    if (t === "account") {
      const acc = DATA.accounts.find((a) => a.id === ref) || {};
      const posts = DATA.posts.filter((p) => p.account === ref);
      const top = node.neighborhood("node[type='post']").neighborhood("node[type='author'],node[type='cross']").add(node.neighborhood("node[type='author'],node[type='cross']"));
      const topList = top.sort((a, b) => b.data("n") - a.data("n")).slice(0, 15);
      panel.innerHTML = panelHTML({ node, title: "@" + esc(ref),
        sub: esc([acc.title, acc.sphere].filter(Boolean).join(", ")),
        stats: [[posts.length, "постов"], [nf.format(posts.reduce((s, p) => s + p.n, 0)), "комментариев"], [topList.length ? top.length : 0, "авторов на графе"]],
        actions: `<a class="btn btn--sm btn--primary" href="https://www.instagram.com/${esc(ref)}/" target="_blank" rel="noopener">Открыть в Instagram</a>`,
        body: section("Самые активные авторы", `<div class="dp-list">${topList.map((n) => `<a href="#" data-focus="${esc(n.data("ref"))}">${mark(n.data("type"))}<span class="grow">${esc(n.data("ref"))}</span><span class="count">${n.data("n")}</span></a>`).join("") || '<span class="muted">Нет авторов на графе</span>'}</div>`) });
      return;
    }
    if (t === "post") {
      const p = DATA.posts.find((x) => x.id === ref) || {};
      const cap = p.caption ? section("Подпись к посту", `<div class="comment-text muted">${esc(p.caption)}</div>`) : "";
      const base = { node, title: esc(p.shortcode), mono: true, sub: `${chip(p.account)}<span class="mono">${esc(fmtDate(p.ts))}</span>`,
        stats: [[nf.format(p.n), "комментариев"]],
        actions: `<a class="btn btn--sm btn--primary" href="${esc(ref)}" target="_blank" rel="noopener">Открыть пост</a>` };
      panel.innerHTML = panelHTML({ ...base, body: cap + loading });
      const { items, total } = await api("/api/comments?" + new URLSearchParams({ post: ref, limit: 500 }));
      if (panel.dataset.node !== token) return;
      panel.innerHTML = panelHTML({ ...base, body: cap + section(`Комментарии (${nf.format(total)})`, `<div class="dp-comments">${threaded(items.reverse())}</div>`) });
      return;
    }
    const a = DATA.authors.find((x) => x.id === ref) || { accounts: [], n: 0, n_posts: 0 };
    const out = DATA.replies.filter((r) => r.from === ref), inc = DATA.replies.filter((r) => r.to === ref);
    const people = (list, key) => list.sort((x, y) => y.w - x.w).slice(0, 10).map((r) => `<a href="#" class="chip" data-focus="${esc(r[key])}">@${esc(r[key])}<span class="muted">×${r.w}</span></a>`).join("");
    const rel = (out.length ? section("Отвечал", `<div class="dp-chips">${people(out, "to")}</div>`) : "") + (inc.length ? section("Ему отвечали", `<div class="dp-chips">${people(inc, "from")}</div>`) : "");
    const base = { node, title: esc(ref), sub: `<span class="dp-chips">${a.accounts.map(chip).join("")}</span>`,
      stats: [[a.n, "комментариев"], [a.n_posts, "постов"], [a.accounts.length, "аккаунтов"]],
      actions: `<a class="btn btn--sm btn--primary" href="https://www.instagram.com/${esc(ref)}/" target="_blank" rel="noopener">Профиль</a>
        <button class="btn btn--sm btn--ghost" data-table="${esc(ref)}">В таблице</button>` };
    panel.innerHTML = panelHTML({ ...base, body: rel + loading });
    const { items } = await api("/api/comments?" + new URLSearchParams({ author: ref, limit: 300 }));
    if (panel.dataset.node !== token) return;
    panel.innerHTML = panelHTML({ ...base, body: rel + section("Комментарии", `<div class="dp-comments">${items.map((c) => commentHTML(c)).join("")}</div>`) });
  }
  panel.addEventListener("click", (e) => {
    const f = e.target.closest("[data-focus]"); if (f) { e.preventDefault(); $("#g-search").value = f.dataset.focus; focus(f.dataset.focus); return; }
    if (e.target.closest("[data-close]")) { clearHL(); return closePanel(); }
    const iso = e.target.closest("[data-isolate]"); if (iso) return toggleIsolation(cy.getElementById(iso.dataset.isolate));
    const tb = e.target.closest("[data-table]");
    if (tb) { e.preventDefault(); $("#c-author").value = tb.dataset.table; go("comments"); }
  });

  /* ================= элементы управления ================= */
  let rt; const rerender = (o) => { clearTimeout(rt); rt = setTimeout(() => render(o), 120); };
  $$("#view-tabs button").forEach((b) => b.addEventListener("click", () => {
    view = b.dataset.view; $$("#view-tabs button").forEach((x) => x.setAttribute("aria-selected", x === b));
    clearIsolation(); rerender({ randomize: true });
  }));
  $("#g-accounts").addEventListener("change", (e) => {
    e.target.checked ? st.accounts.add(e.target.value) : st.accounts.delete(e.target.value);
    localStorage.setItem("g-accounts", JSON.stringify([...st.accounts])); rerender();
  });
  $("#g-acc-all").onclick = (e) => { e.preventDefault(); DATA.accounts.forEach((a) => st.accounts.add(a.id)); localStorage.removeItem("g-accounts"); renderAccountFilter(); rerender(); };
  $("#g-acc-none").onclick = (e) => { e.preventDefault(); st.accounts.clear(); localStorage.setItem("g-accounts", "[]"); renderAccountFilter(); rerender(); };
  // ползунок: цифра меняется сразу, а граф перестраивается один раз — когда ползунок отпустили
  [["#g-min-c", "minC"], ["#g-min-a", "minA"], ["#g-top", "top"]].forEach(([s, k]) => {
    $(s).addEventListener("input", (e) => { $(s + "-v").textContent = e.target.value; });
    $(s).addEventListener("change", (e) => { st[k] = +e.target.value; rerender(); });
  });
  $("#g-from").addEventListener("change", (e) => { st.from = e.target.value; rerender(); });
  $("#g-to").addEventListener("change", (e) => { st.to = e.target.value; rerender(); });
  $("#g-reply-edges").addEventListener("change", (e) => { st.replyEdges = e.target.checked; rerender({ relayout: false }); });
  $("#g-labels").addEventListener("change", (e) => { st.labels = e.target.checked; if (cy) { cy.style(style()); runLayout({ fit: false }); } });
  $("#g-animate").checked = st.animate;
  $("#g-animate").addEventListener("change", (e) => { st.animate = e.target.checked; cy && cy.style(style()); });
  $$(".legend-item").forEach((b) => b.addEventListener("click", () => {
    const t = b.dataset.toggle, on = b.getAttribute("aria-pressed") === "true";
    b.setAttribute("aria-pressed", String(!on));
    on ? st.hidden.add(t) : st.hidden.delete(t);
    rerender({ relayout: false });
  }));
  /* поиск: до 8 подсказок под полем, стрелки ↑↓ и Enter */
  const sInput = $("#g-search"), sList = $("#g-suggest");
  let sItems = [], sIdx = -1;
  function suggest() {
    const q = sInput.value.trim().toLowerCase().replace(/^@/, "");
    sItems = !q ? [] : searchIndex.filter((x) => x.q.includes(q))
      .sort((a, b) => (b.q.startsWith(q) - a.q.startsWith(q)) || (b.n - a.n)).slice(0, 8);
    sIdx = -1;
    sList.innerHTML = sItems.map((x, i) => `<button type="button" role="option" data-i="${i}">${mark(x.kind)}
      <span class="grow${x.kind === "post" ? " mono" : ""}">${esc(x.label)}</span>${isFinite(x.n) ? `<span class="count">${x.n}</span>` : ""}</button>`).join("");
    sList.hidden = !sItems.length; sInput.setAttribute("aria-expanded", String(!!sItems.length));
  }
  const hideSuggest = () => { sList.hidden = true; sInput.setAttribute("aria-expanded", "false"); };
  const pick = (x) => { sInput.value = x.label.replace(/^@/, ""); hideSuggest(); focus(sInput.value); };
  sInput.addEventListener("input", suggest);
  sInput.addEventListener("blur", () => setTimeout(hideSuggest, 120));
  sInput.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!sItems.length) return; e.preventDefault();
      sIdx = (sIdx + (e.key === "ArrowDown" ? 1 : -1) + sItems.length) % sItems.length;
      [...sList.children].forEach((b, i) => b.setAttribute("aria-selected", String(i === sIdx)));
    } else if (e.key === "Enter") { e.preventDefault(); sIdx >= 0 ? pick(sItems[sIdx]) : (hideSuggest(), focus(sInput.value)); }
  });
  sList.addEventListener("mousedown", (e) => { const b = e.target.closest("[data-i]"); if (b) { e.preventDefault(); pick(sItems[+b.dataset.i]); } });
  $("#g-layout").addEventListener("change", () => runLayout({ randomize: true }));
  $("#g-relayout").onclick = () => runLayout({ randomize: true });
  const zoomBy = (k) => {
    if (!cy) return;
    const z = Math.min(cy.maxZoom(), Math.max(cy.minZoom(), cy.zoom() * k)), W = cy.width() / 2, H = cy.height() / 2, p = cy.pan();
    moveCamera({ zoom: z, pan: { x: W - (W - p.x) * z / cy.zoom(), y: H - (H - p.y) * z / cy.zoom() } }, anim() ? 220 : 0);
  };
  $("#g-zoom-in").onclick = () => zoomBy(1.35);
  $("#g-zoom-out").onclick = () => zoomBy(1 / 1.35);
  $("#g-fit").onclick = () => cy && moveCamera(fitView(cy.elements(":visible")));
  $("#g-reload").onclick = async () => { await load(); render({ randomize: true }); toast("Данные графа обновлены"); };
  $("#g-png").onclick = () => {
    if (!cy) return;
    const a = document.createElement("a");
    a.href = cy.png({ full: true, scale: 2, bg: css("--color-graph-bg") });
    a.download = "comments_graph.png"; a.click();
  };
  document.addEventListener("keydown", (e) => {
    if (!$("#page-graph").classList.contains("is-active")) return;
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName);
    if (e.key === "Escape") {
      if (typing) { document.activeElement.blur(); return; }
      // Esc снимает по одному слою: окружение → панель → подсветку
      if (isolated) return clearIsolation();
      if (panel.classList.contains("is-open")) { clearHL(); return closePanel(); }
      return clearHL();
    }
    if (typing || e.metaKey || e.ctrlKey) return;
    if (e.key === "f" || e.key === "а") { e.preventDefault(); $("#g-fit").click(); }
    else if (e.key === "/") { e.preventDefault(); $("#g-search").focus(); }
    else if (e.key === "+" || e.key === "=") zoomBy(1.35);
    else if (e.key === "-") zoomBy(1 / 1.35);
    else if (e.key === "r" || e.key === "к") runLayout({ randomize: true });
  });

  window.Graph = {
    async show() {
      if (stale || !DATA) { firstLayout = true; await load(); render({ randomize: true }); }
      else cy?.resize();
    },
    invalidate() { stale = true; },
  };
})();
