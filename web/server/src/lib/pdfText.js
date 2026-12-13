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

/** How much of the document is actually text. A scanned PDF reads as pages with nothing on them. */
export function textCoverage(pages, minPageChars = 100) {
  return {
    pages: pages.length,
    pagesWithText: pages.filter((p) => p.trim().length >= minPageChars).length,
    chars: pages.reduce((sum, p) => sum + p.trim().length, 0),
  };
}

/**
 * Returns a message explaining why this document cannot be read, or null when it can be.
 * Counting characters alone is not enough: a scanned report often carries one typed page (a cover
 * letter or auditor's note) among dozens of image pages, which is plenty of characters but no
 * figures. What matters is how many PAGES have text.
 */
export function readableTextProblem(pages) {
  const { pages: total, pagesWithText, chars } = textCoverage(pages);
  const advice = 'Figures cannot be read from images, and OCR is not included. '
    + 'Try a text-based PDF (the copy on the company website usually is one), or paste the statement text instead.';
  if (chars < 200) {
    return `No readable text found in this file: it looks like a scanned (image-only) PDF. ${advice}`;
  }
  if (total >= 5 && pagesWithText <= 2) {
    return `Only ${pagesWithText} of ${total} pages contain readable text; the rest are images, so this is a scanned PDF. ${advice}`;
  }
  return null;
}
