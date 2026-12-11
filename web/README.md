# PSX Research Desk (MERN)

A website for researching Pakistan Stock Exchange companies using documents **you** trust:
the PSX "Re-composition of KMI" notice, and each company's annual and quarterly reports.
You drop in a PDF, the site reads the numbers, **you confirm them**, and it gives a
**BUY / HOLD / SELL / WAIT** checklist view, with every number shown.

It sits next to your Python agent (which stays as it is). It is not financial or Shariah advice.

## Run it (Git Bash)

You need Node 22.13+ (you have v24) and MongoDB (see below).

```bash
cd ~/.gemini/antigravity/scratch/psx-shariah-agent/web
npm run install:all          # once: installs server and client packages

# Try it without a database (data is lost when you stop):
npm run demo                 # then open http://localhost:5000

# Real use, with MongoDB:
cp server/.env.example server/.env     # edit if you use Atlas
npm run build                # builds the website files
npm start                    # then open http://localhost:5000
```

While you are *changing* the code, use two Git Bash windows instead:
`npm run dev:server` in one and `npm run dev:client` in the other, then open http://localhost:5173.

Check everything still works any time: `npm test`.

### MongoDB: local or Atlas?
- **Atlas (free cloud)**: easiest, nothing to install. Create a free cluster, add a database user,
  allow your IP, copy the connection string into `server/.env` as `MONGODB_URI`.
- **Local**: install MongoDB Community Server, leave `MONGODB_URI` as the default.

## How to use it
1. **Shariah list** → choose the PSX notice PDF → check the counts → *Save as current list*.
2. Type a ticker in the top box (e.g. `EFERT`).
3. **Add a report** → pick annual/quarterly → type the period (e.g. `FY2025`) → choose the PDF.
4. Check the table of figures. Fix any wrong number, make sure the **unit** matches the statement
   heading ("Rupees in thousand" = thousand), then *Save*.
5. Enter shares owned (0 if only researching) and the price (or *Get live price*). The verdict updates.

Scanned (image-only) PDFs have no text to read, and OCR is not included. Use a text PDF or paste text.

## What each part is (plain English)

Think of a restaurant.

| Part | In the restaurant | In this project |
|---|---|---|
| **React** (`client/`) | The dining room and menu: what you see and click | Pages, tables, buttons |
| **Express** (`server/src/app.js`, `routes/`) | The waiter: takes your order to the kitchen and brings back the answer | URLs like `/api/dossiers/EFERT` |
| **Node.js** | The building and power the kitchen runs on | Runs the server code (JavaScript outside the browser) |
| **MongoDB** (`store/`, `models/`) | The pantry: where things are kept | Your Shariah list and saved reports |

### Follow one click
You choose an annual report PDF →
1. `AddDocument.jsx` sends the file to the server (`api.js` → `POST /api/reports/extract`).
2. `routes/reports.js` receives it (multer handles file uploads) and calls the kitchen helpers.
3. `lib/pdfText.js` reads the PDF text, `lib/reportExtractor.js` finds lines like "Profit after tax".
4. The answer goes back as JSON; React shows it in an editable table.
5. You press Save → `routes/dossiers.js` → `store/` writes it to MongoDB.
6. Verdict: `lib/verdict.js` scores the checklist and React shows `VerdictCard.jsx`.

### Folder map
```
web/
  server/
    src/index.js        starts the server, connects to MongoDB
    src/app.js          builds the Express app (the "waiter's" rules)
    src/routes/         one file per group of URLs
    src/lib/            the real logic: reading PDFs, KMI parsing, extraction, verdict (no database here)
    src/store/          two ways to keep data: MongoDB (real) and memory (tests/demo)
    src/models/         Mongoose "shapes" of what is stored
    test/               automated tests + sample PDFs
  client/
    src/App.jsx         top bar and which page shows for which address
    src/components/     the pages: Home, Dossier, ShariahList, AddDocument, VerdictCard
    src/api.js          every call to the server, in one place
```

### Good design choices to notice (and copy in your own projects)
- **Logic is separate from the database.** `lib/` never touches MongoDB, so it is easy to test.
- **The server never trusts the browser.** Rupee values are recomputed on the server from the unit.
- **No AI guessing numbers.** Extraction is plain pattern matching, and *you* confirm every figure.
- **Missing data is never a pass or a fail.** It lowers confidence; too little data gives WAIT.
- **Shariah is a gate, not a score.** A non-compliant stock can never be BUY, however good the numbers.

### Learning path through this code
1. `server/src/index.js` → `app.js` → `routes/kmi.js` (Express: routes, middleware, error handler).
2. `server/src/store/memoryStore.js` vs `mongoStore.js` (same methods, two backends).
3. `client/src/api.js` → `components/Home.jsx` (fetch + `useState` + `useEffect`).
4. `components/Dossier.jsx` and `AddDocument.jsx` (forms, controlled inputs, derived data).
5. `server/test/*.test.js` (how the pieces are checked).

## Honest limits
- Tested with generated PDFs that mimic the PSX and annual-report layouts, plus a full browser run.
  **Real PSX notices and real annual reports have not been tried yet**, so import your first real
  files and check the figures. That confirm step exists for exactly this reason.
- The MongoDB code path was not run against a live MongoDB; the memory store runs the same tests.
- Annual reports differ a lot in layout. Anything not found is left blank for you to type.
- The BUY/HOLD/SELL thresholds are simple defaults you can change on each company page.
