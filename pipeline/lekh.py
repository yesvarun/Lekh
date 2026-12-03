#!/usr/bin/env python3
"""Lekh daily pipeline: editorial-compilation PDF -> clean, proofread articles.

Fully automatic. Text pages are read from the PDF's own text layer; scanned pages are
rendered at 300 dpi, OCR'd page-wide, segmented into articles, then every article is
re-OCR'd column by column (drop caps masked) and the better reading is kept.
The edition is published in stages: text pages first, then scanned pages as they finish.

Usage: python pipeline/lekh.py --pdf in.pdf --id 2026-12-04 --data ../data/editions [--publish "cmd"]
"""
import argparse, bisect, collections, csv, glob, json, math, os, re, shutil, statistics as st, subprocess, sys, time
import cv2, numpy as np, pdfplumber, pytesseract
from PIL import Image
from pypdf import PdfReader

Image.MAX_IMAGE_PIXELS = None
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
S = 300 / 72  # px per pt at 300 dpi
log = lambda *a: print('[lekh]', *a, flush=True)

PAPERS = [  # (pattern, display name, region)
    (r'\bthe\s*hindu\s*business\s*line\b|\bbusinessline\b|\bbl\s*[·.•]\s*think\b|think\s*[·.•]\s*bl', 'BusinessLine', 'India'),
    (r'\bthe\s*hindu\b', 'The Hindu', 'India'),
    (r'indian\s*express|ramnath\s*goenka|indianexpress\.com', 'The Indian Express', 'India'),
    (r'business\s*standard', 'Business Standard', 'India'),
    (r'\bmint\b|livemint', 'Mint', 'India'),
    (r'economic\s*times|the\s*edit\s*page', 'The Economic Times', 'India'),
    (r'financial\s*express|financialexpress', 'Financial Express', 'India'),
    (r'times\s*of\s*india|timesofindia|times\s*business|\bTNN\b', 'The Times of India', 'India'),
    (r'hindustan\s*times', 'Hindustan Times', 'India'),
    (r'statesman', 'The Statesman', 'India'),
    (r'\btribune\b', 'The Tribune', 'India'),
    (r'pioneer', 'The Pioneer', 'India'),
    (r'deccan\s*herald', 'Deccan Herald', 'India'),
    (r'new\s*indian\s*express', 'The New Indian Express', 'India'),
    (r'financial\s*times|\bFT\s*view|ft\.com', 'Financial Times', 'International'),
    (r'guardian', 'The Guardian', 'International'),
    (r'new\s*york\s*times|nytimes', 'The New York Times', 'International'),
    (r'wall\s*street\s*journal|wsj', 'The Wall Street Journal', 'International'),
    (r'observer', 'Oman Daily Observer', 'International'),
    (r'washington\s*post', 'The Washington Post', 'International'),
    (r'economist', 'The Economist', 'International'),
    (r'dawn\b', 'Dawn', 'International'),
]
DROP_TITLES = ['crossword', 'sudoku', 'quiz', 'forecast', 'the gist', 'news in numbers', 'horoscope', 'weather',
               'calvin & hobbes', 'cartoon', 'printed and published', 'subscribe', 'letters to the editor e-mail']


# ---------------------------------------------------------------- helpers
def jdump(o, p):
    os.makedirs(os.path.dirname(p) or '.', exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f: json.dump(o, f, ensure_ascii=False, separators=(',', ':'))


def jload(p, d=None):
    try:
        with open(p, encoding='utf-8') as f: return json.load(f)
    except Exception:
        return d


# ---------------------------------------------------------------- text pages
def is_bold(fn):
    f = (fn or '').lower(); return any(k in f for k in ['bold', 'black', 'heavy', 'semibold', 'demi'])


def mklines(words):
    words = sorted(words, key=lambda w: (round(w['bottom']), w['x0']))
    rows = []
    for w in words:
        for r in rows[-40:]:
            if abs(r['bottom'] - w['bottom']) <= max(1.2, 0.25 * w['size']) and abs(r['size'] - w['size']) < 0.35 * max(r['size'], w['size']):
                r['ws'].append(w); break
        else:
            rows.append({'bottom': w['bottom'], 'size': w['size'], 'ws': [w]})
    rows.sort(key=lambda r: r['bottom'])
    ys = [r['bottom'] for r in rows]

    def covered(xm, y, size, self_r):
        lo = bisect.bisect_left(ys, y - 2.6 * size); hi = bisect.bisect_right(ys, y + 2.6 * size)
        for k in range(lo, hi):
            r = rows[k]
            if r is self_r or abs(r['size'] - size) > 0.3 * size: continue
            for w in r['ws']:
                if w['x0'] - 0.5 <= xm <= w['x1'] + 0.5: return True
        return False
    out = []
    for r in rows:
        ws = sorted(r['ws'], key=lambda w: w['x0']); cur = [ws[0]]
        for w in ws[1:]:
            gap = w['x0'] - cur[-1]['x1']; sz = w['size']; split = False
            if gap < -2: split = True
            elif gap > (2.2 * sz if sz <= 16 else max(0.9 * sz, 12)): split = True
            elif gap > 0.45 * sz and not covered((w['x0'] + cur[-1]['x1']) / 2, r['bottom'], sz, r): split = True
            if split: out.append(cur); cur = [w]
            else: cur.append(w)
        out.append(cur)
    L = []
    for ws in out:
        sz = st.median([w['size'] for w in ws])
        L.append({'t': ' '.join(w['text'] for w in ws), 'x0': round(min(w['x0'] for w in ws), 1), 'y0': round(min(w['top'] for w in ws), 1),
                  'x1': round(max(w['x1'] for w in ws), 1), 'y1': round(max(w['bottom'] for w in ws), 1), 's': round(sz, 1),
                  'b': int(sum(is_bold(w['fontname']) * len(w['text']) for w in ws) > 0.5 * sum(len(w['text']) for w in ws))})
    return L


def extract_text_page(pg, p):
    ws = pg.extract_words(extra_attrs=['size', 'fontname', 'upright'], x_tolerance=1.2, y_tolerance=2)
    ws = [w for w in ws if w['upright'] and w['text'].strip() and '(cid:' not in w['text']]
    L = mklines(ws) if ws else []
    area = float(pg.width) * float(pg.height)
    imgs = [{'x0': round(i['x0'], 1), 'y0': round(i['top'], 1), 'x1': round(i['x1'], 1), 'y1': round(i['bottom'], 1)}
            for i in pg.images if (i['x1'] - i['x0']) * (i['bottom'] - i['top']) < 0.5 * area]
    return {'page': p, 'w': float(pg.width), 'h': float(pg.height), 'src': 'text', 'lines': L, 'imgs': imgs}


# ---------------------------------------------------------------- OCR
def render(pdf, p, dpi, gray=True, out=None):
    out = out or f'r{dpi}/p{p:02d}'
    os.makedirs(os.path.dirname(out), exist_ok=True)
    args = ['pdftoppm', '-f', str(p), '-l', str(p), '-r', str(dpi), '-singlefile']
    args += ['-gray', '-png'] if gray else ['-jpeg', '-jpegopt', 'quality=85']
    subprocess.run(args + [pdf, out], check=True)
    return out + ('.png' if gray else '.jpg')


def tsv_lines(img_path_or_arr, ox=0, oy=0, psm=3):
    d = pytesseract.image_to_data(img_path_or_arr, lang='eng', config=f'--oem 1 --psm {psm}', output_type=pytesseract.Output.DICT)
    Lm = collections.OrderedDict()
    for i, t in enumerate(d['text']):
        if not t.strip(): continue
        k = (d['block_num'][i], d['par_num'][i], d['line_num'][i])
        Lm.setdefault(k, []).append(dict(t=t, x0=d['left'][i], y0=d['top'][i], x1=d['left'][i] + d['width'][i], y1=d['top'][i] + d['height'][i], c=float(d['conf'][i])))
    out = []
    for ws in Lm.values():
        ws.sort(key=lambda w: w['x0'])
        lh = max(w['y1'] for w in ws) - min(w['y0'] for w in ws)
        groups = [[ws[0]]]
        for w in ws[1:]:
            if psm == 3 and w['x0'] - groups[-1][-1]['x1'] > max(0.9 * lh, 20): groups.append([w])
            else: groups[-1].append(w)
        for g in groups:
            y0 = min(w['y0'] for w in g); y1 = max(w['y1'] for w in g)
            out.append(dict(t=' '.join(w['t'] for w in g), x0=round((min(w['x0'] for w in g) + ox) / S, 1), y0=round((y0 + oy) / S, 1),
                            x1=round((max(w['x1'] for w in g) + ox) / S, 1), y1=round((y1 + oy) / S, 1), s=round((y1 - y0) / S, 1), b=0,
                            c=round(st.mean(w['c'] for w in g))))
    return out


def detect_photos(g):
    """Photo/illustration regions on a 300-dpi grayscale page (continuous-tone areas). Returns boxes in pt."""
    sm = cv2.resize(g, (g.shape[1] // 4, g.shape[0] // 4), interpolation=cv2.INTER_AREA)
    mid = ((sm > 35) & (sm < 225)).astype(np.uint8)
    dens = cv2.blur(mid.astype(np.float32), (9, 9))
    m = (dens > 0.45).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, stt, _ = cv2.connectedComponentsWithStats(m, 8)
    out = []
    k = 4 / S
    for i in range(1, n):
        x, y, w, h, a = stt[i]
        if w * k < 70 or h * k < 55 or a < 0.5 * w * h: continue
        if w > 0.95 * sm.shape[1] and h > 0.9 * sm.shape[0]: continue
        out.append({'x0': round(x * k, 1), 'y0': round(y * k, 1), 'x1': round((x + w) * k, 1), 'y1': round((y + h) * k, 1)})
    return out


def columns(bw):
    prof = (bw > 0).sum(axis=0); H = bw.shape[0]; W = len(prof)

    def runs(th, minrun):
        out = []; i = 0
        while i < W:
            if prof[i] <= th:
                j = i
                while j < W and prof[j] <= th: j += 1
                if j - i >= minrun: out.append((i, j))
                i = j
            else: i += 1
        return out
    gaps = runs(max(1, 0.006 * H), 5) + runs(0.035 * H, int(2.2 * S))
    cuts = sorted(set((a + b) // 2 for a, b in gaps if a > 0 and b < W))
    edges = [0] + cuts + [W]
    segs = [[a, b] for a, b in zip(edges, edges[1:]) if b > a]
    minseg = int(30 * S); changed = True
    while changed and len(segs) > 1:
        changed = False
        for k, (a, b) in enumerate(segs):
            ink = (prof[a:b] > max(1, 0.006 * H)).sum()
            if ink == 0: segs.pop(k); changed = True; break
            if b - a < minseg:
                if k == 0: segs[1][0] = a
                elif k == len(segs) - 1: segs[k - 1][1] = b
                elif prof[max(0, a - 3):a + 3].min() <= prof[b - 3:min(W, b + 3)].min(): segs[k + 1][0] = a
                else: segs[k - 1][1] = b
                segs.pop(k); changed = True; break
    return [tuple(x) for x in segs]


def snap(gm, X0, Y0, X1, Y1):
    H, W = gm.shape; ink = gm < 140; d = int(12 * S)

    def best_x(x, ya, yb):
        lo = max(0, x - d); hi = min(W - 1, x + d)
        prof = ink[ya:yb, lo:hi + 1].sum(axis=0)
        m = prof.min(); ok = [lo + i for i, v in enumerate(prof) if v <= m + max(2, 0.01 * (yb - ya))]
        return min(ok, key=lambda v: abs(v - x))

    def best_y(y, xa, xb):
        dy = int(6 * S); lo = max(0, y - dy); hi = min(H - 1, y + dy)
        prof = ink[lo:hi + 1, xa:xb].sum(axis=1); m = prof.min()
        ok = [lo + i for i, v in enumerate(prof) if v <= m + 2]
        return min(ok, key=lambda v: abs(v - y))
    nX0 = best_x(X0, Y0, Y1) if X0 > 0 else X0
    nX1 = best_x(X1, Y0, Y1) if X1 < W else X1
    nY0 = best_y(Y0, nX0, nX1) if Y0 > 0 and ink[Y0, nX0:nX1].sum() > 2 else Y0
    nY1 = best_y(Y1, nX0, nX1) if Y1 < H and ink[min(H - 1, Y1), nX0:nX1].sum() > 2 else Y1
    if nX1 - nX0 < 20 or nY1 - nY0 < 20: return X0, Y0, X1, Y1
    return nX0, nY0, nX1, nY1


def fix_cap(V, letter, w, h, t):
    if w / max(1, h) < 0.42: letter = 'I'
    if not letter or not t: return t
    fw = t.split()[0]; core = ''.join(ch for ch in fw if ch.isalpha()).lower()
    if (letter.lower() + core) in V: return letter + t
    if letter in 'AI' and core in V: return letter + ' ' + t
    return letter + t


def region_ocr(g, regions, V):
    """Column-by-column OCR of each region rect; isolated drop caps are masked and read separately."""
    H, W = g.shape
    gm = g.copy()
    for rg in regions:
        for r in rg.get('exclude', []) + [i[:4] for i in rg.get('imgs', [])]:
            gm[int(r[1] * S):int(r[3] * S), int(r[0] * S):int(r[2] * S)] = 255
    lines = []
    for rg in regions:
        for r in rg['rects']:
            X0, Y0, X1, Y1 = [int(v * S) for v in r]; X0 = max(0, X0); Y0 = max(0, Y0); X1 = min(W, X1); Y1 = min(H, Y1)
            if X1 - X0 < 30 or Y1 - Y0 < 20: continue
            X0, Y0, X1, Y1 = snap(gm, X0, Y0, X1, Y1)
            crop = gm[Y0:Y1, X0:X1]
            _, bw = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
            rules = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, int(25 * S))))
            rules |= cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (int(25 * S), 1)))
            bw2 = bw.copy(); bw2[rules > 0] = 0
            for a, b in columns(bw2):
                cc = crop[:, a:b].copy(); cbw = bw2[:, a:b]; cc[rules[:, a:b] > 0] = 255
                n, lab, st_, _ = cv2.connectedComponentsWithStats(cbw, 8)
                hs = [st_[i, 3] for i in range(1, n) if st_[i, 3] > 3 and st_[i, 4] > 4]
                mh = np.median(hs) if hs else 10
                bigs = [i for i in range(1, n) if st_[i, 3] > 1.7 * mh and st_[i, 3] > 16]

                def lonely(i):
                    x, y, w, h, _ = st_[i]
                    for j in bigs:
                        if j == i: continue
                        x2, y2, w2, h2, _ = st_[j]
                        if abs(y2 - y) < 0.5 * h and abs(h2 - h) < 0.5 * h and h2 > 0.4 * h and (0 <= x2 - (x + w) < 1.2 * h or 0 <= x - (x2 + w2) < 1.2 * h): return False
                    return True
                caps = []
                for i in range(1, n):
                    x, y, w, h, _ = st_[i]
                    if h > 2.6 * mh and h > 22 and (w > 0.5 * (b - a) or lonely(i)):
                        if x < 0.3 * (b - a) and w < 0.5 * (b - a):
                            pad = 10; c2 = cc[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
                            c2 = cv2.copyMakeBorder(c2, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
                            Lt = pytesseract.image_to_string(c2, config='--oem 1 --psm 10 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ').strip()[:1]
                            caps.append(dict(L=Lt, w=int(w), h=int(h), x1=(X0 + a + x + w) / S, y0=(Y0 + y) / S, y1=(Y0 + y + h) / S))
                        cc[lab == i] = 255
                cc = cv2.copyMakeBorder(cc, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=255)
                ls = tsv_lines(cc, X0 + a - 25, Y0 - 25, psm=6)
                ls = [l for l in ls if not (l['c'] < 40 and len(l['t'].split()) <= 2)]
                for c in caps:
                    cand = [l for l in ls if l['x0'] >= c['x1'] - 2 and l['y0'] < c['y1'] and l['y1'] > c['y0'] - 2]
                    if cand:
                        t = min(cand, key=lambda l: l['y0']); t['t'] = fix_cap(V, c['L'], c['w'], c['h'], t['t'])
                        for l in cand: l['capAdj'] = 1
                lines += ls
    return lines


def inr(l, r):
    cx = (l['x0'] + l['x1']) / 2; cy = (l['y0'] + l['y1']) / 2
    return r[0] <= cx <= r[2] and r[1] <= cy <= r[3]


def overlap(a, b):
    vx = min(a['x1'], b['x1']) - max(a['x0'], b['x0']); vy = min(a['y1'], b['y1']) - max(a['y0'], b['y0'])
    return vx > 0.3 * min(a['x1'] - a['x0'], b['x1'] - b['x0']) and vy > 0.4 * min(a['y1'] - a['y0'], b['y1'] - b['y0'])


def merge_regions(A, B, regions, V):
    def score(ls):
        ws = [w.lower() for l in ls for w in re.findall(r"[A-Za-z]+", l['t'])]
        return sum(1 for w in ws if w in V and len(w) > 1) - 2 * sum(1 for w in ws if w not in V)

    def good(l):
        ws = re.findall(r"[A-Za-z]+", l['t'])
        return l['c'] >= 60 and ws and sum(w.lower() in V for w in ws) >= 0.8 * len(ws)
    out = []; used = set()
    sizes = sorted(l['s'] for l in A if l['c'] > 60) or [10]
    med = sizes[len(sizes) // 2]
    big = lambda l: l['s'] > 1.35 * med   # headlines/decks: page-wide OCR keeps their word order
    for rg in regions:
        a = [l for l in A if any(inr(l, r) for r in rg['rects'])]
        b = [l for l in B if any(inr(l, r) for r in rg['rects']) and not big(l)]
        for l in a:
            if big(l) and id(l) not in used: used.add(id(l)); out.append(l)
        a = [l for l in a if not big(l)]
        main, other = (a, b) if score(a) >= score(b) else (b, a)
        add = [l for l in other if good(l) and not any(overlap(l, m) for m in main)]
        for l in main + add:
            if id(l) not in used: used.add(id(l)); out.append(l)
    # keep page-wide lines that fall outside every region (Lens text)
    for l in A:
        if id(l) not in used and not any(any(inr(l, r) for r in rg['rects']) for rg in regions): out.append(l)
    return out


# ---------------------------------------------------------------- segmentation (shared JS)
def run_seg(pages, overrides):
    jdump({str(k): v for k, v in overrides.items()}, 'overrides.json')
    subprocess.run(['node', os.path.join(HERE, 'run_seg.js')] + [str(p) for p in pages], check=True, stdout=subprocess.DEVNULL,
                   env=dict(os.environ, SEGMENT_JS=os.path.join(ROOT, 'segment.js')))


def seg_regions(p):
    """Turn an automatic segmentation into region overrides for column re-OCR."""
    d = jload(f'seg/p{p:02d}.json', {'articles': []})
    regs = []
    for i, a in enumerate(d['articles']):
        regs.append({'rects': a['rects'], 'order': i})
    return regs


# ---------------------------------------------------------------- vocabulary
def build_vocab(text_lines):
    V = set()
    dic = '/usr/share/hunspell/en_US.dic'
    if os.path.exists(dic):
        for line in open(dic, encoding='latin-1').read().split('\n')[1:]:
            w, _, fl = line.partition('/'); w = w.strip()
            if not w: continue
            lw = w.lower(); V.add(lw)
            for f in fl:
                if f == 'S': V.add(lw + 's'); V.add(lw + 'es')
                if f == 'D': V.add(lw + 'ed'); V.add(lw + 'd')
                if f == 'G': V.add(lw + 'ing'); V.add(lw.rstrip('e') + 'ing')
                if f == 'Y': V.add(lw + 'ly')
                if f == 'R': V.add(lw + 'er'); V.add(lw + 'r'); V.add(lw + 'ers')
                if f == 'N': V.add(lw + 'ion'); V.add(lw + 'tion')
                if f == 'M': V.add(lw + "'s")
            if lw.endswith('y'): V.add(lw[:-1] + 'ies'); V.add(lw[:-1] + 'ied')
            V.add(lw + 's')
    C = collections.Counter()
    extra = jload(os.path.join(HERE, 'extra_words.json'), {})
    for w, c in extra.items(): C[w] += c; V.add(w)
    for t in text_lines:
        for w in re.findall(r"[A-Za-z]+", t): C[w.lower()] += 1; V.add(w.lower())
    open('vocab.txt', 'w').write('\n'.join(sorted(V)))
    jdump(C, 'freq.json')
    return V


def detect_paper(lines, h):
    top = ' '.join(l['t'] for l in sorted(lines, key=lambda l: l['y0']) if l['y0'] < 0.16 * h)
    allt = ' '.join(l['t'] for l in lines)
    for txt in (top, allt[:6000]):
        best = None
        for pat, name, reg in PAPERS:
            m = re.search(pat, txt, re.I)
            if m and (best is None or m.start() < best[0]): best = (m.start(), name, reg)
        if best: return best[1], best[2]
    return '', 'India'


# ---------------------------------------------------------------- main
class Edition:
    def __init__(self, a):
        self.a = a
        self.dir = os.path.join(a.data, a.id)
        self.pdf = os.path.abspath(a.pdf)

    def publish(self, msg):
        if self.a.publish:
            subprocess.run(self.a.publish.replace('{msg}', msg.replace('"', "'")), shell=True)

    def run(self):
        a = self.a
        os.makedirs(a.work, exist_ok=True); os.chdir(a.work)
        for d in ('lines', 'lines_pass1', 'seg', 'r300', 'rc'): os.makedirs(d, exist_ok=True)
        t0 = time.time()
        reader = PdfReader(self.pdf); n = len(reader.pages)
        info = {}
        with pdfplumber.open(self.pdf) as pdf:
            for p in range(1, n + 1):
                pg = pdf.pages[p - 1]
                nw = sum(1 for w in pg.extract_words() if re.fullmatch(r"[\x20-\x7e‘’“”—–€₹£]*[A-Za-z]{2,}[\x20-\x7e‘’“”—–€₹£]*", w['text']))
                info[p] = {'p': p, 'w': float(pg.width), 'h': float(pg.height), 'src': 'text' if nw > 150 else 'scan', 'paper': '', 'region': 'India', 'state': 'pending'}
                if nw > 150:
                    jdump(extract_text_page(pg, p), f'lines/p{p:02d}.json')
        text_pages = [p for p in info if info[p]['src'] == 'text']
        scan_pages = [p for p in info if info[p]['src'] == 'scan']
        log(f'{n} pages: {len(text_pages)} text, {len(scan_pages)} scanned')
        alltext = []
        for p in text_pages:
            d = jload(f'lines/p{p:02d}.json'); alltext += [l['t'] for l in d['lines']]
            info[p]['paper'], info[p]['region'] = detect_paper(d['lines'], d['h']); info[p]['state'] = 'done'
        self.V = build_vocab(alltext)
        sys.path.insert(0, HERE)
        import proof
        self.proof = proof
        proof.load(os.getcwd())
        self.info = info
        import ai
        self.ai = ai; self.prov = ai.Provider()
        run_seg(text_pages, {})
        self.status = {'running': True, 'done': len(text_pages), 'total': n, 'msg': 'Text pages ready; scanning the rest…', 'started': int(t0)}
        self.write(); self.publish(f'Lekh {a.id}: text pages')
        # scanned pages, one by one
        batch_t = time.time()
        for k, p in enumerate(scan_pages):
            self.status['msg'] = f'Scanning page {p} ({k + 1}/{len(scan_pages)})' + (' · AI proofreading' if self.prov.on else '')
            try:
                self.ocr_page(p)
                if info[p]['state'] == 'done': self.refine(p)
            except Exception as e:
                log('page', p, 'failed:', e); info[p]['state'] = 'failed'
            self.status['done'] += 1
            if time.time() - batch_t > a.batch_secs or k == len(scan_pages) - 1:
                self.write(); self.publish(f'Lekh {a.id}: scanned {k + 1}/{len(scan_pages)}'); batch_t = time.time()
        if self.prov.on:   # AI pass over typed pages too: article grouping, headlines, reading order
            for k, p in enumerate(text_pages):
                self.status['msg'] = f'AI check of typed page {p} ({k + 1}/{len(text_pages)})'
                self.refine(p)
                if time.time() - batch_t > a.batch_secs or k == len(text_pages) - 1:
                    self.write(); self.publish(f'Lekh {a.id}: AI checked typed pages {k + 1}/{len(text_pages)}'); batch_t = time.time()
            log('AI usage:', dict(self.ai.STATS))
        self.status.update(running=False, msg='All pages processed', finished=int(time.time()))
        self.write(); self.publish(f'Lekh {a.id}: done')
        log(f'finished in {time.time() - t0:.0f}s')

    def ocr_page(self, p):
        pdf = self.pdf; info = self.info[p]
        png = render(pdf, p, 300, True, f'r300/p{p:02d}')
        g = cv2.imread(png, cv2.IMREAD_GRAYSCALE)
        A = [l for l in tsv_lines(png, psm=3)]
        photos = detect_photos(g)
        info['paper'], info['region'] = detect_paper(A, info['h'])
        real = [l for l in A if l['c'] > 50 and len(l['t']) > 8]
        if len(real) < 25:  # cover / full-page picture
            info['state'] = 'skipped'; jdump({'page': p, 'w': info['w'], 'h': info['h'], 'src': 'ocr', 'lines': A, 'imgs': []}, f'lines/p{p:02d}.json'); return
        base = {'page': p, 'w': info['w'], 'h': info['h'], 'src': 'ocr', 'imgs': photos}
        jdump(dict(base, lines=A), f'lines_pass1/p{p:02d}.json'); jdump(dict(base, lines=A), f'lines/p{p:02d}.json')
        run_seg([p], {})
        regions = seg_regions(p)
        B = region_ocr(g, regions, self.V)
        M = merge_regions(A, B, regions, self.V)
        jdump(dict(base, lines=M), f'lines/p{p:02d}.json')
        run_seg([p], {p: {'regions': regions, 'autoOff': True}})
        info['state'] = 'done'
        os.remove(png)

    def refine(self, p):
        if not self.prov.on: return
        try:
            self.ai.refine_page(self.prov, p, self.info[p], None, lambda q: self.proof._render_color(self.pdf, q))
        except Exception as e:
            log('AI step failed on page', p, e)

    def write(self):
        arts = self.proof.process(self.info)
        self.proof.export(arts, self.info, self.pdf, self.dir, self.a.id, self.a.title, self.a.date, self.status)
        idx_p = os.path.join(self.a.data, 'index.json')
        idx = jload(idx_p, {'editions': []})
        idx['editions'] = [e for e in idx['editions'] if e['id'] != self.a.id]
        idx['editions'].insert(0, {'id': self.a.id, 'title': self.a.title, 'date': self.a.date, 'articles': len(arts),
                                   'pages': len(self.info), 'running': self.status['running'], 'done': self.status['done'], 'total': self.status['total'], 'updated': int(time.time())})
        idx['editions'].sort(key=lambda e: e['id'], reverse=True)
        keep = idx['editions'][:self.a.keep]
        for e in idx['editions'][self.a.keep:]:
            shutil.rmtree(os.path.join(self.a.data, e['id']), ignore_errors=True)
        idx['editions'] = keep
        jdump(idx, idx_p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pdf', required=True)
    ap.add_argument('--id', required=True)
    ap.add_argument('--title', default='All English Editorials')
    ap.add_argument('--date', default='')
    ap.add_argument('--data', required=True)
    ap.add_argument('--work', default='/tmp/lekh-work')
    ap.add_argument('--publish', default='')
    ap.add_argument('--batch-secs', type=int, default=150)
    ap.add_argument('--keep', type=int, default=14)
    a = ap.parse_args()
    a.data = os.path.abspath(a.data); a.work = os.path.abspath(a.work)
    Edition(a).run()


if __name__ == '__main__':
    main()
