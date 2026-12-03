# Lekh — daily editorial reader

Feed it the day's **All English Editorials** PDF from your phone. It turns every page, typed and scanned,
into clean, proofread articles with their pictures, and keeps a Lens view of the original page with
copyable text. Long-press any word to look it up in **Kosh** and save it with its sentence.

Live app: **https://yesvarun.github.io/Lekh/**

## One-time setup (phone)

1. **Pages:** repo → Settings → Pages → *Deploy from a branch* → `main` / root → Save.
2. **Actions permission:** repo → Settings → Actions → General → Workflow permissions →
   *Read and write permissions* → Save.
3. **Token for the app:** github.com → Settings → Developer settings → Personal access tokens →
   **Fine-grained tokens** → Generate new token
   - Repository access: *Only select repositories* → `yesvarun/Lekh`
   - Permissions: **Contents: Read and write**, **Actions: Read and write**
   - Copy the token → open Lekh → ⤓ button → *GitHub connection* → paste → Save token.
     (It is stored only on that phone.)
4. **AI proofreading (recommended, free):** get a Gemini API key at **aistudio.google.com → Get API key**.
   Repo → Settings → Secrets and variables → Actions → *New repository secret* → Name `GEMINI_API_KEY`, paste the key.
   (Or use Claude instead: secret `ANTHROPIC_API_KEY` — works the same but costs roughly $3–5 per edition.)
5. Open the app in Chrome → ⋮ → *Add to Home screen* (installs it like an app).

## Every day

Lekh → ⤓ → **Choose PDF → process on GitHub** → pick the PDF.

- Upload progress shows in the bar at the top.
- Text pages appear after ~3–5 minutes; scanned pages (Express, BusinessLine, FE, FT, Guardian, NYT,
  WSJ…) are added in batches as they finish — the bar shows pages done / total. Full edition: ~20–30 min.
- You can close the app; it picks up the progress when you reopen it.
- Older editions stay in the date picker (last 14 are kept).

GitHub Actions does the OCR for free on public repos. With the Gemini key the AI step stays inside
Gemini's free daily quota (about 40 page requests per edition).

## AI proofreading — what it does and why it can't make things worse

For every page the AI gets the page image plus the machine-read text in numbered column blocks. It decides
which blocks form each article and in what order, takes the headline, standfirst and byline exactly as
printed, fixes reading errors against the image, and drops pull quotes, captions, ads and puzzles.

Every AI article is then checked against the page's own words: if more than a few words aren't on the
page (90% must match on scans, 97% on typed pages) or the text is shorter/longer than the columns it
claims, the AI version is rejected and the normal version is kept. No key, quota used up, or an AI error
→ the edition is still published exactly as without AI. The run log (Actions) lists what was accepted
and rejected, and the token usage.

## How it works

| Part | What it does |
|---|---|
| `index.html` | The reader app (library, reader, view settings, Lens, Kosh lookup, upload + progress). |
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

**Offline import:** ⤓ → *process on this phone* works without GitHub (text pages fine, scanned pages
slower and rougher, kept on that phone only).
