// Shared newspaper page segmentation: positioned lines -> articles.
// Used by the build (Node) and by the in-app importer (browser).
(function (root) {
  const PUNCT_END = /[.!?…]["”’')\]]?$/;

  function median(a) { if (!a.length) return 0; const s = [...a].sort((x, y) => x - y); return s[s.length >> 1]; }
  function words(t) { return t.split(/\s+/).filter(Boolean).length; }
  function inRect(l, r) { const cx = (l.x0 + l.x1) / 2, cy = (l.y0 + l.y1) / 2; return cx >= r[0] && cx <= r[2] && cy >= r[1] && cy <= r[3]; }
  function hov(a, b) { return Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0); }
  function vov(a, b) { return Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0); }

  function bodySize(lines) {
    const hist = {};
    for (const l of lines) { const k = Math.round(l.s * 2) / 2; hist[k] = (hist[k] || 0) + l.t.length * l.s * l.s; }
    const mode = +Object.entries(hist).sort((a, b) => b[1] - a[1])[0][0];
    const near = lines.filter(l => Math.abs(l.s - mode) < 0.2 * mode).map(l => l.s);
    return median(near) || mode;
  }

  function buildBlocks(lines, body) {
    lines = [...lines].sort((a, b) => a.y0 - b.y0 || a.x0 - b.x0);
    const blocks = [];
    for (const l of lines) {
      let best = null, bs = 1e9;
      for (let i = blocks.length - 1; i >= 0; i--) {
        const b = blocks[i];
        const last = b.lines[b.lines.length - 1];
        const sz = Math.max(l.s, last.s);
        const gap = l.y0 - last.y1;
        if (gap < -0.35 * sz || gap > 0.75 * Math.min(sz, 2.2 * body)) continue;
        if (Math.abs(l.s - b.s) > 0.24 * Math.max(b.s, l.s)) continue;
        const lw = l.x1 - l.x0, bw = b.x1 - b.x0;
        const ov = hov(l, b);
        if (ov < 0.55 * Math.min(lw, bw)) continue;
        if (b.lines.length > 1 && lw > 1.5 * bw) continue;
        if (b.lines.length > 1 && bw > 1.8 * lw && l.x0 > b.x0 + 2 * body && l.s < 1.3 * body) continue; // narrow line next to wide block
        const score = Math.abs(l.x0 - b.x0) + Math.abs(gap) * 0.5;
        if (score < bs) { bs = score; best = b; }
      }
      if (best) {
        best.lines.push(l);
        best.x0 = Math.min(best.x0, l.x0); best.x1 = Math.max(best.x1, l.x1); best.y1 = Math.max(best.y1, l.y1);
        best.s = median(best.lines.map(x => x.s));
      } else blocks.push({ lines: [l], x0: l.x0, y0: l.y0, x1: l.x1, y1: l.y1, s: l.s });
    }
    for (const b of blocks) {
      b.text = b.lines.map(l => l.t).join(' ');
      b.w = words(b.text);
      b.bold = b.lines.filter(l => l.b).length > b.lines.length / 2;
    }
    return blocks;
  }

  function classify(b, body, src) {
    const r = b.s / body;
    const alpha = b.text.replace(/[^A-Za-z]/g, '');
    const hlr = src === 'ocr' ? 1.5 : 1.42;
    if (alpha.length <= 2 && b.text.length <= 3 && r >= 1.8 && b.lines.length === 1) return 'cap';
    if (r >= hlr && alpha.length >= 3) return 'hl';
    if (r >= 1.13 && alpha.length >= 3 && (b.lines.length < 6 || r >= 1.35)) return 'deck';
    if (r < (src === 'ocr' ? 0.8 : 0.84)) return 'small';
    if (b.lines.length <= 2 && b.w <= 9 && !/[.,;]$/.test(b.text.trim()) && /^[A-Z“"‘']/.test(b.text) && (b.bold || src === 'ocr' && b.lines.length === 1)) return 'sub';
    return 'body';
  }

  function shingles(t, n) {
    const w = t.toLowerCase().replace(/[^a-z0-9 ]/g, ' ').split(/\s+/).filter(Boolean);
    const s = new Set(); for (let i = 0; i + n <= w.length; i++) s.add(w.slice(i, i + n).join(' ')); return s;
  }

  function owner(b, hls) {
    let best = null;
    const bw = b.x1 - b.x0;
    for (const h of hls) {
      if (h === b || h.dead) continue;
      if (h.y0 > b.y0 + 2) continue;
      if (hov(h, b) < 0.5 * bw) continue;
      if (!best || h.y1 > best.y1 || (h.y1 === best.y1 && h.y0 > best.y0)) best = h;
    }
    return best;
  }

  // Join text lines into paragraphs with de-hyphenation and drop-cap handling
  function makeParas(blocks, body, isWord) {
    const paras = [];
    let cur = null;
    const push = () => { if (cur && cur.t.trim()) paras.push(cur); cur = null; };
    const join = (a, b) => {
      if (!a) return b;
      const m = a.match(/([A-Za-z]+)[-­‐]$/);
      if (m && /^[a-z]/.test(b)) {
        const first = b.match(/^[a-z]+/)[0];
        const joined = m[1] + first;
        if (!isWord || isWord(joined.toLowerCase()) || !isWord(m[1].toLowerCase()) || !isWord(first)) return a.slice(0, -1) + b;
        return a + b;
      }
      if (/[­]$/.test(a)) return a.slice(0, -1) + b;
      return a + ' ' + b;
    };
    for (const b of blocks) {
      if (b.kind === 'sub') { push(); paras.push({ k: 'sub', t: b.text }); continue; }
      const L = b.lines;
      const bx0 = Math.min(median(L.map(l => l.x0)), ...L.filter(l => !l.capAdj).map(l => l.x0).concat([1e9]));
      const bx1 = L.length >= 3 ? median(L.map(l => l.x1)) : b.x1;
      const isSub = (l, i) => l.b && words(l.t) <= 8 && !/[.,;:]$/.test(l.t) && L.length > 2 && !(L[i + 1] && L[i + 1].b) && !b.bold;
      for (let i = 0; i < L.length; i++) {
        const l = L[i];
        let t = l.t;
        if (l.cap) t = l.cap + t;
        if (isSub(l, i) && (i === 0 || PUNCT_END.test(L[i - 1].t.trim()) || L[i - 1].x1 < bx1 - 1.6 * body)) { push(); paras.push({ k: 'sub', t }); continue; }
        const ind = l.x0 - bx0;
        const prev = i > 0 ? L[i - 1] : null;
        let newPara = false;
        if (i === 0) {
          if (!cur) newPara = true;
          else {
            const ended = PUNCT_END.test(cur.t.trim());
            if (ended && (ind > 0.4 * body || cur.lastShort)) newPara = true;
            if (l.cap) newPara = true;
          }
        } else {
          if (ind > 0.4 * body && ind < 2.6 * body && !l.capAdj) newPara = true;
          if (prev && prev.x1 < bx1 - 1.6 * body && PUNCT_END.test(prev.t.trim()) && !prev.capAdj) newPara = true;
        }
        if (newPara || !cur) { push(); cur = { k: 'p', t: '' }; }
        cur.t = join(cur.t, t);
        cur.lastShort = l.x1 < bx1 - 1.6 * body;
      }
    }
    push();
    for (const p of paras) { p.t = p.t.replace(/\s+/g, ' ').trim(); delete p.lastShort; }
    return paras;
  }

  function orderBlocks(bl) {
    if (bl.length <= 1) return bl;
    const narrow = median(bl.filter(b => b.kind === 'body').map(b => b.x1 - b.x0)) || median(bl.map(b => b.x1 - b.x0));
    // group into columns
    const cols = [];
    for (const b of [...bl].sort((a, c) => a.x0 - c.x0)) {
      const wide = (b.x1 - b.x0) > 1.7 * narrow;
      if (wide) { cols.push({ wide: true, x0: b.x0, x1: b.x1, items: [b] }); continue; }
      let c = cols.find(c => !c.wide && hov(c, b) > 0.5 * Math.min(c.x1 - c.x0, b.x1 - b.x0));
      if (!c) { c = { x0: b.x0, x1: b.x1, items: [] }; cols.push(c); }
      c.items.push(b); c.x0 = Math.min(c.x0, b.x0); c.x1 = Math.max(c.x1, b.x1);
    }
    const narrowCols = cols.filter(c => !c.wide).sort((a, b) => a.x0 - b.x0);
    narrowCols.forEach(c => c.items.sort((a, b) => a.y0 - b.y0));
    const wides = cols.filter(c => c.wide).map(c => c.items[0]).sort((a, b) => a.y0 - b.y0);
    // tiers split by wide blocks
    const out = [];
    let lastY = -1e9;
    const takeUntil = (y) => {
      for (const c of narrowCols) for (const b of c.items) if (!b.used && b.y0 < y) { out.push(b); b.used = true; }
    };
    for (const w of wides) { takeUntil(w.y0); out.push(w); w.used = true; lastY = w.y1; }
    takeUntil(1e9);
    bl.forEach(b => delete b.used);
    return out;
  }

  function segmentPage(pg, ov, isWord) {
    ov = ov || {};
    let lines = pg.lines.filter(l => l.t && l.t.trim() && (l.c === undefined || l.c > 25 || words(l.t) > 3));
    const ign = (ov.ignore || []).concat(...(ov.regions || []).map(r => r.exclude || []));
    if (ign.length) lines = lines.filter(l => !ign.some(r => inRect(l, r)));
    if (!lines.length) return { articles: [], body: 0 };
    const body = bodySize(lines);
    lines = lines.filter(l => l.s >= 0.55 * body);
    let blocks = buildBlocks(lines, body);
    blocks.forEach(b => b.kind = classify(b, body, pg.src));
    const rawBlocks = blocks.map(b => ({ x0: b.x0, y0: b.y0, x1: b.x1, y1: b.y1, s: b.s, kind: b.kind, n: b.lines.length, text: b.lines.map(l => l.t).join('\n') }));
    if (ov.demote) blocks.forEach(b => { if (b.kind === 'hl' && ov.demote.some(s => b.text.includes(s))) b.kind = 'body'; });
    if (ov.dropText) blocks = blocks.filter(b => !ov.dropText.some(s => b.text.includes(s)));
    // manual region groups: blocks inside region rects are forced together
    const regionOf = (b) => (ov.regions || []).findIndex(r => r.rects.some(rc => inRect(b, rc)));

    // drop caps: attach to the body block on their right
    for (const c of blocks.filter(b => b.kind === 'cap')) {
      const tgt = blocks.filter(b => (b.kind === 'body' || b.kind === 'deck') && vov(b, c) > 0 && b.x0 >= c.x0 - 2 && b.x0 - c.x1 < 3 * body)
        .sort((a, b) => Math.abs(a.y0 - c.y0) - Math.abs(b.y0 - c.y0))[0];
      if (tgt) {
        const first = tgt.lines.find(l => vov(l, c) > 0) || tgt.lines[0];
        first.cap = c.text.trim();
        tgt.lines.forEach(l => { if (l.y0 < c.y1 + 0.2 * body && l.x0 > c.x0) l.capAdj = true; });
        c.kind = 'gone';
      } else c.kind = 'body';
    }
    blocks = blocks.filter(b => b.kind !== 'gone');

    // mastheads / running heads at very top of page
    for (const b of blocks) if ((b.kind === 'hl' || b.kind === 'deck' || b.kind === 'small') && b.y1 < (ov.top || 0.075) * pg.h) b.kind = 'gone';
    blocks = blocks.filter(b => b.kind !== 'gone');
    // pull quotes: headline-sized text that repeats body text
    const bodyText = blocks.filter(b => b.kind === 'body').map(b => b.text).join(' ').replace(/-\s/g, '');
    const bodySh = shingles(bodyText, 3);
    for (const b of blocks) {
      if ((b.kind === 'hl' || b.kind === 'deck') && b.w >= 7) {
        const sh = shingles(b.text, 3); let hit = 0; sh.forEach(s => bodySh.has(s) && hit++);
        if (sh.size && hit / sh.size > 0.5) b.kind = 'pull';
      }
    }
    blocks = blocks.filter(b => b.kind !== 'pull');

    // manual regions: user/override-defined article areas
    const regionArts = [];
    (ov.regions || []).forEach((rg, ri) => {
      const inR = blocks.filter(b => !b.taken && rg.rects.some(rc => inRect(b, rc)));
      inR.forEach(b => b.taken = true);
      if (rg.subHeads) inR.forEach(b => { if (b.kind === 'hl' || (b.kind === 'deck' && b.w <= 14)) b.kind = 'sub'; });
      const hl = inR.filter(b => b.kind === 'hl').sort((a, b) => a.y0 - b.y0);
      const decks = inR.filter(b => b.kind === 'deck').sort((a, b) => a.y0 - b.y0);
      const smalls = inR.filter(b => b.kind === 'small');
      let bodyB = inR.filter(b => b.kind === 'body' || b.kind === 'sub' || (rg.keepDecks && b.kind === 'deck'));
      if (rg.smallBody) bodyB = bodyB.concat(smalls);
      const ordered = rg.seq ? rg.rects.flatMap(rc => orderBlocks(bodyB.filter(b => inRect(b, rc) && !b.seqd).map(b => (b.seqd = 1, b)))) : orderBlocks(bodyB);
      regionArts.push({ key: 'R' + ri, title: rg.title || hl.map(h => h.text).join(' '), deck: rg.deck !== undefined ? rg.deck : (rg.keepDecks ? '' : decks.map(b => b.text).join(' ')),
        byline: rg.byline || '', notes: rg.smallBody ? [] : smalls.filter(b => /[A-Za-z]{3,}/.test(b.text)).map(b => b.text),
        paras: makeParas(ordered, body, isWord), words: bodyB.reduce((t, b) => t + b.w, 0),
        bbox: { x0: Math.min(...rg.rects.map(r => r[0])), y0: Math.min(...rg.rects.map(r => r[1])), x1: Math.max(...rg.rects.map(r => r[2])), y1: Math.max(...rg.rects.map(r => r[3])) },
        rects: rg.rects, imgs: (rg.imgs || []).map(i => ({ x0: i[0], y0: i[1], x1: i[2], y1: i[3], cap: i[4] || '' })), order: rg.order, fixedImgs: !!rg.imgs });
    });
    blocks = blocks.filter(b => !b.taken);
    if (ov.autoOff) blocks = [];
    // stacked headline blocks -> merge (multi-line headlines with slight size variation)
    let hls = blocks.filter(b => b.kind === 'hl').sort((a, b) => a.y0 - b.y0);
    for (let i = 0; i < hls.length; i++) for (let j = i + 1; j < hls.length; j++) {
      const a = hls[i], b = hls[j];
      if (a.dead || b.dead) continue;
      if (b.y0 - a.y1 < 0.5 * a.s && hov(a, b) > 0.4 * Math.min(a.x1 - a.x0, b.x1 - b.x0)) {
        a.lines.push(...b.lines); a.text += ' ' + b.text; a.x0 = Math.min(a.x0, b.x0); a.x1 = Math.max(a.x1, b.x1); a.y1 = Math.max(a.y1, b.y1); b.dead = true; b.kind = 'gone';
      }
    }
    blocks = blocks.filter(b => b.kind !== 'gone');

    const content = () => blocks.filter(b => b.kind !== 'hl');
    let changed = true, iter = 0;
    while (changed && iter++ < 6) {
      changed = false;
      hls = blocks.filter(b => b.kind === 'hl' && !b.dead);
      for (const b of content()) {
        const ri = regionOf(b);
        if (ri >= 0) { b.own = 'R' + ri; continue; }
        const h = owner(b, hls); b.own = h ? h : null;
      }
      // adjacency for orphans
      for (let pass = 0; pass < 4; pass++) for (const b of content()) {
        if (b.own) continue;
        const nb = content().filter(a => a.own && a !== b && vov(a, b) > 0.25 * Math.min(a.y1 - a.y0, b.y1 - b.y0) && Math.abs(Math.max(a.x0, b.x0) - Math.min(a.x1, b.x1)) < 3 * body)
          .sort((a, c) => (a.x1 <= b.x0 ? 0 : 1) - (c.x1 <= b.x0 ? 0 : 1) || a.w - c.w)[0];
        if (nb) b.own = nb.own;
      }
      // dissolve weak headlines
      for (const h of hls) {
        const bw = content().filter(b => b.own === h && (b.kind === 'body' || b.kind === 'sub')).reduce((s, b) => s + b.w, 0);
        if (bw < (ov.minWords || 40)) { h.dead = true; h.kind = 'weak'; changed = true; }
      }
    }

    // groups
    const groups = new Map();
    const add = (key, b) => { if (!groups.has(key)) groups.set(key, []); groups.get(key).push(b); };
    for (const b of blocks) {
      if (b.kind === 'hl' && !b.dead) { const ri = regionOf(b); add(ri >= 0 ? 'R' + ri : b, b); }
      else if (b.kind === 'weak') continue;
      else if (b.own) add(b.own, b);
    }
    // orphan clusters with enough body text become untitled articles
    const orph = blocks.filter(b => !b.own && b.kind !== 'hl' && b.kind !== 'weak');
    for (const b of orph) {
      if (b.cl) continue;
      const cl = [b]; b.cl = true;
      for (let i = 0; i < cl.length; i++) for (const o of orph) if (!o.cl && (Math.abs(Math.max(o.x0, cl[i].x0) - Math.min(o.x1, cl[i].x1)) < 3 * body && vov(o, cl[i]) > 0 || hov(o, cl[i]) > 0.5 * Math.min(o.x1 - o.x0, cl[i].x1 - cl[i].x0) && Math.abs(o.y0 - cl[i].y1) < 3 * body)) { o.cl = true; cl.push(o); }
      if (cl.filter(x => x.kind === 'body').reduce((s, x) => s + x.w, 0) >= 120) groups.set('O' + groups.size, cl);
    }

    const imgs = (pg.imgs || []).filter(im => (im.x1 - im.x0) > 70 && (im.y1 - im.y0) > 55);
    const arts = [];
    for (const [key, bl] of groups) {
      const head = bl.filter(b => b.kind === 'hl').sort((a, b) => a.y0 - b.y0);
      const rest = bl.filter(b => b.kind !== 'hl');
      const bodyBl = rest.filter(b => b.kind === 'body' || b.kind === 'sub');
      const bw = bodyBl.reduce((s, b) => s + b.w, 0);
      if (bw < (ov.minWords || 40)) continue;
      const topBody = Math.min(...bodyBl.map(b => b.y0));
      const decks = rest.filter(b => b.kind === 'deck' && b.y0 <= topBody + 3 * body);
      const midDecks = rest.filter(b => b.kind === 'deck' && !decks.includes(b));
      midDecks.forEach(b => b.kind = b.w >= 8 ? 'pull' : 'sub');
      const smalls = rest.filter(b => b.kind === 'small');
      const all = bl;
      const box = { x0: Math.min(...all.map(b => b.x0)), y0: Math.min(...all.map(b => b.y0)), x1: Math.max(...all.map(b => b.x1)), y1: Math.max(...all.map(b => b.y1)) };
      const byl = smalls.filter(b => b.w <= 12 && b.y0 < topBody + 0.25 * (box.y1 - topBody));
      const notes = smalls.filter(b => !byl.includes(b));
      let useBody = [...bodyBl, ...midDecks.filter(b => b.kind === 'sub')];
      const smallW = notes.reduce((t, b) => t + b.w, 0);
      let notesFinal = notes;
      if (smallW > 2 * bw) { useBody = useBody.concat(notes); notesFinal = []; }
      const ordered = orderBlocks(useBody);
      const paras = makeParas(ordered, body, isWord);
      let title = head.map(h => h.text).join(' ').replace(/\s+/g, ' ').trim();
      if (!title) {
        const sub = paras.find(p => p.k === 'sub');
        title = sub ? sub.t : (paras[0] ? paras[0].t.split(' ').slice(0, 8).join(' ') + '…' : 'Untitled');
      }
      arts.push({
        key: typeof key === 'string' ? key : null,
        title,
        deck: decks.sort((a, b) => a.y0 - b.y0).map(b => b.text).join(' '),
        byline: byl.map(b => b.text).join(' · '),
        notes: notesFinal.filter(b => /[A-Za-z]{3,}/.test(b.text) && b.w >= 2).sort((a, b) => a.y0 - b.y0).map(b => ({ t: b.text, x0: b.x0, y0: b.y0, x1: b.x1, y1: b.y1 })),
        paras, words: bw, bbox: box,
        rects: all.map(b => [b.x0, b.y0, b.x1, b.y1]),
        heads: head,
        imgs: []
      });
    }
    arts.push(...regionArts);
    // images -> article: headline above (closest) else headline just below, else containing bbox
    for (const im of imgs) {
      let best = null, bd = 1e9;
      for (const a of arts) {
        if (a.fixedImgs) continue;
        const b = a.bbox;
        const ovx = hov(im, b) / (im.x1 - im.x0);
        if (ovx < 0.5) continue;
        let d;
        if (im.y0 >= b.y0 - 2 && im.y1 <= b.y1 + 2) d = 0;
        else if (im.y1 < b.y0) d = (b.y0 - im.y1) * 1.5;
        else d = im.y0 - b.y1;
        if (d < 0) d = 0;
        if (d < bd) { bd = d; best = a; }
      }
      if (best && bd < 80) {
        // caption: notes just below the image
        const capI = best.notes.findIndex(n => n.y0 >= im.y1 - 4 && n.y0 - im.y1 < 30 && hov(n, im) > 0.3 * (n.x1 - n.x0));
        let cap = '';
        if (capI >= 0) { cap = best.notes[capI].t; best.notes.splice(capI, 1); }
        best.imgs.push({ ...im, cap });
      }
    }
    for (const a of arts) {
      a.notes = a.notes.map(n => n.t);
      delete a.heads; delete a.fixedImgs;
    }
    arts.sort((a, b) => (a.order ?? 50) - (b.order ?? 50) || b.words - a.words);
    return { articles: arts, body, blocks: rawBlocks };
  }

  const api = { segmentPage, buildBlocks, bodySize };
  if (typeof module !== 'undefined') module.exports = api; else root.Segment = api;
})(this);
