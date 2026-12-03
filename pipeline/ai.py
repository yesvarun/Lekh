"""AI page restoration for Lekh (optional; runs only when an API key is set).

For each page the model gets the page image plus the machine-read text, split into numbered
column blocks. It returns the page's articles: which blocks belong together and in what order,
the exact headline / deck / byline, and the proofread text. Every article is then checked
against the page's own words; anything that looks paraphrased, shortened or invented is thrown
away and the deterministic (non-AI) article is kept instead. So the result can only get better.

Keys (GitHub repo secrets): GEMINI_API_KEY (free tier is enough) or ANTHROPIC_API_KEY.
Optional: AI_PROVIDER=gemini|anthropic, GEMINI_MODEL / ANTHROPIC_MODEL to pin a model.
"""
import base64, collections, difflib, io, json, os, re, time, urllib.error, urllib.request
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
log = lambda *a: print('[ai]', *a, flush=True)
STATS = collections.Counter()

PROMPT = """You are restoring a scanned newspaper page (opinion / editorial pages) for a reading app.

You get:
1. An image of ONE newspaper page.
2. The machine-read text of that page, split into numbered BLOCKS. A block is a chunk of one column.
   Blocks are NOT in reading order. {source_note}

Return the page's articles as JSON, exactly in this shape:
{{"articles":[{{"title":"","deck":"","byline":"","blocks":[3,7,8],"paragraphs":["..."],"note":""}}],"skip":[1,2]}}

Rules
- "blocks": the ids of every block that belongs to the article, in reading order (follow the columns as printed).
- "paragraphs": the article's full text, in reading order, one string per paragraph, following the printed paragraph breaks.
  Write a subheading inside the article as its own paragraph starting with "## ".
- Use ONLY the words printed on the page. Never summarise, shorten, paraphrase, translate or add anything.
  Every sentence of the article must appear, once, in order.
- Correct reading errors by looking at the image: wrong or missing letters, words split or run together,
  a missing large first letter (drop cap), hyphens left from line breaks, stray symbols. Keep the paper's own spelling.
- "title": the headline exactly as printed (not a section label like OPINION / EDITORIAL / EXPLAINED).
  "deck": the standfirst/sub-headline under it, if any. "byline": author name(s) as printed, plus their
  designation if printed next to the name. "note": the author's bio line (e.g. "The writer is ...") if printed.
- Do NOT include: page mastheads, section labels, dates, page numbers, pull quotes (large text that repeats a
  line from the article), photo captions and credits, adverts, crosswords, sudoku, weather, quizzes, cartoons.
  Put the ids of blocks that are only such material in "skip".
- Letters to the editor: one article titled "Letters to the Editor"; each letter's heading as a "## " paragraph,
  the writer's name and place as its own short paragraph after the letter.
- Short news items count as articles too. If an article continues from another page, keep what is on this page.

BLOCKS:
{blocks}
"""

SOURCE_TEXT = "This page has a real text layer, so the words in the blocks are accurate — change only line-break hyphens, run-together words and obvious glitches."
SOURCE_OCR = "The text came from OCR of the scan and contains mistakes — read the image to correct them."


def _http(url, body, headers, timeout=240):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=dict({'Content-Type': 'application/json'}, **headers))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _get(url, headers=None, timeout=60):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


class Provider:
    def __init__(self):
        self.kind = os.environ.get('AI_PROVIDER', '').lower()
        self.gkey = os.environ.get('GEMINI_API_KEY', '').strip()
        self.akey = os.environ.get('ANTHROPIC_API_KEY', '').strip()
        if not self.kind: self.kind = 'gemini' if self.gkey else ('anthropic' if self.akey else '')
        if self.kind == 'gemini' and not self.gkey: self.kind = 'anthropic' if self.akey else ''
        if self.kind == 'anthropic' and not self.akey: self.kind = 'gemini' if self.gkey else ''
        self.model = None
        self.dead = False
        self.models = []
        if self.kind == 'gemini':
            self.models = [os.environ['GEMINI_MODEL']] if os.environ.get('GEMINI_MODEL') else self._gemini_models()
            self.model = self.models[0] if self.models else None
        if self.kind == 'anthropic': self.model = os.environ.get('ANTHROPIC_MODEL') or 'claude-sonnet-5-5'
        if self.kind: log('provider', self.kind, self.model, ('fallbacks: ' + ', '.join(self.models[1:4])) if len(self.models) > 1 else '')

    @property
    def on(self): return bool(self.kind and self.model and not self.dead)

    def _gemini_models(self):
        """Newest Flash models first, then Flash-Lite. Each model has its own free daily quota,
        so when one runs out the next one takes over."""
        names = []
        try:
            url = f'https://generativelanguage.googleapis.com/v1beta/models?pageSize=300&key={self.gkey}'
            for m in _get(url).get('models', []):
                n = m['name'].split('/')[-1]
                if 'generateContent' not in m.get('supportedGenerationMethods', []): continue
                if not re.match(r'gemini-\d', n) or 'flash' not in n: continue
                if re.search(r'tts|image|live|audio|embedding|exp|preview|thinking|transcribe|translate|\d{3,}$', n): continue
                names.append(n)
        except Exception as e:
            log('model list failed:', e)
        def ver(n):
            m = re.match(r'gemini-(\d+)(?:\.(\d+))?', n)
            return ('lite' not in n, int(m.group(1)), int(m.group(2) or 0), -len(n))
        names = sorted(set(names), key=ver, reverse=True)
        return names or ['gemini-flash-latest', 'gemini-flash-lite-latest']

    def _next_model(self, why):
        if self.kind == 'gemini' and self.model in self.models and self.models.index(self.model) + 1 < len(self.models):
            self.model = self.models[self.models.index(self.model) + 1]
            log(f'{why} — switching to {self.model}'); return True
        log(f'{why} — no AI for the rest of this edition (normal processing continues)')
        self.dead = True; return False

    def ask(self, prompt, jpeg_b64):
        for attempt in range(6):
            try:
                if self.kind == 'gemini':
                    url = f'https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.gkey}'
                    body = {'contents': [{'role': 'user', 'parts': [{'inline_data': {'mime_type': 'image/jpeg', 'data': jpeg_b64}}, {'text': prompt}]}],
                            'generationConfig': {'temperature': 0, 'response_mime_type': 'application/json', 'maxOutputTokens': getattr(self, 'max_out', 32768)}}
                    r = _http(url, body, {})
                    STATS['in'] += r.get('usageMetadata', {}).get('promptTokenCount', 0)
                    STATS['out'] += r.get('usageMetadata', {}).get('candidatesTokenCount', 0)
                    parts = r['candidates'][0]['content']['parts']
                    return ''.join(p.get('text', '') for p in parts)
                else:
                    body = {'model': self.model, 'max_tokens': 32000, 'temperature': 0,
                            'messages': [{'role': 'user', 'content': [
                                {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': jpeg_b64}},
                                {'type': 'text', 'text': prompt + '\nReply with the JSON only.'}]}]}
                    r = _http('https://api.anthropic.com/v1/messages', body, {'x-api-key': self.akey, 'anthropic-version': '2023-06-01'})
                    STATS['in'] += r.get('usage', {}).get('input_tokens', 0); STATS['out'] += r.get('usage', {}).get('output_tokens', 0)
                    return ''.join(c.get('text', '') for c in r.get('content', []) if c.get('type') == 'text')
            except urllib.error.HTTPError as e:
                msg = e.read().decode(errors='ignore')[:400]
                log(f'HTTP {e.code} ({self.model}): {msg[:200]}')
                if e.code == 400 and 'maxOutputTokens' in msg and self.kind == 'gemini':
                    self.max_out = 8192; continue
                if e.code == 429:
                    if re.search(r'per ?day|PerDay|daily|RESOURCE_EXHAUSTED.*free_tier_requests|quota', msg, re.I) and not re.search(r'per ?minute|PerMinute', msg, re.I):
                        if self._next_model('daily free quota used up'): continue
                        return None
                    time.sleep(35 if attempt < 3 else 70); continue          # per-minute limit: wait it out
                if e.code in (404,) or (e.code == 400 and 'not found' in msg.lower()):
                    if self._next_model('model not available'): continue
                    return None
                if e.code in (401, 403):
                    log('API key rejected — check the GEMINI_API_KEY / ANTHROPIC_API_KEY secret'); self.dead = True; return None
                if e.code == 400: return None
                time.sleep(min(60, 10 * 2 ** attempt))   # 5xx: back off
            except Exception as e:
                log('request failed:', e); time.sleep(10 * (attempt + 1))
        return None


def _page_jpeg(path, max_side):
    im = Image.open(path).convert('RGB')
    k = min(1.0, max_side / max(im.size))
    if k < 1: im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, 'JPEG', quality=82)
    return base64.b64encode(buf.getvalue()).decode()


def _parse(txt):
    if not txt: return None
    txt = txt.strip()
    m = re.search(r'\{.*\}', txt, re.S)
    if not m: return None
    try: return json.loads(m.group(0))
    except Exception:
        try: return json.loads(re.sub(r',\s*([\]}])', r'\1', m.group(0)))
        except Exception: return None


def _words(t): return [w.lower() for w in re.findall(r"[A-Za-z]+", t or '')]


def _verify(paras, src_text, page_words, strict):
    """Share of the model's words that really are on the page (allowing OCR corrections), and length ratio."""
    mw = _words(' '.join(paras)); sw = _words(src_text)
    if len(mw) < 40: return False, 0, 0
    pool = set(page_words)
    ok = 0; unknown = []
    for w in mw:
        if w in pool: ok += 1
        else: unknown.append(w)
    # corrected OCR words: accept if close to a word on the page
    plist = list(pool)
    for w in set(unknown):
        if len(w) <= 2 or difflib.get_close_matches(w, plist, n=1, cutoff=0.72):
            ok += unknown.count(w)
        elif any(w.startswith(x) or x.startswith(w) for x in pool if len(x) >= 4 and abs(len(x) - len(w)) <= 4):
            ok += unknown.count(w)          # split/merged words
    share = ok / len(mw)
    ratio = len(mw) / max(1, len(sw))
    need = 0.97 if strict else 0.9
    return share >= need and ratio >= 0.85 and ratio <= 1.25, share, ratio


def refine_page(prov, p, info, pdf_color_jpg, render_color):
    """Rewrite seg/pNN.json with AI-restored articles where they pass verification."""
    pp = f'{p:02d}'
    seg_p, blk_p = f'seg/p{pp}.json', f'seg/p{pp}.blocks.json'
    if not (prov.on and os.path.exists(seg_p) and os.path.exists(blk_p)): return False
    det = json.load(open(seg_p)); B = json.load(open(blk_p))
    blocks = [b for b in B['blocks'] if (b.get('text') or '').strip()]
    if not blocks: return False
    for i, b in enumerate(blocks): b['id'] = i + 1
    listing = '\n'.join(f"[{b['id']}] ({b['kind']}, x={int(b['x0'])}-{int(b['x1'])}, y={int(b['y0'])}-{int(b['y1'])})\n{b['text'].strip()}" for b in blocks)
    strict = info['src'] == 'text'
    prompt = PROMPT.format(source_note=SOURCE_TEXT if strict else SOURCE_OCR, blocks=listing)
    jpg = render_color(p)
    max_side = 3072 if prov.kind == 'gemini' else 2000
    t0 = time.time()
    out = _parse(prov.ask(prompt, _page_jpeg(jpg, max_side)))
    if not out or not isinstance(out.get('articles'), list):
        log(f'p{p}: no usable answer'); STATS['pages_failed'] += 1; return False
    page_words = [w for b in blocks for w in _words(b['text'])]
    byid = {b['id']: b for b in blocks}
    photos = json.load(open(f'lines/p{pp}.json')).get('imgs', []) if os.path.exists(f'lines/p{pp}.json') else []
    good, rejected_blocks = [], set()
    for k, a in enumerate(out['articles']):
        ids = [i for i in a.get('blocks', []) if i in byid]
        paras = [str(x).strip() for x in a.get('paragraphs', []) if str(x).strip()]
        title = str(a.get('title', '')).strip()
        if not ids or not paras or not title: continue
        src_text = '\n'.join(byid[i]['text'] for i in ids)
        ok, share, ratio = _verify(paras, src_text, page_words, strict)
        if not ok:
            log(f'p{p}: rejected "{title[:50]}" (on-page words {share:.0%}, length {ratio:.2f})')
            rejected_blocks.update(ids); STATS['rejected'] += 1; continue
        rects = [[byid[i]['x0'], byid[i]['y0'], byid[i]['x1'], byid[i]['y1']] for i in ids]
        bb = {'x0': min(r[0] for r in rects), 'y0': min(r[1] for r in rects), 'x1': max(r[2] for r in rects), 'y1': max(r[3] for r in rects)}
        imgs = [dict(g, cap='') for g in photos if min(g['x1'], bb['x1']) - max(g['x0'], bb['x0']) > 0.5 * (g['x1'] - g['x0'])
                and min(g['y1'], bb['y1'] + 60) - max(g['y0'], bb['y0'] - 120) > 0.5 * (g['y1'] - g['y0'])]
        P = [{'k': 'sub', 't': x[3:].strip()} if x.startswith('## ') else {'k': 'p', 't': x} for x in paras]
        good.append({'title': title, 'deck': str(a.get('deck', '') or '').strip(), 'byline': str(a.get('byline', '') or '').strip(),
                     'notes': [str(a['note']).strip()] if a.get('note') else [], 'paras': P, 'words': len(_words(' '.join(paras))),
                     'bbox': bb, 'rects': rects, 'imgs': imgs, 'order': k, 'ai': True})
        STATS['accepted'] += 1
    # keep deterministic articles for anything the AI got wrong or missed
    covered = [(g['bbox'], g) for g in good]
    def overlaps(a_bb, b_bb):
        ix = min(a_bb['x1'], b_bb['x1']) - max(a_bb['x0'], b_bb['x0']); iy = min(a_bb['y1'], b_bb['y1']) - max(a_bb['y0'], b_bb['y0'])
        area = max(1, (a_bb['x1'] - a_bb['x0']) * (a_bb['y1'] - a_bb['y0']))
        return ix > 0 and iy > 0 and ix * iy > 0.35 * area
    rej_rects = [[byid[i]['x0'], byid[i]['y0'], byid[i]['x1'], byid[i]['y1']] for i in rejected_blocks]
    def hits_rejected(d):
        return sum(1 for r in d.get('rects', []) if any(min(r[2], q[2]) - max(r[0], q[0]) > 0 and min(r[3], q[3]) - max(r[1], q[1]) > 0 for q in rej_rects))
    for d in det['articles']:
        if not (rej_rects and hits_rejected(d) >= max(1, len(d.get('rects', [])) // 3)) and any(overlaps(d['bbox'], g_bb) for g_bb, _ in covered): continue
        d['order'] = 100 + len(good); d['ai'] = False
        good.append(d)
    det_path = f'seg/p{pp}.det.json'
    if not os.path.exists(det_path): json.dump(det, open(det_path, 'w'))
    det['articles'] = good; det['ai'] = True
    json.dump(det, open(seg_p, 'w'))
    log(f'p{p}: {sum(1 for g in good if g.get("ai"))} AI articles, {sum(1 for g in good if not g.get("ai"))} kept as before ({time.time() - t0:.0f}s)')
    return True
