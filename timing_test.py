import sys, threading, time
from scrapers.base import ResilientHttpClient
from scrapers.psx_portal import PSXPortalScraper
from scrapers.scs_scraper import SCSTradeScraper
from scrapers.sarmaaya_investify import SarmaayaInvestifyScraper

ticker = (sys.argv[1] if len(sys.argv) > 1 else "EFERT").upper()
http = ResilientHttpClient(cache_dir=".cache/timing_test", timeout_seconds=15, max_retries=1,
                           retry_backoff_seconds=0.5, min_request_interval_seconds=0.75,
                           use_playwright_fallback=False)
psx = PSXPortalScraper(http)
scs = SCSTradeScraper(http)
sar = SarmaayaInvestifyScraper(http)

def timed(label, fn, limit=60):
    box = {}
    def run():
        try:
            box["value"] = fn()
        except Exception as exc:
            box["error"] = f"{type(exc).__name__}: {str(exc)[:110]}"
    start = time.time()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(limit)
    took = time.time() - start
    if t.is_alive():
        print(f"TIMEOUT  {took:5.1f}s  {label}  (still running after {limit}s)")
    elif "error" in box:
        print(f"ERROR    {took:5.1f}s  {label}  -> {box['error']}")
    else:
        v = box.get("value")
        print(f"OK       {took:5.1f}s  {label}  -> {'nothing returned' if v is None else 'got data'}")

print(f"Timing one stock: {ticker}\n")
def psxdata_quote():
    import psxdata
    return psxdata.quote(ticker)
timed("psxdata library quote", psxdata_quote)
timed("PSX dps quote (prices + company page)", lambda: psx._fetch_quote_dps(ticker))
timed("scstrade quote", lambda: scs.fetch_quote(ticker))
timed("sarmaaya quote", lambda: sar.fetch_quote(ticker))
timed("sarmaaya fundamentals", lambda: sar.fetch_shariah_and_fundamentals(ticker))
timed("scstrade fundamentals", lambda: scs.fetch_fundamentals(ticker))
timed("PSX fundamentals fallback", lambda: psx.fetch_fundamentals_fallback(ticker))
timed("PSX KMI index list", lambda: psx.fetch_kmi_constituents())
timed("PSX announcements", lambda: psx.fetch_announcements())
print("\nDone.")
