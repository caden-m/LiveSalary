#!/usr/bin/env python3
"""Reads Google Search Console data for mylivesalary.com through the read-only service account.

Usage:
  python3 build/gsc.py sites                 # list properties the service account can see
  python3 build/gsc.py summary [--days 28]   # totals + top pages, queries, countries, devices
  python3 build/gsc.py pull [--days 90]      # dump page/query/date rows to .gsc/*.csv (git-ignored)
  python3 build/gsc.py sitemaps              # sitemap status as Google sees it

The service-account key stays outside the repo: put its path in .gsc/key_path or set GSC_KEY.
"""
import argparse, csv, datetime as dt, json, os, sys
from pathlib import Path

try:
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
except ImportError:
    sys.exit("google-auth is required: pip3 install google-auth requests")

# Key file location lives in .gsc/key_path (git-ignored) or the GSC_KEY env var; never in the repo.
KEY_PATH_FILE = Path(__file__).resolve().parent.parent / ".gsc" / "key_path"
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
API = "https://searchconsole.googleapis.com/webmasters/v3"
SITE = "sc-domain:mylivesalary.com"
OUT = Path(__file__).resolve().parent.parent / ".gsc"


def session():
    where = os.environ.get("GSC_KEY") or (KEY_PATH_FILE.read_text().strip() if KEY_PATH_FILE.exists() else "")
    key = Path(where).expanduser()
    if not where or not key.exists():
        sys.exit("Key file not found: set GSC_KEY or write its path into .gsc/key_path")
    creds = service_account.Credentials.from_service_account_file(str(key), scopes=SCOPES)
    return AuthorizedSession(creds)


def query(s, body):
    url = f"{API}/sites/{SITE.replace(':', '%3A')}/searchAnalytics/query"
    r = s.post(url, json=body)
    if r.status_code != 200:
        sys.exit(f"API error {r.status_code}: {r.text[:300]}")
    return r.json().get("rows", [])


def date_range(days):
    # Search Console data lags ~2 days.
    end = dt.date.today() - dt.timedelta(days=2)
    return (end - dt.timedelta(days=days - 1)).isoformat(), end.isoformat()


def rows_by(s, dims, start, end, limit=25000):
    out, start_row = [], 0
    while True:
        rows = query(s, {"startDate": start, "endDate": end, "dimensions": dims,
                         "rowLimit": min(limit, 25000), "startRow": start_row})
        out.extend(rows)
        if len(rows) < 25000 or len(out) >= limit:
            return out
        start_row += 25000


def fmt_table(rows, label, n):
    print(f"\n{label:<60} {'clicks':>7} {'impr':>8} {'ctr':>6} {'pos':>5}")
    for r in rows[:n]:
        k = " / ".join(r["keys"])[:60]
        print(f"{k:<60} {r['clicks']:>7.0f} {r['impressions']:>8.0f} {r['ctr']*100:>5.1f}% {r['position']:>5.1f}")


def cmd_sites(s, a):
    r = s.get(f"{API}/sites")
    print(json.dumps(r.json(), indent=2))


def cmd_sitemaps(s, a):
    r = s.get(f"{API}/sites/{SITE.replace(':', '%3A')}/sitemaps")
    for sm in r.json().get("sitemap", []):
        print(sm.get("path"), "| last downloaded:", sm.get("lastDownloaded", "never"),
              "| errors:", sm.get("errors", 0), "| warnings:", sm.get("warnings", 0),
              "| submitted:", sum(int(c.get("submitted", 0)) for c in sm.get("contents", [])),
              "| indexed:", sum(int(c.get("indexed", 0)) for c in sm.get("contents", [])))


def cmd_summary(s, a):
    start, end = date_range(a.days)
    total = query(s, {"startDate": start, "endDate": end})
    print(f"{SITE}  {start} → {end}")
    if not total:
        print("No data yet for this range."); return
    t = total[0]
    print(f"clicks {t['clicks']:.0f} · impressions {t['impressions']:.0f} · CTR {t['ctr']*100:.1f}% · avg position {t['position']:.1f}")
    by_date = rows_by(s, ["date"], start, end)
    print("\nby day:", "  ".join(f"{r['keys'][0][5:]}:{r['clicks']:.0f}/{r['impressions']:.0f}" for r in by_date))
    fmt_table(rows_by(s, ["page"], start, end, 500), "top pages", a.top)
    fmt_table(rows_by(s, ["query"], start, end, 500), "top queries", a.top)
    fmt_table(rows_by(s, ["country"], start, end, 50), "countries", 8)
    fmt_table(rows_by(s, ["device"], start, end, 10), "devices", 3)


def cmd_pull(s, a):
    start, end = date_range(a.days)
    OUT.mkdir(exist_ok=True)
    for dims in (["date"], ["page"], ["query"], ["page", "query"], ["date", "page"]):
        rows = rows_by(s, dims, start, end, limit=100000)
        path = OUT / f"{'-'.join(dims)}_{start}_{end}.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f); w.writerow(dims + ["clicks", "impressions", "ctr", "position"])
            for r in rows:
                w.writerow(r["keys"] + [r["clicks"], r["impressions"], round(r["ctr"], 4), round(r["position"], 2)])
        print(f"{len(rows):>7} rows → {path.relative_to(OUT.parent)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sites"); sub.add_parser("sitemaps")
    sp = sub.add_parser("summary"); sp.add_argument("--days", type=int, default=28); sp.add_argument("--top", type=int, default=20)
    pp = sub.add_parser("pull"); pp.add_argument("--days", type=int, default=90)
    a = p.parse_args()
    {"sites": cmd_sites, "sitemaps": cmd_sitemaps, "summary": cmd_summary, "pull": cmd_pull}[a.cmd](session(), a)
