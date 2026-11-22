#!/usr/bin/env python3
"""OLX.pl price tracker for the top AM4 gaming CPUs.

Searches OLX Poland for each CPU in config.json, filters out junk listings
(wanted ads, bundles, broken parts...), remembers every listing it has seen
and reports new listings and price drops. Uses only the Python standard
library, so there is nothing to install.

Usage:
    python cpu_tracker.py            # check once and print a report
    python cpu_tracker.py --loop     # keep checking every check_interval_minutes
    python cpu_tracker.py --test-notify   # send a test push notification
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
DATA_DIR = ROOT / "data"
STATE_PATH = DATA_DIR / "listings.json"
HISTORY_PATH = DATA_DIR / "price_history.csv"
REPORT_PATH = ROOT / "report.html"

OLX_API = "https://www.olx.pl/api/v1/offers/"
PAGE_SIZE = 50
USER_AGENT = "Mozilla/5.0 (compatible; personal-cpu-price-tracker/1.0)"


def zl(amount: float | None) -> str:
    """Format a PLN amount Polish style, e.g. 1 249 zł."""
    if amount is None:
        return "-"
    return f"{amount:,.0f}".replace(",", " ") + " zł"


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------

@dataclass
class Listing:
    id: str
    cpu: str
    title: str
    url: str
    price: float | None
    currency: str
    negotiable: bool
    condition: str          # "new", "used" or "" when OLX does not say
    city: str
    region: str
    business: bool
    olx_delivery: bool
    created: str

    def price_label(self) -> str:
        if self.price is None:
            return "no price"
        return zl(self.price) + (" (do negocjacji)" if self.negotiable else "")


@dataclass
class Change:
    kind: str               # "new" or "drop"
    listing: Listing
    old_price: float | None = None


@dataclass
class RunResult:
    listings: list[Listing] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def load_config(path: Path = CONFIG_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    if cfg.get("condition", "any") not in ("any", "new", "used"):
        raise SystemExit('config.json: "condition" must be "any", "new" or "used"')
    for cpu in cfg["cpus"]:
        cpu["_match_re"] = re.compile(cpu.get("match") or re.escape(cpu["query"]), re.IGNORECASE)
    return cfg


# --------------------------------------------------------------------------
# OLX API
# --------------------------------------------------------------------------

def fetch_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.5",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_url(query: str, offset: int) -> str:
    params = {
        "offset": offset,
        "limit": PAGE_SIZE,
        "query": query,
        "sort_by": "created_at:desc",
    }
    return OLX_API + "?" + urllib.parse.urlencode(params)


def _param(offer: dict, key: str) -> dict:
    for p in offer.get("params") or []:
        if p.get("key") == key:
            return p.get("value") or {}
    return {}


def parse_offer(offer: dict, cpu_name: str) -> Listing:
    price = _param(offer, "price")
    raw_price = price.get("value")
    try:
        price_value = float(raw_price) if raw_price not in (None, "", 0) else None
    except (TypeError, ValueError):
        price_value = None

    location = offer.get("location") or {}
    delivery = (offer.get("delivery") or {}).get("rock") or {}

    return Listing(
        id=str(offer.get("id")),
        cpu=cpu_name,
        title=(offer.get("title") or "").strip(),
        url=offer.get("url") or "",
        price=price_value,
        currency=price.get("currency") or "PLN",
        negotiable=bool(price.get("negotiable")),
        condition=(_param(offer, "state").get("key") or ""),
        city=((location.get("city") or {}).get("name") or ""),
        region=((location.get("region") or {}).get("name") or ""),
        business=bool(offer.get("business")),
        olx_delivery=bool(delivery.get("active")),
        created=offer.get("created_time") or "",
    )


def is_relevant(listing: Listing, cpu: dict, cfg: dict) -> bool:
    title = listing.title.lower()
    if not cpu["_match_re"].search(title):
        return False
    if any(word.lower() in title for word in cfg.get("exclude_words", [])):
        return False
    if listing.price is None or listing.price < cfg.get("min_price_pln", 0):
        return False
    if listing.currency and listing.currency.upper() not in ("PLN", "ZŁ"):
        return False
    wanted = cfg.get("condition", "any")
    if wanted != "any" and listing.condition and listing.condition != wanted:
        return False
    return True


def search_cpu(cpu: dict, cfg: dict, fetch=fetch_json) -> list[Listing]:
    found: dict[str, Listing] = {}
    for page in range(cfg.get("max_pages_per_cpu", 4)):
        data = fetch(search_url(cpu["query"], page * PAGE_SIZE))
        offers = data.get("data") or []
        for offer in offers:
            listing = parse_offer(offer, cpu["name"])
            if is_relevant(listing, cpu, cfg):
                found[listing.id] = listing
        has_next = bool(((data.get("links") or {}).get("next") or {}).get("href"))
        if len(offers) < PAGE_SIZE or not has_next:
            break
        time.sleep(cfg.get("request_delay_seconds", 2))
    return sorted(found.values(), key=lambda l: l.price or 0)


# --------------------------------------------------------------------------
# State: remembers listings between runs to spot new ones and price drops
# --------------------------------------------------------------------------

def load_state(path: Path | None = None) -> dict:
    path = path or STATE_PATH
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"listings": {}}


def save_state(state: dict, path: Path | None = None) -> None:
    path = path or STATE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    tmp.replace(path)


def update_state(state: dict, listings: list[Listing], now: str,
                 searched_cpus: set[str] | None = None) -> list[Change]:
    """Merge this run's listings into state and return what changed.

    The first time a CPU is tracked nothing counts as "new" for it, so you are
    not flooded with alerts for everything already on OLX. Listings are only
    marked as gone for CPUs whose search actually succeeded this run.
    """
    if searched_cpus is None:
        searched_cpus = {l.cpu for l in listings}
    known_cpus = {k.get("cpu") for k in state["listings"].values()}
    changes: list[Change] = []
    current_ids = set()

    for l in listings:
        current_ids.add(l.id)
        known = state["listings"].get(l.id)
        if known is None:
            state["listings"][l.id] = {
                "cpu": l.cpu, "title": l.title, "url": l.url,
                "first_seen": now, "last_seen": now, "active": True,
                "first_price": l.price, "last_price": l.price, "lowest_price": l.price,
            }
            if l.cpu in known_cpus:
                changes.append(Change("new", l))
            continue

        old_price = known.get("last_price")
        if old_price is not None and l.price is not None and l.price < old_price:
            changes.append(Change("drop", l, old_price))
        known.update({
            "title": l.title, "url": l.url, "last_seen": now, "active": True,
            "last_price": l.price,
            "lowest_price": min(p for p in (known.get("lowest_price"), l.price) if p is not None),
        })
        known.pop("gone_since", None)

    for lid, known in state["listings"].items():
        if lid not in current_ids and known.get("active") and known.get("cpu") in searched_cpus:
            known["active"] = False
            known["gone_since"] = now

    state["last_run"] = now
    return changes


def append_history(listings: list[Listing], now: str, path: Path | None = None) -> None:
    path = path or HISTORY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["checked_at", "cpu", "listing_id", "price_pln", "condition", "city", "title", "url"])
        for l in listings:
            w.writerow([now, l.cpu, l.id, l.price, l.condition, l.city, l.title, l.url])


# --------------------------------------------------------------------------
# Notifications (optional, via ntfy.sh push to your phone)
# --------------------------------------------------------------------------

def should_notify(change: Change, cpu_targets: dict, ncfg: dict) -> bool:
    if change.kind == "new" and not ncfg.get("on_new_listing", True):
        return False
    if change.kind == "drop" and not ncfg.get("on_price_drop", True):
        return False
    if ncfg.get("only_at_or_below_target"):
        target = cpu_targets.get(change.listing.cpu)
        return target is not None and change.listing.price is not None and change.listing.price <= target
    return True


def describe(change: Change, cpu_targets: dict) -> str:
    l = change.listing
    target = cpu_targets.get(l.cpu)
    deal = " [DEAL: at/below target]" if target and l.price and l.price <= target else ""
    if change.kind == "drop":
        head = f"PRICE DROP {l.cpu}: {zl(change.old_price)} -> {zl(l.price)}{deal}"
    else:
        head = f"NEW {l.cpu}: {l.price_label()}{deal}"
    where = ", ".join(x for x in (l.city, l.region) if x)
    return f"{head}\n{l.title}\n{where}\n{l.url}"


def send_ntfy(ncfg: dict, title: str, message: str, click_url: str = "") -> None:
    topic = (ncfg.get("ntfy_topic") or "").strip()
    if not topic:
        return
    server = (ncfg.get("ntfy_server") or "https://ntfy.sh").rstrip("/")
    headers = {"Title": title.encode("ascii", "replace").decode(), "Tags": "computer"}
    if click_url:
        headers["Click"] = click_url
    req = urllib.request.Request(f"{server}/{urllib.parse.quote(topic)}",
                                 data=message.encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=20):
        pass


def notify(changes: list[Change], cfg: dict) -> None:
    ncfg = cfg.get("notify") or {}
    if not (ncfg.get("ntfy_topic") or "").strip():
        return
    targets = {c["name"]: c.get("target_price_pln") for c in cfg["cpus"]}
    for ch in changes:
        if not should_notify(ch, targets, ncfg):
            continue
        title = ("Price drop: " if ch.kind == "drop" else "New on OLX: ") + ch.listing.cpu
        try:
            send_ntfy(ncfg, title, describe(ch, targets), ch.listing.url)
        except (urllib.error.URLError, OSError) as e:
            print(f"  ! could not send notification: {e}", file=sys.stderr)


# --------------------------------------------------------------------------
# Reports
# --------------------------------------------------------------------------

def print_report(result: RunResult, cfg: dict, now: str) -> None:
    targets = {c["name"]: c.get("target_price_pln") for c in cfg["cpus"]}
    print(f"\nOLX CPU tracker - {now}")
    print("=" * 60)
    for cpu in sorted(cfg["cpus"], key=lambda c: c.get("rank", 99)):
        items = [l for l in result.listings if l.cpu == cpu["name"]]
        target = targets.get(cpu["name"])
        print(f"\n#{cpu.get('rank', '?')} {cpu['name']}  -  {len(items)} listing(s), target <= {zl(target)}")
        if not items:
            print("   (nothing right now)")
        for l in items[:5]:
            star = "*" if target and l.price and l.price <= target else " "
            cond = {"new": "nowy", "used": "używany"}.get(l.condition, "?")
            print(f" {star} {l.price_label():<28} {cond:<9} {l.city:<18} {l.url}")
        if len(items) > 5:
            print(f"   ... and {len(items) - 5} more in report.html")

    if result.changes:
        print("\nChanges since last check:")
        for ch in result.changes:
            print("  - " + describe(ch, targets).replace("\n", " | "))
    else:
        print("\nNo new listings or price drops since last check.")
    for err in result.errors:
        print(f"\n! {err}", file=sys.stderr)


def write_html(result: RunResult, cfg: dict, now: str, state: dict, path: Path | None = None) -> None:
    path = path or REPORT_PATH
    targets = {c["name"]: c.get("target_price_pln") for c in cfg["cpus"]}
    changed = {ch.listing.id: ch for ch in result.changes}
    e = html.escape
    sections = []
    for cpu in sorted(cfg["cpus"], key=lambda c: c.get("rank", 99)):
        items = [l for l in result.listings if l.cpu == cpu["name"]]
        target = targets.get(cpu["name"])
        prices = [l.price for l in items if l.price]
        summary = (f"{len(items)} listings · cheapest {zl(min(prices))} · median "
                   f"{zl(sorted(prices)[len(prices) // 2])}" if prices else "No listings right now")
        rows = []
        for l in items:
            known = state["listings"].get(l.id, {})
            badges = []
            if target and l.price and l.price <= target:
                badges.append('<span class="b deal">deal</span>')
            ch = changed.get(l.id)
            if ch and ch.kind == "new":
                badges.append('<span class="b new">new</span>')
            if ch and ch.kind == "drop":
                badges.append(f'<span class="b drop">was {zl(ch.old_price)}</span>')
            cond = {"new": "Nowy", "used": "Używany"}.get(l.condition, "-")
            rows.append(
                f"<tr><td class='p'>{e(l.price_label())}</td>"
                f"<td><a href='{e(l.url)}' target='_blank' rel='noopener'>{e(l.title)}</a> {''.join(badges)}</td>"
                f"<td>{cond}</td><td>{e(l.city)}</td>"
                f"<td>{'Tak' if l.olx_delivery else '-'}</td>"
                f"<td>{e((known.get('first_seen') or '')[:10])}</td></tr>")
        table = ("<table><thead><tr><th>Price</th><th>Listing</th><th>Condition</th><th>City</th>"
                 "<th>OLX delivery</th><th>First seen</th></tr></thead><tbody>"
                 + "".join(rows) + "</tbody></table>") if rows else ""
        sections.append(f"<section><h2>#{cpu.get('rank', '?')} {e(cpu['name'])}</h2>"
                        f"<p class='s'>{e(summary)} · target ≤ {zl(target)}</p>{table}</section>")

    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AM4 CPU Tracker</title>
<style>
:root{{--bg:#f7f7f8;--fg:#1b1b1f;--mut:#6b6b76;--card:#fff;--line:#e4e4e9;--acc:#c0392b;--ok:#1e8449;--new:#2563eb}}
@media (prefers-color-scheme:dark){{:root{{--bg:#141417;--fg:#ececf1;--mut:#9a9aa6;--card:#1d1d22;--line:#2d2d35;--acc:#ff6b5a;--ok:#4ade80;--new:#60a5fa}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif}}
main{{max-width:1100px;margin:0 auto;padding:24px 16px}}
h1{{margin:0 0 4px}} .s{{color:var(--mut);margin:0 0 12px}}
section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin:16px 0;overflow-x:auto}}
h2{{margin:0 0 4px;font-size:18px}} table{{width:100%;border-collapse:collapse}}
th,td{{text-align:left;padding:7px 8px;border-top:1px solid var(--line);vertical-align:top}}
th{{color:var(--mut);font-weight:600;font-size:13px}} td.p{{font-weight:700;white-space:nowrap}}
a{{color:inherit}} .b{{font-size:11px;padding:1px 6px;border-radius:9px;color:#fff;margin-left:4px;white-space:nowrap}}
.deal{{background:var(--ok)}} .new{{background:var(--new)}} .drop{{background:var(--acc)}}
</style></head><body><main>
<h1>AM4 gaming CPU tracker</h1><p class="s">OLX.pl · last checked {e(now)}</p>
{''.join(sections)}
</main></body></html>"""
    path.write_text(page, encoding="utf-8")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def run_once(cfg: dict, fetch=fetch_json) -> RunResult:
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    result = RunResult()
    failed: set[str] = set()
    for i, cpu in enumerate(cfg["cpus"]):
        if i:
            time.sleep(cfg.get("request_delay_seconds", 2))
        try:
            result.listings.extend(search_cpu(cpu, cfg, fetch))
        except (urllib.error.URLError, OSError, ValueError) as e:
            failed.add(cpu["name"])
            msg = f"Could not search OLX for {cpu['name']}: {e}"
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                msg += ("\n  Fix (Mac with Python from python.org): open Finder > Applications > "
                        "Python 3.x and double-click 'Install Certificates.command', then try again.")
            result.errors.append(msg)

    searched = {c["name"] for c in cfg["cpus"]} - failed
    if not searched:
        print_report(result, cfg, now)
        return result

    state = load_state()
    result.changes = update_state(state, result.listings, now, searched)
    save_state(state)
    append_history(result.listings, now)
    write_html(result, cfg, now, state)
    print_report(result, cfg, now)
    print(f"\nFull list: {REPORT_PATH}")
    notify(result.changes, cfg)
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Track OLX.pl prices for top AM4 gaming CPUs.")
    ap.add_argument("--loop", action="store_true", help="keep running, checking every check_interval_minutes")
    ap.add_argument("--test-notify", action="store_true", help="send a test push notification and exit")
    args = ap.parse_args(argv)

    cfg = load_config()
    if args.test_notify:
        ncfg = cfg.get("notify") or {}
        if not (ncfg.get("ntfy_topic") or "").strip():
            print('Set "ntfy_topic" in config.json first.')
            return 1
        send_ntfy(ncfg, "CPU tracker test", "Notifications are working.")
        print("Test notification sent.")
        return 0

    if not args.loop:
        result = run_once(cfg)
        return 1 if result.errors and not result.listings else 0

    interval = max(15, int(cfg.get("check_interval_minutes", 60))) * 60
    while True:
        try:
            run_once(cfg)
        except Exception as e:  # keep the loop alive through odd one-off failures
            print(f"! run failed: {e}", file=sys.stderr)
        print(f"\nNext check in {interval // 60} minutes (Ctrl+C to stop).")
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
