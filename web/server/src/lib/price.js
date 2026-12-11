// Reads the current price from the public PSX data portal page for one company.
import * as cheerio from 'cheerio';

const BASE = 'https://dps.psx.com.pk/company';

export async function fetchPrice(ticker, fetchImpl = fetch) {
  const res = await fetchImpl(`${BASE}/${encodeURIComponent(ticker)}`, {
    headers: { 'User-Agent': 'Mozilla/5.0 (PSX Research Desk)' },
    signal: AbortSignal.timeout(15000),
  });
  if (!res.ok) throw new Error(`PSX returned HTTP ${res.status}`);
  const $ = cheerio.load(await res.text());
  const text = $('.quote__close').first().text();
  const match = text.replace(/,/g, '').match(/\d+(?:\.\d+)?/);
  if (!match) throw new Error('Could not find a price on the PSX page');
  const asOf = $('.quote__date').first().text().replace(/\s+/g, ' ').replace(/^\W+/, '').trim() || null;
  return { ticker, price: Number(match[0]), asOf, source: 'dps.psx.com.pk' };
}
