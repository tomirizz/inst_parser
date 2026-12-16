/* Раскладки графа и раздвигание наложений.
   Все функции только считают координаты (Map: узел → {x, y}) и ничего не двигают сами:
   переход к новым местам делает graph.js одной общей анимацией. */
(() => {
  const TAU = Math.PI * 2;
  const ctx = document.createElement("canvas").getContext("2d");
  const fontFamily = () => getComputedStyle(document.documentElement).getPropertyValue("--font-sans").trim() || "sans-serif";
  const widthCache = new Map();

  /* Ширина подписи узла в координатах графа (как она рисуется при масштабе 1). */
  function labelWidth(text, px, weight) {
    const k = `${weight}|${px}|${text}`;
    if (!widthCache.has(k)) { ctx.font = `${weight} ${px}px ${fontFamily()}`; widthCache.set(k, ctx.measureText(text).width); }
    return widthCache.get(k);
  }
  /* Прямоугольник, который занимают узел и подпись под ним. */
  function box(n, labels) {
    const t = n.data("type"), size = t === "account" ? 30 : n.data("size") || 10;
    const hasLabel = labels && t !== "post";
    if (!hasLabel) return { w: size, h: size, dy: 0 };
    const px = t === "account" ? 12 : 11, lw = labelWidth(n.data("label") || "", px, t === "account" ? 600 : 400);
    const lh = px + 3, gap = t === "account" ? 5 : 4;
    return { w: Math.max(size, lw), h: size + gap + lh, dy: (gap + lh) / 2 };
  }

  /* Раздвигает узлы так, чтобы ни узлы, ни подписи не налезали друг на друга.
     Каждая пара перекрытий расталкивается по той оси, где перекрытие меньше, — картинка почти не меняется. */
  function separate(nodes, pos, { labels = true, pad = 8, iterations = 120 } = {}) {
    const items = nodes.map((n) => {
      const b = box(n, labels), p = pos.get(n) || n.position();
      return { n, w: b.w + pad, h: b.h + pad, dy: b.dy, x: p.x, y: p.y + b.dy, heavy: n.data("type") === "account" };
    });
    if (items.length < 2) return pos;
    const cell = Math.max(40, Math.min(240, Math.max(...items.map((i) => Math.max(i.w, i.h)))));
    for (let it = 0; it < iterations; it++) {
      const grid = new Map();
      for (const a of items) {
        const gx = Math.floor(a.x / cell), gy = Math.floor(a.y / cell), k = gx + "," + gy;
        (grid.get(k) || grid.set(k, []).get(k)).push(a);
      }
      let moved = 0;
      for (const a of items) {
        const gx = Math.floor(a.x / cell), gy = Math.floor(a.y / cell);
        for (let i = gx - 1; i <= gx + 1; i++) for (let j = gy - 1; j <= gy + 1; j++) {
          const bucket = grid.get(i + "," + j); if (!bucket) continue;
          for (const b of bucket) {
            if (b === a || b.n.id() < a.n.id()) continue;
            let dx = b.x - a.x, dy = b.y - a.y;
            const ox = (a.w + b.w) / 2 - Math.abs(dx), oy = (a.h + b.h) / 2 - Math.abs(dy);
            if (ox <= 0 || oy <= 0) continue;
            moved++;
            // аккаунты почти не двигаются, уступают мелкие узлы
            const wa = a.heavy && !b.heavy ? 0.1 : !a.heavy && b.heavy ? 0.9 : 0.5, wb = 1 - wa;
            if (ox < oy) { const s = (dx || (Math.random() - 0.5)) < 0 ? -1 : 1, m = ox + 0.5; a.x -= s * m * wa; b.x += s * m * wb; }
            else { const s = (dy || (Math.random() - 0.5)) < 0 ? -1 : 1, m = oy + 0.5; a.y -= s * m * wa; b.y += s * m * wb; }
          }
        }
      }
      if (!moved) break;
    }
    const out = new Map(pos);
    for (const i of items) out.set(i.n, { x: i.x, y: i.y - i.dy });
    return out;
  }

  const median = (arr, d) => { if (!arr.length) return d; const s = [...arr].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };
  const people = (cy) => cy.nodes("[type='author'],[type='cross']");
  const kids = (n, sel) => n.connectedEdges("[kind!='anchor'][kind!='reply']").connectedNodes(sel).not(n);
  const accountOrder = (cy, order) => cy.nodes("[type='account']").sort((a, b) => order.indexOf(a.data("ref")) - order.indexOf(b.data("ref")));

  /* «Дерево»: строка аккаунтов, под каждым — его посты, ниже — авторы.
     Автор встаёт под теми постами, которые комментировал (по среднему положению); много авторов — в несколько рядов. */
  function tree(cy, { view, labels, order }) {
    const pos = new Map();
    const accs = accountOrder(cy, order), authors = people(cy);
    const colW = Math.max(70, Math.min(140, median(authors.map((n) => box(n, labels).w), 60) + 18));
    const rowH = 52;
    let barycenter;

    if (view === "full") {
      const PS = 24, GAP = 56;
      let x = 0;
      accs.forEach((a) => {
        const posts = kids(a, "[type='post']").sort((p, q) => (p.data("ts") || "").localeCompare(q.data("ts") || ""));
        const w = Math.max(posts.length * PS, box(a, labels).w + 20);
        const x0 = x + (w - posts.length * PS) / 2 + PS / 2;
        posts.forEach((p, i) => pos.set(p, { x: x0 + i * PS, y: 140 }));
        pos.set(a, { x: x + w / 2, y: 0 });
        x += w + GAP;
      });
      barycenter = (u) => { const ps = kids(u, "[type='post']").filter((p) => pos.has(p)); return ps.length ? ps.reduce((s, p) => s + pos.get(p).x, 0) / ps.length : 0; };
    } else {
      let x = 0;
      accs.forEach((a) => { const w = box(a, labels).w + 60; pos.set(a, { x: x + w / 2, y: 0 }); x += w; });
      barycenter = (u) => { const as = kids(u, "[type='account']").filter((p) => pos.has(p)); return as.length ? as.reduce((s, p) => s + pos.get(p).x, 0) / as.length : 0; };
    }
    if (view === "replies" || !accs.length) return replyTree(cy, colW, rowH);

    const xs = [...pos.values()].map((p) => p.x), left = Math.min(...xs), right = Math.max(...xs), mid = (left + right) / 2;
    const list = authors.map((u) => [u, barycenter(u)]).sort((p, q) => p[1] - q[1] || q[0].data("n") - p[0].data("n"));
    const n = list.length; if (!n) return pos;
    const C = Math.max(1, Math.floor((right - left) / colW) + 1, Math.ceil(Math.sqrt(n * 2.2)));
    const R = Math.ceil(n / C), y0 = view === "full" ? 300 : 170;
    const gridW = (Math.ceil(n / R) - 1) * colW;
    list.forEach(([u], i) => {
      const col = Math.floor(i / R), row = i % R;
      pos.set(u, { x: mid - gridW / 2 + col * colW, y: y0 + row * rowH });
    });
    return pos;
  }

  /* «Дерево» для вида «Ответы»: сверху те, кому отвечали, но кто сам никому не отвечал по цепочке выше,
     ниже — уровни ответов. Широкий уровень переносится на несколько рядов, чтобы картинка не была лентой. */
  function replyTree(cy, colW, rowH) {
    const pos = new Map(), nodes = people(cy);
    if (!nodes.length) return pos;
    const level = new Map();
    // ответ идёт от автора к тому, кому он ответил: корни — авторы без входящих ответов
    let frontier = nodes.filter((n) => !n.incomers("edge[kind='reply']").length);
    if (!frontier.length) frontier = nodes.sort((a, b) => b.degree() - a.degree()).slice(0, 1);
    frontier.forEach((n) => level.set(n, 0));
    while (frontier.length) {
      const next = [];
      frontier.forEach((n) => n.outgoers("edge[kind='reply']").targets().forEach((t) => { if (!level.has(t)) { level.set(t, level.get(n) + 1); next.push(t); } }));
      frontier = next;
    }
    nodes.forEach((n) => { if (!level.has(n)) level.set(n, 0); });
    const C = Math.max(6, Math.ceil(Math.sqrt(nodes.length * 3)));
    const order = new Map();
    let y = 0;
    const maxL = Math.max(...level.values());
    for (let l = 0; l <= maxL; l++) {
      const row = nodes.filter((n) => level.get(n) === l).map((n) => {
        const ps = n.incomers("edge[kind='reply']").sources().filter((p) => order.has(p));
        return [n, ps.length ? ps.reduce((s, p) => s + order.get(p), 0) / ps.length : 0];
      }).sort((a, b) => a[1] - b[1]);
      row.forEach(([n], i) => {
        const r = Math.floor(i / C), c = i % C, inRow = Math.min(C, row.length - r * C);
        const x = (c - (inRow - 1) / 2) * colW;
        order.set(n, x); pos.set(n, { x, y: y + r * rowH });
      });
      y += Math.ceil(row.length / C) * rowH + 70;
    }
    return pos;
  }

  /* «Кольца» для «Ответов»: самые обсуждаемые авторы в центре, остальные — кольцами вокруг */
  function replyRings(cy, sA) {
    const pos = new Map(), list = people(cy).sort((a, b) => b.degree() - a.degree());
    let i = 0, k = 0;
    while (i < list.length) {
      const r = k === 0 ? 0 : 60 + k * 64, cap = k === 0 ? 1 : Math.max(6, Math.floor((TAU * r) / sA));
      const ring = list.slice(i, i + cap);
      ring.forEach((n, j) => { const t = (TAU * j) / ring.length + (k % 2 ? Math.PI / ring.length : 0); pos.set(n, { x: r * Math.cos(t), y: r * Math.sin(t) }); });
      i += cap; k++;
    }
    return pos;
  }

  /* «Только окружение»: выбранный узел в центре, его прямые соседи — первым кольцом,
     соседи соседей — внешними кольцами напротив «родителя». Так окружение читается как схема. */
  function focus(center, nodes, labels) {
    const pos = new Map(), c = { ...center.position() }, angle = new Map([[center, 0]]);
    const inSet = new Set(nodes.map((n) => n.id()));
    const near = (n) => n.connectedEdges("[kind!='reply'][kind!='anchor']").connectedNodes().filter((m) => m !== n && inSet.has(m.id()));
    const level = new Map([[center, 0]]);
    let frontier = [center];
    while (frontier.length) {
      const next = [];
      frontier.forEach((n) => near(n).forEach((m) => { if (!level.has(m)) { level.set(m, level.get(n) + 1); next.push(m); } }));
      frontier = next;
    }
    const maxL = Math.max(0, ...level.values());
    nodes.forEach((n) => { if (!level.has(n)) level.set(n, maxL + 1); });
    const circMean = (as) => { let s = 0, k = 0; as.forEach((a) => { s += Math.sin(a); k += Math.cos(a); }); return Math.atan2(s, k); };
    pos.set(center, c);
    let r = 0;
    for (let l = 1; l <= maxL + 1; l++) {
      const row = nodes.filter((n) => level.get(n) === l);
      if (!row.length) continue;
      // порядок по углу «родителей», чтобы связи шли наружу, а не через весь круг
      const items = row.map((n) => {
        const ps = n.connectedEdges().connectedNodes().filter((m) => angle.has(m) && level.get(m) < l);
        return [n, ps.length && l > 1 ? circMean(ps.map((m) => angle.get(m))) : 0];
      });
      if (l === 1) items.sort((a, b) => (a[0].data("type") + (a[0].data("ts") || a[0].data("label") || "")).localeCompare(b[0].data("type") + (b[0].data("ts") || b[0].data("label") || "")));
      else items.sort((a, b) => ((a[1] + TAU) % TAU) - ((b[1] + TAU) % TAU));
      const slot = Math.max(28, median(row.map((n) => box(n, labels).w), 30) + 14);
      // у поста его аккаунт стоит отдельно сверху, а комментаторы — кольцом с просветом под ним
      let gapTop = false;
      if (l === 1 && center.data("type") === "post") {
        const accs = items.filter(([n]) => n.data("type") === "account");
        if (accs.length) {
          gapTop = true;
          const rest = items.length - accs.length, rTop = Math.max(110, ((rest + 1) * slot) / TAU) + 80;
          accs.forEach(([a], j) => { angle.set(a, -Math.PI / 2); pos.set(a, { x: c.x + (j - (accs.length - 1) / 2) * 120, y: c.y - rTop }); });
          items.splice(0, items.length, ...items.filter(([n]) => n.data("type") !== "account"));
        }
      }
      r = Math.max(r + (l === 1 ? 0 : 90), l === 1 ? 110 : 0);
      let i = 0, ringNo = 0;
      while (i < items.length) {
        const cap = Math.max(6, Math.floor((TAU * r) / slot));
        const left = items.length - i, take = left <= cap * 1.15 ? left : cap;
        const ring = items.slice(i, i + take), rr = take < left || ringNo ? r : Math.max(r, (take * slot) / TAU);
        const k = ring.length + (gapTop && !ringNo ? 1 : 0);
        ring.forEach(([n], j) => {
          const t = (TAU * (j + (gapTop && !ringNo ? 1 : 0))) / k - Math.PI / 2 + (ringNo % 2 ? Math.PI / ring.length : 0);
          angle.set(n, t); pos.set(n, { x: c.x + rr * Math.cos(t), y: c.y + rr * Math.sin(t) });
        });
        r = rr; i += take; ringNo++;
        if (i < items.length) r += 54;
      }
    }
    return pos;
  }

  /* «Кольца»: в центре аккаунты, вокруг — их посты, снаружи — авторы.
     Радиусы считаются от числа узлов и ширины подписей, авторов много — несколько колец вперемешку. */
  function rings(cy, { view, labels, order }) {
    const pos = new Map();
    const accs = accountOrder(cy, order), authors = people(cy);
    const angle = new Map();
    const circMean = (as) => { let s = 0, c = 0; as.forEach((a) => { s += Math.sin(a); c += Math.cos(a); }); return Math.atan2(s, c); };
    let rInner;

    if (view === "full" && accs.length) {
      const groups = accs.map((a) => kids(a, "[type='post']").sort((p, q) => (p.data("ts") || "").localeCompare(q.data("ts") || "")));
      const GAP = 2, slots = groups.reduce((s, g) => s + g.length + GAP, 0) || 1;
      const R1 = Math.max(220, (slots * 32) / TAU);
      let k = 0;
      groups.forEach((g) => { k += GAP / 2; g.forEach((p) => { const t = (TAU * k) / slots; angle.set(p, t); pos.set(p, { x: R1 * Math.cos(t), y: R1 * Math.sin(t) }); k++; }); k += GAP / 2; });
      const accW = Math.max(...accs.map((a) => box(a, labels).w)) + 30;
      const R0 = accs.length === 1 ? 0 : Math.min(R1 - 110, Math.max(R1 * 0.5, (accs.length * accW) / TAU));
      accs.forEach((a, i) => {
        const g = groups[i], t = g.length ? circMean(g.map((p) => angle.get(p))) : (TAU * i) / accs.length;
        angle.set(a, t); pos.set(a, { x: R0 * Math.cos(t), y: R0 * Math.sin(t) });
      });
      rInner = R1;
    } else if (accs.length) {
      const accW = Math.max(...accs.map((a) => box(a, labels).w)) + 30;
      const R0 = accs.length === 1 ? 0 : Math.max(120, (accs.length * accW) / TAU);
      accs.forEach((a, i) => { const t = (TAU * i) / accs.length; angle.set(a, t); pos.set(a, { x: R0 * Math.cos(t), y: R0 * Math.sin(t) }); });
      rInner = R0;
    } else rInner = 0;

    const n = authors.length; if (!n) return pos;
    const sA = Math.max(60, Math.min(130, median(authors.map((u) => box(u, labels).w), 50) + 16));
    if (!accs.length) return replyRings(cy, sA);
    const list = authors.map((u) => {
      const ps = kids(u, "[type='post'],[type='account']").filter((x) => angle.has(x));
      return [u, ps.length ? circMean(ps.map((x) => angle.get(x))) : 0];
    }).sort((p, q) => p[1] - q[1]);
    const ringGap = 56, r0 = rInner ? rInner + 140 : Math.max(120, (n * sA) / TAU);
    let m = 1;
    const cap = (k) => Math.floor((TAU * (r0 + k * ringGap)) / sA);
    while ([...Array(m).keys()].reduce((s, k) => s + cap(k), 0) < n) m++;
    // общий поворот, чтобы авторы стояли напротив «своих» постов
    const phase = circMean(list.map(([, t], i) => t - (TAU * i) / n));
    list.forEach(([u], i) => {
      const t = (TAU * i) / n + phase, r = r0 + (i % m) * ringGap;
      pos.set(u, { x: r * Math.cos(t), y: r * Math.sin(t) });
    });
    return pos;
  }

  window.GraphLayouts = { separate, tree, rings, focus, box };
})();
