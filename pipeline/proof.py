"""Proofreading + export for Lekh editions (used by lekh.py)."""
import json, re, glob, collections, math, os, subprocess
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
V = set(); F = collections.Counter(); FIXMAP = {}
SHORT = set('a an the of to in is was and for on at by as it he his be or are we its has had not but our that this with from'.split())
HERE = os.path.dirname(os.path.abspath(__file__))


def load(work):
    global V, F, FIXMAP
    V.clear(); V.update(open(os.path.join(work, 'vocab.txt')).read().split('\n'))
    F.clear(); F.update(json.load(open(os.path.join(work, 'freq.json'))))
    FIXMAP.clear(); FIXMAP.update(json.load(open(os.path.join(HERE, 'fixmap.json'))))


def isw(w):
    w = w.lower()
    if w in V: return True
    for a, b in ((r"is(e|es|ed|ing|ation|ations|er|ers)$", r"iz\1"), (r"our(s|ed|ing|ite|ites|able|er)?$", r"or\1"), (r"yse(s|d)?$", r"yze\1"), (r"tre(s)?$", r"ter\1"), (r"ogue(s)?$", r"og\1"), (r"lled$", "led"), (r"lling$", "ling"), (r"ence$", "ense")):
        if re.search(a, w) and re.sub(a, b, w) in V: return True
    return False


def freq(w): return F.get(w.lower(), 0)


def split_merged(tok):
    core = re.match(r"^([^A-Za-z]*)([A-Za-z]+)(.*)$", tok)
    if not core: return tok
    head, w, tail = core.groups()
    r = _split(w)
    return head + r + tail if r else tok


def _split(w):
    tail = ''
    tok = None
    if len(w) >= 4 and w[0].isupper() and w[1:].islower() and not isw(w.lower()):
        r = _split(w.lower())
        return (r[0].upper() + r[1:]) if r else None
    if len(w) < 3 or isw(w) or not w.islower(): return None
    best = None
    for i in range(1, len(w)):
        a, b = w[:i], w[i:]
        if (isw(a) and isw(b)) and (len(a) > 1 or a in ('a',)) and (len(b) > 1 or b == 'a'):
            if (a in SHORT or freq(a) >= 3) and (b in SHORT or freq(b) >= 2):
                sc = math.log(1 + freq(a)) + math.log(1 + freq(b))
                if best is None or sc > best[0]: best = (sc, a + ' ' + b)
    if best: return best[1]
    if len(w) >= 6:
        seg = dpseg(w)
        if seg: return ' '.join(seg)
    return None


def dpseg(w):
    n = len(w); best = [None] * (n + 1); best[0] = (0, [])
    for i in range(1, n + 1):
        for j in range(max(0, i - 18), i):
            if best[j] is None: continue
            part = w[j:i]
            if not isw(part): continue
            if len(part) == 1 and part not in ('a',): continue
            if part not in SHORT and freq(part) < 1 and len(part) < 5: continue
            c = best[j][0] + 1
            if best[i] is None or c < best[i][0]: best[i] = (c, best[j][1] + [part])
    return best[n][1] if best[n] and len(best[n][1]) <= 5 else None


def dehyph(t):
    def j(m):
        a, b = m.group(1), m.group(2)
        if isw(a + b) or not (isw(a) and isw(b)): return a + b
        return a + '-' + b
    return re.sub(r"\b([A-Za-z]+)- ([a-z]+)\b", j, t)


def clean(t, ocr):
    t = re.sub(r"\(cid:\d+\)", "", t)
    t = t.replace('­', '').replace('ﬁ', 'fi').replace('ﬂ', 'fl')
    t = re.sub(r"\s+", " ", t).strip()
    t = dehyph(t)
    if ocr:
        t = re.sub(r"(?<=[a-z]{2})([.,;:])(?=[A-Z]|[a-z]{2})", r"\1 ", t)
        t = re.sub(r"\b(a|by|of|to|in|if|with|for|as|and|on|at)(?=[A-Z][A-Za-z.])", r"\1 ", t)
        t = re.sub(r"\ba(?=\d)", "a ", t)
        t = re.sub(r"(?<=\s)[|](?=\s)", "I", t)
        t = re.sub(r"^\|\s", "I ", t)
        t = re.sub(r"\s[~«»<>_]+(?=\s)", "", t)
        t = re.sub(r"\bAl(?=[\s,.\-’'s])", "AI", t)
        t = ' '.join(split_merged(x) for x in t.split(' '))
        ws = t.split(' '); out = []
        i = 0
        while i < len(ws):
            a = ws[i]
            if i + 2 < len(ws):
                m3 = [re.fullmatch(r"[a-z]+", x) for x in ws[i:i + 3]]
                j3 = ''.join(ws[i:i + 3])
                if all(m3) and isw(j3) and len(j3) > 5 and sum(not isw(x) for x in ws[i:i + 3]) >= 1:
                    out.append(j3); i += 3; continue
            if i + 1 < len(ws):
                b = ws[i + 1]
                ma = re.fullmatch(r"([^A-Za-z]*)([a-z]+)", a); mb = re.fullmatch(r"([a-z]+)([^A-Za-z]*)", b)
                jw = (ma.group(2) + mb.group(1)) if ma and mb else ''
                if ma and mb and isw(jw) and len(jw) > 3 and (not isw(ma.group(2)) or not isw(mb.group(1)) or (len(ma.group(2)) <= 3 and ma.group(2) not in SHORT and freq(ma.group(2)) < 5)):
                    out.append(a + b); i += 2; continue
            out.append(a); i += 1
        t = ' '.join(out)
        t = re.sub(r"(\w) (s?n[’']t)\b", r"\1\2", t)
        t = re.sub(r"\b([A-Z]{2,})([a-z]{4,})\b", lambda m: m.group(1) + ' ' + m.group(2) if m.group(2) in V else m.group(0), t)
        t = re.sub(r"(\d) (\d{3})\b", r"\1,\2", t) if False else t
        t = re.sub(r"\s+([,.;:!?])", r"\1", t)
        t = re.sub(r"“\s+", "“", t)
        t = re.sub(r"\s+”", "”", t)
    for a, b in FIXMAP.items():
        t = re.sub(r"(?<![A-Za-z])" + re.escape(a) + r"(?![A-Za-z])", b, t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def fix_dropcap(t):
    t = re.sub(r"^(?:[1Il|~\[\]\(\)_\-—'\"\.,:;]+\s*)+(?=[A-Za-z“‘])", "", t)
    m = re.match(r"^([A-Za-z]+)(.*)$", t, re.S)
    if not m: return t
    w, rest = m.groups()
    lw = w.lower()
    frag = lw in ('hen', 'or', 'his', 'he', 'hat', 'here', 'ata', 'orth', 'mericas', 'mericans', 'ndian', 'ndia', 'ndiaand', 'ndias')
    if w[0].islower() or (w.isupper() and len(w) > 1 and (not isw(lw) or frag)):
        cands = []
        for L in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
            cw = (L.lower() + lw)
            if cw in V: cands.append((freq(cw), L))
        FR = {'hen': 'W', 'orth': 'N', 'or': 'F', 'his': 'T', 'he': 'T', 'hat': 'T', 'ata': 'D', 'mericas': 'A', 'mericans': 'A', 'here': 'T', 'ndian': 'I', 'ndia': 'I', 'ndiaand': 'I', 'ndias': 'I'}
        if w.isupper() and frag:
            return FR[lw] + w + rest
        if w[0].islower() and isw(lw) and lw not in ('he', 'his', 'n', 'ndia', 'hen', 'here', 'hey', 'his', 'ow', 'ut'):
            # plausible lowercase start (continuation) — only fix if a capitalised form is far more common
            if not cands or max(cands)[0] < 5 * freq(lw): return t
        if cands:
            L = max(cands)[1]
            nw = (L + w) if not w.isupper() else (L + w)
            return nw + rest
    return t


def titlefix(t):
    t = re.sub(r"\(cid:\d+\)", "", t).strip()
    if t.isupper() and len(t) > 12:
        small = {'a', 'an', 'the', 'of', 'to', 'in', 'for', 'on', 'at', 'by', 'as', 'and', 'or', 'over'}
        ws = t.lower().split()
        t = ' '.join(w if (i and w in small) else w[:1].upper() + w[1:] for i, w in enumerate(ws))
    return t


def move_bylines(a):
    by = [a['byline']] if a['byline'] else []
    ps = a['paras']
    k = 0
    while k < len(ps) and k < 4:
        t = ps[k]['t']
        nw = len(t.split())
        caps = sum(1 for x in t.split() if x[:1].isupper() or x in ('&', '·', 'and', 'of')) / max(1, nw)
        if nw <= 8 and caps >= 0.6 and not re.search(r"[.!?”\"]$", t) and not t.startswith(('“', '"')):
            by.append(t); k += 1; continue
        m = re.match(r"^((?:[A-Z][\w.&’'\- ]{2,60}?)\s(?:New Delhi|Mumbai|Bengaluru|Chennai|Kolkata|Singapore/Hong Kong|Singapore|London|Washington|Hong Kong),\s(?:December|November)\s?\d{1,2})\s+(.*)$", t)
        if m and k == 0:
            by.append(m.group(1)); ps[k]['t'] = m.group(2)
        break
    a['paras'] = ps[k:]
    seen = []
    by = [re.sub(r"\s*(?:(?:New Delhi|Mumbai|Bengaluru|Chennai|Kolkata|Singapore/Hong Kong|Singapore|London|Washington|Hong Kong),?\s*)?(?:December|November)\s*\d{1,2}", "", b) for b in by]
    by = [re.sub(r"T\s?IMES\s?N\s?EWS\s?N\s?ETWORK", "Times News Network", b) for b in by]
    by = [b for b in by if b and not b[:1].islower() and 'cid:' not in b and not re.search(r"\d", b)]
    for b in by:
        b = b.strip(' ·')
        if b and len(b) < 120 and not any(b in s or s in b for s in seen): seen.append(b)
    a['byline'] = ' · '.join(seen)



DROP_TITLES = ['crossword', 'sudoku', 'quiz', 'forecast', 'the gist', 'news in numbers', 'horoscope', 'calvin & hobbes',
               'printed and published', 'thought for the day', 'word of the day', 'solution:', 'across', 'pictalk', 'speaking tree']
MASTHEAD = r"^(?:OPINION|OPED|OP-ED|EDITORIAL|EDITORIALS|PERSPECTIVE|ANALYSIS|VIEWS|EXPLAINED|EXPLAINER|THE EDIT PAGE|THINK)\b\s*(?:\d+\s*)?"


def spaced_fix(t):
    # "c u r a t o r" / "o k y o m u s t n ’ t" -> joined, then word-split
    if re.search(r"(?:\b\S\s){4,}\S\b", t):
        def fix(m):
            joined = m.group(0).replace(' ', '')
            seg = dpseg(joined.lower())
            return ' '.join(seg) if seg else joined
        t = re.sub(r"(?:\b\S\s){4,}\S\b", fix, t)
    return t


def _wordlike(tok):
    core = re.sub(r"^[^A-Za-z0-9₹$]+|[^A-Za-z0-9%]+$", "", tok)
    if not core: return False
    if re.fullmatch(r"[0-9₹$][0-9.,%]*", core): return True
    parts = [re.sub(r"[’'].*$", "", x) for x in re.split(r"[-–—/]", core) if x]
    if parts and all(isw(x) or re.fullmatch(r"\d+", x) for x in parts): return True
    base = parts[0] if parts else core
    if base.isupper() and 2 <= len(base) <= 6: return True            # acronyms: RBI, NBFCs, AI
    return bool(re.fullmatch(r"[A-Z][a-z]{2,}", base))               # proper names


def clean_title(t, ocr):
    t = spaced_fix(re.sub(r"\s+", " ", t).strip())
    t = re.sub(MASTHEAD, "", t).strip()
    if ocr:
        t = clean(t, True)
        toks = t.split()
        while toks and not _wordlike(toks[0]): toks.pop(0)
        while toks and (not _wordlike(toks[-1]) or (len(toks[-1]) == 1 and toks[-1] not in 'aAI')): toks.pop()
        # drop masthead words fused in front ("THAROORTHINK", "EXPERTS EXPLAIN", "Opinion")
        while toks and re.fullmatch(r"(?i)opinion|editorial|explained|experts|explain|oped|views|edit|page", toks[0]) and len(toks) > 2: toks.pop(0)
        t = ' '.join(toks)
    t = titlefix(t)
    return t.strip(' -—·|;:,')


def process(info):
    """Read seg/pNN.json for processed pages -> cleaned article list."""
    out = []
    for p in sorted(info):
        if info[p]['state'] != 'done': continue
        d = json.load(open(f'seg/p{p:02d}.json'))
        page_ocr = info[p]['src'] == 'scan'
        for k, a in enumerate(d['articles']):
            a['page'] = p
            isai = bool(a.get('ai'))
            ocr = page_ocr and not isai
            title = clean_title(a.get('title', ''), ocr)
            if not title or title[:1].islower() or title.endswith('…') or any(s in title.lower() for s in DROP_TITLES): continue
            if len(title) > 140: title = title[:140].rsplit(' ', 1)[0] + '…'
            a['title'] = title
            a['deck'] = clean(spaced_fix(a.get('deck', '')), ocr)
            a['byline'] = re.sub(r"\(cid:\d+\)", "", a.get('byline', '')).strip(' ·')
            if re.fullmatch(r"[\W\d_ ·]*|AFP|AP|PTI|th|Reuters", a['byline'] or ''): a['byline'] = ''
            if not isai: move_bylines(a)
            paras = []
            for i, pr in enumerate(a['paras']):
                t = clean(pr['t'], ocr)
                if i == 0 and pr['k'] == 'p' and not isai: t = fix_dropcap(t)
                if pr['k'] == 'sub': t = re.sub(r"^[eo•·®©]\s+(?=[A-Z])", "", t)
                t = re.sub(r"^(?:\S+\s?@\S+\s*)+", "", t)
                if re.fullmatch(r"From P \d+", t.strip()): continue
                if i == 0 and t.startswith('is ') and len(t.split()) < 45:
                    a.setdefault('notes', []).append('The writer ' + t); continue
                t = re.sub(r"\s*FULL (?:REPORT|VERSION) ON\s*\S*", "", t, flags=re.I)
                if not t or not re.search(r"[A-Za-z]{2,}", t): continue
                paras.append({'k': pr['k'] if (isai or len(t.split()) <= 14) else 'p', 't': t})
            a['paras'] = paras
            a['notes'] = [clean(n, ocr) for n in a.get('notes', []) if n and len(n.split()) >= 4][:6]
            a['words'] = sum(len(pr['t'].split()) for pr in paras if pr['k'] == 'p')
            if a['words'] < 100: continue
            a['paper'] = info[p]['paper']; a['region'] = info[p]['region']; a['src'] = 'scan' if page_ocr else 'text'
            a['id'] = f"p{p}-{k}"
            out.append(a)
    out = [a for a in _merge_continuations(out) if a.get('ai') or _quality(a)]
    for a in out:
        if not a.get('ai') and _wordiness(a['title']) < 0.6:   # unreadable headline: fall back to the deck or opening words
            a['title'] = (a['deck'] if a['deck'] and _wordiness(a['deck']) >= 0.75 and len(a['deck']) < 140 else
                          ' '.join(a['paras'][0]['t'].split()[:10]).rstrip(',;:') + '…')
    out.sort(key=lambda a: (a['page'], a.get('order') if a.get('order') is not None else 50, -a['words']))
    return out


def _wordiness(t):
    ws = re.findall(r"[A-Za-z’']+", t or '')
    if not ws: return 0
    ok = sum(1 for w in ws if isw(re.sub(r"[’'].*$", '', w)) or (w[:1].isupper() and len(w) > 2))
    return ok / len(ws)


def _quality(a):
    txt = ' '.join(p['t'] for p in a['paras'])
    ws = re.findall(r"[A-Za-z]+", txt)
    if len(ws) < 80: return False
    good = sum(1 for w in ws if isw(w) or w[:1].isupper())
    return good / len(ws) >= 0.8


def _merge_continuations(arts):
    # An "article" that starts mid-sentence (lower-case opening) under a pull quote or a stray
    # headline is the rest of a neighbouring article: append it to the article above/left of it.
    out = []
    for a in sorted(arts, key=lambda a: (a['page'], a['bbox']['y0'])):
        first = a['paras'][0]['t'] if a['paras'] else ''
        cont = bool(re.match(r"^[a-z]", first))
        tw = len(a['title'].split())
        quoteish = a['title'].rstrip().endswith(('.', '?', '”', '"')) and tw >= 7 and a['src'] == 'scan'
        host = None
        if not a.get('ai') and ((cont and a['words'] < 350) or (quoteish and a['words'] < 450)):
            b = a['bbox']
            cands = [o for o in out if o['page'] == a['page'] and o['bbox']['y0'] <= b['y0'] + 5 and b['y0'] - o['bbox']['y1'] < 120 and
                     min(o['bbox']['x1'], b['x1']) - max(o['bbox']['x0'], b['x0']) > -20]
            if cands:
                host = max(cands, key=lambda o: (min(o['bbox']['x1'], b['x1']) - max(o['bbox']['x0'], b['x0'])) - 0.2 * (b['y0'] - o['bbox']['y1']))
        if host is not None:
            host['paras'] += a['paras']; host['words'] += a['words']; host.setdefault('imgs', []).extend(a.get('imgs', []))
            for k in ('x0', 'y0'): host['bbox'][k] = min(host['bbox'][k], a['bbox'][k])
            for k in ('x1', 'y1'): host['bbox'][k] = max(host['bbox'][k], a['bbox'][k])
        else:
            out.append(a)
    return out


def _render_color(pdf, p):
    fn = f'rc/p{p:02d}.jpg'
    if not os.path.exists(fn):
        os.makedirs('rc', exist_ok=True)
        subprocess.run(['pdftoppm', '-f', str(p), '-l', str(p), '-r', '150', '-jpeg', '-jpegopt', 'quality=85', '-singlefile', pdf, fn[:-4]], check=True)
    return fn


def export(arts, info, pdf, outdir, eid, title, date, status):
    os.makedirs(os.path.join(outdir, 'img', 'art'), exist_ok=True)
    os.makedirs(os.path.join(outdir, 'img', 'pages'), exist_ok=True)
    os.makedirs(os.path.join(outdir, 'lens'), exist_ok=True)
    K = 150 / 72; pages_meta = []
    for p in sorted(info):
        st_ = info[p]['state']
        meta = {'p': p, 'w': info[p]['w'], 'h': info[p]['h'], 'paper': info[p]['paper'], 'src': info[p]['src'], 'pending': st_ == 'pending'}
        if st_ in ('done', 'skipped', 'failed'):
            pj = os.path.join(outdir, 'img', 'pages', f'p{p:02d}.jpg')
            if not os.path.exists(pj):
                im = Image.open(_render_color(pdf, p)).convert('RGB')
                W = 1300
                if im.width > W: im = im.resize((W, int(im.height * W / im.width)), Image.LANCZOS)
                im.save(pj, quality=55, optimize=True, progressive=True)
            lj = os.path.join(outdir, 'lens', f'p{p:02d}.json')
            d = json.load(open(f'lines/p{p:02d}.json'))
            ocr = info[p]['src'] == 'scan'
            L = []
            for l in d['lines']:
                t = l['t'].strip()
                if not t or (ocr and l.get('c', 100) < 35): continue
                t = clean(t, True) if ocr else re.sub(r"\(cid:\d+\)", "", t)
                L.append([round(l['x0'], 1), round(l['y0'], 1), round(l['x1'], 1), round(l['y1'], 1), t])
            L.sort(key=lambda r: (round(r[0] / (d['w'] / 14)), r[1]))
            with open(lj, 'w') as f: json.dump({'w': d['w'], 'h': d['h'], 'lines': L}, f, ensure_ascii=False, separators=(',', ':'))
        pages_meta.append(meta)
    for a in arts:
        imgs = []
        for i, g in enumerate(a.get('imgs', [])):
            fn = f"img/art/{a['id']}_{i}.jpg"; full = os.path.join(outdir, fn)
            if not os.path.exists(full):
                im = Image.open(_render_color(pdf, a['page']))
                box = [max(0, int(g['x0'] * K)), max(0, int(g['y0'] * K)), min(im.width, int(g['x1'] * K)), min(im.height, int(g['y1'] * K))]
                if box[2] - box[0] < 60 or box[3] - box[1] < 60: continue
                c = im.crop(box).convert('RGB')
                ex = c.convert('L').getextrema()
                if ex[1] - ex[0] < 40: continue
                if c.width > 1100: c = c.resize((1100, int(c.height * 1100 / c.width)), Image.LANCZOS)
                c.save(full, quality=78, optimize=True)
            try:
                w, h = Image.open(full).size
            except Exception:
                continue
            imgs.append({'src': fn, 'cap': clean(g.get('cap', ''), False), 'w': w, 'h': h, 'y': g['y0']})
        a['images'] = imgs
        a.pop('imgs', None)
        a['bbox'] = {k: round(v, 1) for k, v in a['bbox'].items()}
        for k in ('rects', 'key', 'order'): a.pop(k, None)
    ed = {'id': eid, 'title': title, 'date': date, 'status': status, 'pages': pages_meta, 'articles': arts}
    with open(os.path.join(outdir, 'edition.json'), 'w') as f: json.dump(ed, f, ensure_ascii=False, separators=(',', ':'))
