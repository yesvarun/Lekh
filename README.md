# Lekh — daily editorial reader

Feed it the day's **All English Editorials** PDF from your phone. It turns every page, typed and scanned,
into clean, proofread articles with their pictures, and keeps a Lens view of the original page with
copyable text. Long-press any word to look it up in **Kosh** and save it with its sentence.

Live app: **https://yesvarun.github.io/Lekh/**

## One-time setup (phone)

1. Open **https://yesvarun.github.io/Lekh/** in Chrome → ⋮ → **Add to Home screen / Install app**.
   (Needed so Lekh shows up in Android's Share menu.)
2. Lekh → ⤓ → **Gemini key** → paste your free key from **aistudio.google.com/apikey** (new keys start with `AQ.`) → *Check & save key*.
   The key stays on the phone and is sent only to Google.

No GitHub token needed.

## Every day

In Telegram, on the PDF: **⋮ → Share → Lekh**. (Or *Save to Downloads*, then Lekh → ⤓ → *Choose PDF*.)

- Text pages are ready in seconds.
- Scanned pages are then read by Gemini one page at a time and added to the list as they finish; Gemini
  also proofreads the typed pages, crops the photos into the articles and names each paper.
  The bar shows pages done / total. Keep Lekh open (the screen stays on by itself) — if you leave midway,
  it carries on the next time you open Lekh.
- If Gemini's free quota runs out for the day, Lekh switches to the next free Gemini model; if all are used up,
  the remaining scanned pages are read with on-phone OCR and **✨ Improve with AI** appears on the edition for the next day.
- Pages · Lens: the original page with selectable text. On scanned pages the selectable layer is made on demand
  the first time you open the page.
- Old editions: pick them from the date menu; *Delete* on the edition removes it from the phone.

## AI — what it does and why it can't make typed pages worse

**Scanned pages (in the app):** Gemini gets the page image and transcribes every article word for word
(headline, standfirst, byline, paragraphs, photo positions). Replies that are cut off keep the complete articles
and are retried once.

**Typed pages:** for every page the AI gets the page image plus the machine-read text in numbered column blocks. It decides
which blocks form each article and in what order, takes the headline, standfirst and byline exactly as
printed, fixes reading errors against the image, and drops pull quotes, captions, ads and puzzles.

Every AI article is then checked against the page's own words: if more than a few words aren't on the
page (97% must match) or the text is shorter/longer than the columns it
claims, the AI version is rejected and the normal version is kept. No key, quota used up, or an AI error
→ the edition is still published exactly as without AI. The run log (Actions) lists what was accepted
and rejected, and the token usage.

## How it works

| Part | What it does |
|---|---|
| `index.html` | The reader app (library, reader, view settings, Lens, Kosh lookup) and the on-phone processor (PDF.js text layer + Gemini + Tesseract.js fallback, resumable, stored in IndexedDB). |
| `sw.js` | Offline cache and the Share target (receives PDFs shared from Telegram). |
| `segment.js` | Turns positioned text lines into articles (columns, headlines, decks, drop caps, pull quotes). Used by the processor and by the app's offline import. |
| `pipeline/lekh.py` | The processor. Text pages: the PDF's own text layer. Scanned pages: 300-dpi OCR of the page, automatic article detection, then each article is re-read column by column with drop caps masked; the better reading is kept. |
| `pipeline/ai.py` | Optional AI page restoration (Gemini or Claude) with word-level verification and fallback. |
| `pipeline/proof.py` | Proofreading: de-hyphenation, split/merged words, dropped first letters, bylines, titles, image crops, Lens text. |
| `.github/workflows/process.yml` | Runs the processor when the app uploads a PDF, publishing results in stages. |
| `data` branch | Processed editions (`editions/<date>/edition.json`, page images, Lens text). Written only by the Action. |

**Kosh:** because both apps live on `yesvarun.github.io`, words you save in Lekh go straight into
Kosh's saved list with the sentence and article they came from; saved words are underlined in articles.
Definitions come from Kosh's offline WordNet files (`/kosh/dict/`), falling back to dictionaryapi.dev.

**If processing fails:** repo → Actions → *Process editorial PDF* → open the red run to see the error.
You can re-run it from there (*Run workflow*, paste the `inbox-…` branch name) as long as the inbox branch exists.

**GitHub processor (optional, advanced):** ⤓ → *Advanced: GitHub processor* needs a fine-grained token
(Contents + Actions: Read and write) and the `GEMINI_API_KEY` repo secret. It processes the PDF on GitHub
Actions with 300-dpi Tesseract + Gemini and publishes the edition to the `data` branch so any device can read it.

## Android app (APK)

Download: **https://github.com/yesvarun/Lekh/releases/download/apk-latest/Lekh.apk** (rebuilt by
*Build Android APK* whenever `android/` changes, or run it by hand from Actions).

It is a Trusted Web Activity: it opens the live app in Chrome's engine, so editions, the Gemini key and
Kosh words are shared with Chrome, and app updates come from the website — the APK itself rarely needs
updating. *Share → Lekh* works for PDFs.

To hide the thin address bar at the top, the domain must vouch for the app: create a repo named
`yesvarun.github.io` with `.nojekyll` and `.well-known/assetlinks.json` holding the APK's SHA-256 signing
fingerprint. That needs a fixed signing key (repo secrets `LEKH_KEYSTORE_B64`, `LEKH_KEY_PASSWORD`);
without them each build is signed with a throwaway key (remove the old app before installing a new build —
nothing is lost, the data lives in Chrome).
