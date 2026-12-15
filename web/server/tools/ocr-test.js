/**
 * OCR test tool — reads scanned (image-only) PDF pages and prints what it can see.
 *
 * This does not change the app or save anything into it. It exists so you can check, on a real
 * report, whether free offline OCR reads your figures well enough before we build it in.
 *
 *   cd web
 *   npm install @napi-rs/canvas tesseract.js --prefix server
 *
 *   node server/tools/ocr-test.js "/c/Users/You/Downloads/Report.pdf" --find   <- which pages hold figures
 *   node server/tools/ocr-test.js "/c/Users/You/Downloads/Report.pdf" 9-12     <- read those pages properly
 *
 * Options:
 *   --find        scan the whole document quickly and report which pages hold the statements
 *   --dpi 300     render the pages larger before reading (default 200; try 300 if results are poor)
 *   --out FOLDER  where to put the page images and text (default: web/data/ocr-test)
 *
 * For each page it writes a .png (what was read) and a .txt (what it saw), and prints the lines
 * that contain two or more numbers — on a financial statement those are the rows that matter.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const args = process.argv.slice(2);
const flag = (name, fallback) => {
  const i = args.indexOf(`--${name}`);
  return i === -1 ? fallback : args[i + 1];
};
const positional = args.filter((a, i) => !a.startsWith('--') && !String(args[i - 1]).startsWith('--'));
const [pdfPath, pageSpec] = positional;

const findMode = args.includes('--find');
if (!pdfPath || (!pageSpec && !findMode)) {
  console.error('Usage:');
  console.error('  node server/tools/ocr-test.js "/c/Users/You/Downloads/Report.pdf" --find');
  console.error('  node server/tools/ocr-test.js "/c/Users/You/Downloads/Report.pdf" 9-12 [--dpi 300]');
  console.error('\nTip: type the command, then drag the PDF from File Explorer into this window to paste its path.');
  process.exit(1);
}
if (!fs.existsSync(pdfPath)) {
  console.error(`Cannot find that file:\n  ${pdfPath}\nPut the path in "quotes" if it contains spaces.`);
  process.exit(1);
}

/** "9-12" or "9,10,14" or "9" -> [9, 10, 11, 12] */
function parsePages(spec) {
  const out = new Set();
  for (const part of spec.split(',')) {
    const range = part.trim().match(/^(\d+)\s*-\s*(\d+)$/);
    if (range) {
      for (let n = Number(range[1]); n <= Number(range[2]); n += 1) out.add(n);
    } else if (/^\d+$/.test(part.trim())) {
      out.add(Number(part.trim()));
    }
  }
  return [...out].sort((a, b) => a - b);
}

let createCanvas;
let getDocument;
let createWorker;
try {
  ({ createCanvas } = await import('@napi-rs/canvas'));
  ({ getDocument } = await import('pdfjs-dist/legacy/build/pdf.mjs'));
  ({ createWorker } = await import('tesseract.js'));
} catch (err) {
  console.error('\nMissing packages for this test. Install them first:\n');
  console.error('  npm install @napi-rs/canvas tesseract.js --prefix server\n');
  console.error(`(${err.message})`);
  process.exit(1);
}

const here = path.dirname(fileURLToPath(import.meta.url));
const outDir = path.resolve(flag('out', path.join(here, '../../data/ocr-test')));
const dpi = Number(flag('dpi', findMode ? 110 : 200));
const pages = pageSpec ? parsePages(pageSpec) : [];
fs.mkdirSync(outDir, { recursive: true });

console.log(`Opening ${path.basename(pdfPath)}`);

const task = getDocument({ data: new Uint8Array(fs.readFileSync(pdfPath)), verbosity: 0 });
const pdf = await task.promise;

// On the first run this downloads a ~15 MB English language file and keeps it for next time.
// TESSDATA_PATH can point at a folder holding eng.traineddata if the download is blocked.
const langPath = process.env.TESSDATA_PATH;
const worker = await createWorker('eng', 1, {
  logger: () => {},
  ...(langPath ? { langPath, gzip: false } : {}),
});

const started = Date.now();

/** Render one page to an image file and return its path. */
async function renderPage(n, atDpi) {
  const page = await pdf.getPage(n);
  const viewport = page.getViewport({ scale: atDpi / 72 });
  const canvas = createCanvas(Math.ceil(viewport.width), Math.ceil(viewport.height));
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  await page.render({ canvasContext: ctx, viewport, canvas }).promise;
  const file = path.join(outDir, `page-${n}.png`);
  fs.writeFileSync(file, canvas.toBuffer('image/png'));
  return file;
}

const STATEMENT_WORDS = /(statement of|income statement|balance sheet|profit (?:or|and) loss|cash flows?|financial position|comprehensive income)/i;
const countFigures = (lines) => lines.filter((l) => (l.match(/\d[\d,]{2,}/g) || []).length >= 2).length;

if (findMode) {
  console.log(`Scanning all ${pdf.numPages} pages at ${dpi} DPI to find the financial statements.`);
  console.log('This is a quick, rough pass — about a second a page.\n');
  const hits = [];
  for (let n = 1; n <= pdf.numPages; n += 1) {
    const file = await renderPage(n, dpi);
    const { data } = await worker.recognize(file);
    fs.rmSync(file, { force: true });
    const lines = data.text.split('\n').map((l) => l.trim()).filter(Boolean);
    const figures = countFigures(lines);
    const heading = lines.slice(0, 6).find((l) => STATEMENT_WORDS.test(l)) || '';
    if (figures >= 3 || heading) hits.push({ n, figures, heading: heading.slice(0, 55) });
    process.stdout.write(`\r  page ${n} of ${pdf.numPages}   `);
  }
  console.log('\n');
  if (hits.length === 0) {
    console.log('No pages with tables of figures were found. The scan may be too faint, or try --dpi 200.');
  } else {
    // A page with both a statement heading and figures is almost certainly one of the statements.
    const statements = hits.filter((h) => h.heading && h.figures >= 2);
    const others = hits.filter((h) => !statements.includes(h) && h.figures >= 3);

    if (statements.length) {
      console.log('The financial statements look like they are on these pages:\n');
      for (const h of statements) {
        console.log(`  page ${String(h.n).padStart(3)}  ${String(h.figures).padStart(3)} rows of figures  ${h.heading}`);
      }
    }
    if (others.length) {
      console.log(`\nOther pages holding figures (usually the notes): ${others.map((h) => h.n).join(', ')}`);
    }

    const suggest = (statements.length ? statements : others.slice(0, 4)).map((h) => h.n);
    if (suggest.length) {
      console.log(`\nRead those properly with:\n  node server/tools/ocr-test.js "${pdfPath}" ${suggest.join(',')}`);
    }
  }
} else {
  console.log(`Reading ${pages.length} page(s) at ${dpi} DPI. Images and text go to ${outDir}\n`);
  for (const n of pages) {
    if (n < 1 || n > pdf.numPages) {
      console.log(`Page ${n}: this PDF only has ${pdf.numPages} pages, skipping.`);
      continue;
    }
    const imageFile = await renderPage(n, dpi);
    const t0 = Date.now();
    const { data } = await worker.recognize(imageFile);
    const seconds = ((Date.now() - t0) / 1000).toFixed(1);
    const lines = data.text.split('\n').map((l) => l.trim()).filter(Boolean);
    const numberLines = lines.filter((l) => (l.match(/\d[\d,]{2,}/g) || []).length >= 2);
    fs.writeFileSync(path.join(outDir, `page-${n}.txt`), data.text, 'utf8');

    console.log(`===== page ${n} — ${seconds}s, confidence ${Math.round(data.confidence)}%, `
      + `${lines.length} lines, ${numberLines.length} with two or more numbers =====`);
    console.log(numberLines.length ? numberLines.join('\n') : `(no rows with two numbers)\n${lines.slice(0, 3).join('\n')}`);
    console.log('');
  }
}

await worker.terminate();
await task.destroy();

console.log(`Done in ${((Date.now() - started) / 1000).toFixed(1)}s.`);
if (!findMode) {
  console.log(`Full text per page is in ${outDir} — send me a page-N.txt and I can tell you how well it read.`);
}
