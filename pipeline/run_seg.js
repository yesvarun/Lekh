// node run_seg.js <pages...>  (cwd = work dir with lines/, overrides.json, vocab.txt)
const fs = require('fs'), path = require('path');
const S = require(process.env.SEGMENT_JS || path.join(__dirname, '..', 'segment.js'));
const V = new Set(fs.readFileSync('vocab.txt', 'utf8').split('\n'));
const ov = fs.existsSync('overrides.json') ? JSON.parse(fs.readFileSync('overrides.json', 'utf8')) : {};
fs.mkdirSync('seg', { recursive: true });
for (const p of process.argv.slice(2)) {
  const pp = String(p).padStart(2, '0');
  const pg = JSON.parse(fs.readFileSync(`lines/p${pp}.json`, 'utf8'));
  const r = S.segmentPage(pg, ov[p], w => V.has(w));
  fs.writeFileSync(`seg/p${pp}.json`, JSON.stringify({ page: +p, w: pg.w, h: pg.h, body: r.body, articles: r.articles }));
  fs.writeFileSync(`seg/p${pp}.blocks.json`, JSON.stringify({ page: +p, w: pg.w, h: pg.h, body: r.body, blocks: r.blocks }));
}
