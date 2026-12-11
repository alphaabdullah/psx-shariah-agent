// Turns a PDF file into plain text, one string per page.
//
// A PDF does not store "lines of text". It stores many small fragments, each with an x/y position
// on the page. To get lines back we group fragments that sit at (almost) the same height and then
// order them left to right. That is exactly what a person's eyes do when reading a table row.
//
// No AI and no internet is involved. Scanned PDFs (pictures of pages) have no fragments at all,
// so they come back empty; hasReadableText() lets the API tell the user that clearly.

import { getDocument } from 'pdfjs-dist/legacy/build/pdf.mjs';

const SAME_LINE_TOLERANCE = 2.5; // fragments closer than this (in PDF points) vertically are one line
const WORD_GAP = 1.0; // a gap wider than this between fragments becomes a space

/** Group the fragments of one page into text lines. Exported so it can be tested without a PDF. */
export function fragmentsToLines(fragments) {
  const items = fragments
    .filter((f) => typeof f.str === 'string' && f.str.trim() !== '')
    .map((f) => ({ str: f.str, x: f.transform[4], y: f.transform[5], width: f.width || 0 }))
    .sort((a, b) => b.y - a.y || a.x - b.x);

  const lines = [];
  let current = null;
  for (const item of items) {
    if (!current || Math.abs(current.y - item.y) > SAME_LINE_TOLERANCE) {
      current = { y: item.y, items: [] };
      lines.push(current);
    }
    current.items.push(item);
  }

  return lines.map((line) => {
    line.items.sort((a, b) => a.x - b.x);
    let text = '';
    let previousEnd = null;
    for (const item of line.items) {
      if (previousEnd !== null) {
        const gap = item.x - previousEnd;
        const alreadySpaced = /\s$/.test(text) || /^\s/.test(item.str);
        if (gap > WORD_GAP && !alreadySpaced) text += ' ';
      }
      text += item.str;
      previousEnd = item.x + item.width;
    }
    return text.replace(/\s+/g, ' ').trim();
  });
}

/** Read every page of a PDF. `source` is a Buffer or Uint8Array. Returns an array of page texts. */
export async function extractPages(source, onProgress) {
  // pdf.js wants a plain Uint8Array (not a Node Buffer), so make a copy.
  const data = new Uint8Array(source);
  const task = getDocument({
    data,
    useSystemFonts: true,
    isEvalSupported: false,
    verbosity: 0,
  });
  const pdf = await task.promise;

  const pages = [];
  try {
    for (let n = 1; n <= pdf.numPages; n += 1) {
      const page = await pdf.getPage(n);
      const content = await page.getTextContent();
      pages.push(fragmentsToLines(content.items).join('\n'));
      page.cleanup();
      if (onProgress) onProgress(n, pdf.numPages);
    }
  } finally {
    await task.destroy();
  }
  return pages;
}

/** Pasted text counts as a document; a form-feed character separates pages. */
export function splitPastedText(text) {
  const parts = String(text).split('\f');
  return parts;
}

export function hasReadableText(pages, minChars = 200) {
  return pages.reduce((sum, p) => sum + p.trim().length, 0) >= minChars;
}
