# PSX Research Desk (MERN)

A website for researching Pakistan Stock Exchange companies using documents **you** trust:
the PSX "Re-composition of KMI" notice, and each company's annual and quarterly reports.
You drop in a PDF, the site reads the numbers, **you confirm them**, and it gives a
**BUY / HOLD / SELL / WAIT** checklist view, with every number shown.

It sits next to your Python agent (which stays as it is). It is not financial or Shariah advice.

## Run it (Git Bash)

You need Node 22.13+ (you have v24). No database to install.

```bash
cd ~/.gemini/antigravity/scratch/psx-shariah-agent/web
npm run install:all          # once: installs server and client packages
npm start                    # then open http://localhost:5050
```

That is the whole thing. Your Shariah list and company files are saved in `web/data/` and are
still there the next time you start it. `data/` is ignored by git, so nothing private is pushed.

Other ways to run it:

```bash
npm run start:mongo          # use MongoDB instead of files (see below)
npm run start:nosave         # saves NOTHING (only for trying things out)
```

`npm run demo` does the same as `npm start` and saves your work; it is kept only so the older
command still works. The website shows a red bar across the top whenever the server is not saving,
so you can never lose a day's work without having been told.

### While you are changing the code

```bash
npm run dev          # then open http://localhost:5050 — the same address as always
```

One command, one window, one address. It runs the server under **nodemon**, which restarts it when
a file in `server/src` changes, and rebuilds the website whenever a file in `client/src` changes.
Refresh the browser to see website changes; server changes need nothing.

- Your saved data survives restarts, and writing to `data/` does not trigger one.
- `Ctrl+C` once stops both halves.

`npm start` is the same address and the same site; it just builds once and does not watch.

### If port 5050 is already taken
Some other program on your computer may already use port 5050. You will see either a
"port is already being used" message, or a page at http://localhost:5050 that is not this site.
Run it somewhere else instead:

```bash
npm start -- --port 5060      # then open http://localhost:5060
```

Or set `PORT=5060` in `server/.env` so you do not have to type it each time.

### Where your data is kept
By default, two kinds of plain files in `web/data/`:

```
data/kmi.json              the Shariah list you imported
data/dossiers/EFERT.json   one file per company
```

They are ordinary JSON, so you can open, copy or back them up yourself. Each save is written to a
temporary file and then renamed over the real one, so a crash in the middle cannot leave half a file.

You only need MongoDB if you later want several people or several computers sharing one set of data.
Then put a connection string in `server/.env` as `MONGODB_URI` (MongoDB Atlas gives you a free one,
or install MongoDB Community Server locally) and run `npm run start:mongo`. The code for it is already
written in `server/src/store/mongoStore.js`.

## How to use it
1. **Shariah list** → choose the PSX notice PDF → check the counts → *Save as current list*.
2. Type a ticker in the top box (e.g. `EFERT`).
3. **Add a report** → pick annual/quarterly → type the period (e.g. `FY2025`) → choose the PDF.
4. Check the table of figures. Fix any wrong number, make sure the **unit** matches the statement
   heading ("Rupees in thousand" = thousand), then *Save*.
5. Enter shares owned (0 if only researching) and the price (or *Get live price*). The verdict updates.

### Scanned reports

Most PSX annual reports are scans: pictures of pages, with no text inside. The app handles these.
When you choose one it says so, and asks which pages hold the statements. Type them in (`9-12`, or
`14,15,18`), or press **Find them for me** and it reads every page quickly and tells you where the
statements are. It then reads only those pages, and shows each figure beside a **picture of the line
it was read from**, so you check against the scan rather than against text that might be wrong.

Use the page numbers your PDF reader shows, not the numbers printed on the pages.

The first scanned report needs an internet connection once, to fetch a 15 MB language file. After
that it works offline.

### How reliable is this? (read this part)

Reading numbers off a picture is never exact. Measured on a real PSX fund report:

| | |
|---|---|
| Individual figures read correctly, clean scan | **95–98%** |
| Reports where all ~12 needed figures are right first time | **roughly 60%** |
| Wrong figure reaching a verdict **without you being warned** | **low single digits** |

That middle row is the honest one. Twelve figures at 96% each means something is wrong in about
four reports in ten. The third row is low only because two safeguards sit between OCR and a verdict:

1. **Arithmetic checks.** Total assets must equal equity plus liabilities. Gross profit cannot exceed
   revenue. Profit after tax cannot exceed profit before tax. A figure found for one year when every
   other line has two is flagged, because the single number is usually last year's about to be taken
   for this year's. On the test report these caught both OCR errors with no human looking.
2. **You confirm every figure**, against the cropped picture, before anything is saved.

Two real errors from one page of a real report, for calibration: a dividend figure of 30,694,655 was
dropped entirely, leaving the prior year's number in its place; and 264,439,596 was read as
264,439,595. The first would have been costly and invisible. The arithmetic caught it.

Scan quality drives all of this. Straight, typed, clean scans do well. Faint photocopies and phone
photos do much worse, and then the checks fire constantly.

If you want fewer corrections, Google Cloud Vision reads scans considerably better. Swapping it in
means changing one file, `server/src/lib/ocr.js`, since nothing else knows where the text came from.

## What each part is (plain English)

Think of a restaurant.

| Part | In the restaurant | In this project |
|---|---|---|
| **React** (`client/`) | The dining room and menu: what you see and click | Pages, tables, buttons |
| **Express** (`server/src/app.js`, `routes/`) | The waiter: takes your order to the kitchen and brings back the answer | URLs like `/api/dossiers/EFERT` |
| **Node.js** | The building and power the kitchen runs on | Runs the server code (JavaScript outside the browser) |
| **Where data is kept** (`store/`) | The pantry: where things are kept | Your Shariah list and saved reports. Files by default; MongoDB if you switch it on |

### Follow one click
You choose an annual report PDF →
1. `AddDocument.jsx` sends the file to the server (`api.js` → `POST /api/reports/extract`).
2. `routes/reports.js` receives it (multer handles file uploads) and calls the kitchen helpers.
3. `lib/pdfText.js` reads the PDF text, `lib/reportExtractor.js` finds lines like "Profit after tax".
4. The answer goes back as JSON; React shows it in an editable table.
5. You press Save → `routes/dossiers.js` → `store/` writes it to `data/` (or MongoDB).
6. Verdict: `lib/verdict.js` scores the checklist and React shows `VerdictCard.jsx`.

### Folder map
```
web/
  server/
    src/index.js        starts the server, chooses where data is kept
    src/app.js          builds the Express app (the "waiter's" rules)
    src/routes/         one file per group of URLs
    src/lib/            the real logic: reading PDFs, KMI parsing, extraction, verdict (no database here)
    src/store/          three ways to keep data, same methods: files (default), MongoDB, memory (tests)
    src/models/         Mongoose "shapes" of what is stored
    test/               automated tests + sample PDFs
  client/
    src/App.jsx         top bar and which page shows for which address
    src/components/     the pages: Home, Dossier, ShariahList, AddDocument, VerdictCard
    src/api.js          every call to the server, in one place
```

### Good design choices to notice (and copy in your own projects)
- **Logic is separate from storage.** `lib/` never touches the database, which is why files,
  MongoDB and memory can be swapped without changing a line of it.
- **The server never trusts the browser.** Rupee values are recomputed on the server from the unit.
- **No AI guessing numbers.** Extraction is plain pattern matching, and *you* confirm every figure.
- **Missing data is never a pass or a fail.** It lowers confidence; too little data gives WAIT.
- **Shariah is a gate, not a score.** A non-compliant stock can never be BUY, however good the numbers.

### Learning path through this code
1. `server/src/index.js` → `app.js` → `routes/kmi.js` (Express: routes, middleware, error handler).
2. `server/src/store/fileStore.js` vs `memoryStore.js` vs `mongoStore.js` (same methods, three backends).
3. `client/src/api.js` → `components/Home.jsx` (fetch + `useState` + `useEffect`).
4. `components/Dossier.jsx` and `AddDocument.jsx` (forms, controlled inputs, derived data).
5. `server/test/*.test.js` (how the pieces are checked).

## Honest limits
- Tested with generated PDFs that mimic the PSX and annual-report layouts, plus a full browser run.
  **Real PSX notices and real annual reports have not been tried yet**, so import your first real
  files and check the figures. That confirm step exists for exactly this reason.
- The file store was tested, including that data survives a restart. The MongoDB path was never run
  against a live MongoDB.
- Annual reports differ a lot in layout. Anything not found is left blank for you to type.
- The BUY/HOLD/SELL thresholds are simple defaults you can change on each company page.
