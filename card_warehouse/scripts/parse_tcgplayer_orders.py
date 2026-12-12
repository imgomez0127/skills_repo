#!/usr/bin/env python3
"""Parse TCGplayer Gmail order emails, optionally resolve MTG set numbers via Scryfall,
and generate a Markdown inventory + spend-split report.

Requires: beautifulsoup4, lxml, requests (see requirements.txt).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

USER_AGENT = "CardWarehouseTCGplayerParser/1.0"
_SCRYFALL_SESSION: Optional[requests.Session] = None

# TCGplayer set names that differ from Scryfall's canonical set names
SET_OVERRIDES: Dict[str, str] = {
    "commander: bloomburrow": "blc",
    "commander: duskmourn: house of horror": "dsc",
    "commander: final fantasy": "fic",
    "commander: kamigawa: neon dynasty": "nec",
    "commander: march of the machine": "moc",
    "commander: modern horizons 3": "m3c",
    "commander: murders at karlov manor": "mkc",
    "commander: outlaws of thunder junction": "otc",
    "commander: phyrexia: all will one": "onc",
    "commander: phyrexia: all will be one": "onc",
    "commander: the lost caverns of ixalan": "lcc",
    "magic 2012 (m12)": "m12",
    "magic 2013 (m13)": "m13",
    "magic modern event deck": "md1",
    "final fantasy: through the ages": "fca",
    "outlaws of thunder junction: the big score": "big",
    "secret lair drop series": "sld",
    "secret lair showdown": "slp",
    "the list reprints": "plst",
    "the brothers' war: retro frame artifacts": "brr",
    "universes beyond: doctor who": "who",
    "universes beyond: the lord of the rings: tales of middle-earth": "ltr",
    "marvel's spider-man": "spm",
    "mystery booster 2": "mb2",
    "strixhaven: mystical archives": "sta",
    "promo pack: edge of eternities": "peoe",
    "promo pack: innistrad: midnight hunt": "pmid",
    "promo pack: the brothers' war": "pbro",
    "wpn & gateway promos": "pwpn",
    "pro tour promos": "ppro",
}

# Known non-single-card sealed products
SEALED_KEYWORDS = (
    "challenger deck",
    "booster box",
    "booster pack",
    "bundle",
    "commander deck",
    "prerelease pack",
    "starter kit",
)


@dataclass
class OrderItem:
    order_idx: int
    date: str
    grand_total: float
    qty: int
    game: str
    set_name: str
    card_name: str
    condition: str
    set_num: str = ""


@dataclass
class Order:
    num: int
    date: str
    subject: str
    grand_total: float
    items: List[OrderItem] = field(default_factory=list)


def extract_table_rows(body: str) -> List[List[str]]:
    """Extract <tr> rows containing <td>/<th> cell text from email HTML using BeautifulSoup + lxml."""
    soup = BeautifulSoup(body, "lxml")
    rows: List[List[str]] = []
    for tr in soup.select("tr"):
        cells = [
            re.sub(r"\s+", " ", cell.get_text(" ", strip=True)).strip()
            for cell in tr.find_all(["td", "th"], recursive=False)
        ]
        if cells:
            rows.append(cells)
    return rows


def parse_emails(input_path: Path) -> List[Order]:
    """Parse batched `gmail readonly read` output into structured Order records."""
    text = input_path.read_text(encoding="utf-8", errors="replace")
    parts = re.split(r"(?m)^--- Message (\d+) ---\r?$", text)

    # Support single-message files from `gmail readonly get` as well
    if len(parts) < 3:
        parts = ["", "1", text]

    orders: List[Order] = []
    for i in range(1, len(parts), 2):
        num = int(parts[i])
        body = parts[i + 1]

        date_m = re.search(r"(?m)^Date:\s*(.+)$", body)
        date_raw = date_m.group(1).strip() if date_m else ""
        date_short_m = re.search(r"(\d{1,2}\s+\w{3}\s+\d{4})", date_raw)
        date_short = date_short_m.group(1) if date_short_m else date_raw

        subj_m = re.search(r"(?m)^Subject:\s*(.+)$", body)
        subject = subj_m.group(1).strip() if subj_m else ""

        gt_m = re.search(r"(?i)Grand Total:\s*\$?([\d,]+\.\d{2})", body)
        grand_total = float(gt_m.group(1).replace(",", "")) if gt_m else 0.0

        items: List[OrderItem] = []
        for cells in extract_table_rows(body):
            if 2 <= len(cells) <= 4 and cells[0].isdigit() and len(cells[1]) > 3:
                qty = int(cells[0])
                desc = cells[1]
                segs = [s.strip() for s in desc.split(" - ")]
                game = segs[0] if len(segs) >= 1 else "Unknown"
                set_name = segs[1] if len(segs) >= 2 else ""
                if len(segs) >= 4:
                    card_name = " - ".join(segs[2:-1]).strip()
                    condition = segs[-1]
                elif len(segs) == 3:
                    card_name = segs[2]
                    condition = ""
                else:
                    card_name = desc
                    condition = ""

                items.append(
                    OrderItem(
                        order_idx=num,
                        date=date_short,
                        grand_total=grand_total,
                        qty=qty,
                        game=game,
                        set_name=set_name,
                        card_name=card_name,
                        condition=condition,
                    )
                )

        orders.append(
            Order(
                num=num,
                date=date_short,
                subject=subject,
                grand_total=grand_total,
                items=items,
            )
        )

    return orders


def _get_scryfall_session() -> requests.Session:
    global _SCRYFALL_SESSION
    if _SCRYFALL_SESSION is None:
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            }
        )
        _SCRYFALL_SESSION = session
    return _SCRYFALL_SESSION


def scryfall_request(
    url: str,
    payload: Optional[dict] = None,
    params: Optional[dict] = None,
    max_retries: int = 2,
) -> dict:
    """Perform a polite Scryfall API request using requests with 429 Retry-After handling."""
    session = _get_scryfall_session()

    for attempt in range(max_retries + 1):
        time.sleep(0.5)
        if payload is not None:
            resp = session.post(url, json=payload, params=params, timeout=30)
        else:
            resp = session.get(url, params=params, timeout=30)

        if resp.status_code == 429 and attempt < max_retries:
            retry_after = int(resp.headers.get("Retry-After", "65"))
            print(
                f"[Scryfall] Rate limited (429). Sleeping {retry_after}s...",
                file=sys.stderr,
            )
            time.sleep(retry_after)
            continue

        resp.raise_for_status()
        return resp.json()

    raise RuntimeError(f"Scryfall request failed after retries: {url}")


def strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)
    )


def parse_mtg_card_info(
    set_name: str, card_name: str, set_name_to_code: Dict[str, str]
) -> dict:
    low_set = set_name.lower()
    set_code = SET_OVERRIDES.get(low_set) or set_name_to_code.get(low_set)

    explicit_num = None
    variants: List[str] = []
    for val in re.findall(r"\(([^)]+)\)", card_name):
        v = val.strip()
        m = re.match(r"^0*(\d+[a-z]?)$", v, re.IGNORECASE)
        if m:
            explicit_num = m.group(1)
        else:
            variants.append(v.lower())

    clean_name = re.sub(r"\s*\([^)]+\)", "", card_name).strip()
    flavor_name = None
    m_flav = re.match(r"^(.+?)\s+-\s+(.+)$", clean_name)
    if m_flav:
        flavor_name = m_flav.group(1).strip()
        clean_name = m_flav.group(2).strip()

    return {
        "set_code": set_code,
        "clean_name": clean_name,
        "flavor_name": flavor_name,
        "explicit_num": explicit_num,
        "variants": variants,
    }


def pick_best_printing(cards: List[dict], info: dict) -> Optional[dict]:
    if not cards:
        return None
    if len(cards) == 1:
        return cards[0]

    if info["explicit_num"]:
        num = info["explicit_num"]
        matches = [
            c
            for c in cards
            if re.sub(r"^0+", "", c.get("collector_number", "")) == num
            or f"-{num}" in c.get("collector_number", "")
        ]
        if matches:
            return matches[0]

    if info["flavor_name"]:
        fn = info["flavor_name"].lower()
        matches = [c for c in cards if (c.get("flavor_name") or "").lower() == fn]
        if matches:
            cards = matches

    v_str = " ".join(info["variants"])
    wants_borderless = "borderless" in v_str
    wants_showcase = "showcase" in v_str
    wants_retro = "retro" in v_str
    wants_extended = "extended" in v_str
    wants_full_art = "full art" in v_str
    wants_anime = "anime" in v_str
    has_special = any(
        (
            wants_borderless,
            wants_showcase,
            wants_retro,
            wants_extended,
            wants_full_art,
            wants_anime,
        )
    )

    def score_card(c: dict) -> float:
        score = 0.0
        fe = " ".join(c.get("frame_effects") or []).lower()
        pt = " ".join(c.get("promo_types") or []).lower()
        bc = (c.get("border_color") or "").lower()
        fr = (c.get("frame") or "").lower()

        if wants_borderless:
            score += 10 if bc == "borderless" else -5
        if wants_showcase:
            score += 10 if "showcase" in fe else -5
        if wants_retro:
            score += 10 if fr in ("1997", "1993") else -5
        if wants_extended:
            score += 10 if "extendedart" in fe else -5
        if wants_full_art:
            score += 10 if c.get("full_art") else -5
        if wants_anime:
            score += 10 if ("anime" in pt or bc == "borderless") else -5

        if not has_special:
            if (
                bc != "borderless"
                and "showcase" not in fe
                and "extendedart" not in fe
                and not c.get("promo")
                and "boosterfun" not in pt
            ):
                score += 10
            cn = c.get("collector_number", "")
            if cn.isdigit():
                score -= int(cn) / 10000.0
        return score

    return max(cards, key=score_card)


def resolve_scryfall_set_numbers(
    orders: List[Order], cache_path: Optional[Path] = None
) -> Tuple[Dict[str, str], List[str]]:
    """Resolve Magic: The Gathering (Set, CardName) pairs to 'SET NUM' (e.g. 'THB 87')."""
    scry_map: Dict[str, str] = {}
    if cache_path and cache_path.exists():
        scry_map = json.loads(cache_path.read_text(encoding="utf-8"))

    # Collect unique Magic pairs not yet in cache
    pairs: Dict[str, Tuple[str, str]] = {}
    for o in orders:
        for it in o.items:
            if it.game == "Magic":
                key = f"{it.set_name}||{it.card_name}"
                if key not in scry_map:
                    pairs[key] = (it.set_name, it.card_name)

    if not pairs:
        return scry_map, []

    # 1. Fetch Scryfall set list
    sets_resp = scryfall_request("https://api.scryfall.com/sets")
    set_name_to_code = {
        s["name"].lower(): s["code"].lower() for s in sets_resp.get("data", [])
    }

    batchable = []
    need_search = []
    for key, (set_name, card_name) in pairs.items():
        if any(kw in card_name.lower() for kw in SEALED_KEYWORDS):
            scry_map[key] = "N/A (Sealed Product)"
            continue

        info = parse_mtg_card_info(set_name, card_name, set_name_to_code)
        has_variant = bool(info["variants"]) or (info["flavor_name"] is not None)
        sc = info["set_code"]
        if sc and info["explicit_num"] and sc != "plst":
            batchable.append(
                (key, set_name, card_name, info, {"set": sc, "collector_number": info["explicit_num"]})
            )
        elif sc and not has_variant and sc not in ("sld", "plst", "pwpn", "ppro", "slp", "peoe"):
            batchable.append(
                (key, set_name, card_name, info, {"set": sc, "name": info["clean_name"]})
            )
        else:
            need_search.append((key, set_name, card_name, info))

    # 2. Batch lookup via POST /cards/collection (75 per request)
    for idx in range(0, len(batchable), 75):
        chunk = batchable[idx : idx + 75]
        resp = scryfall_request(
            "https://api.scryfall.com/cards/collection",
            payload={"identifiers": [c[4] for c in chunk]},
        )
        by_set_num: Dict[str, dict] = {}
        by_set_name: Dict[str, dict] = {}
        for card in resp.get("data", []):
            sc = card["set"].lower()
            cn = re.sub(r"^0+", "", card["collector_number"])
            by_set_num[f"{sc}||{cn}"] = card
            cname = strip_accents(card["name"]).lower()
            by_set_name[f"{sc}||{cname}"] = card
            if "//" in card["name"]:
                front = strip_accents(card["name"].split("//")[0]).strip().lower()
                by_set_name[f"{sc}||{front}"] = card

        for key, set_name, card_name, info, _ in chunk:
            sc = info["set_code"]
            found = None
            if info["explicit_num"]:
                found = by_set_num.get(f"{sc}||{info['explicit_num']}")
            else:
                found = by_set_name.get(f"{sc}||{strip_accents(info['clean_name']).lower()}")
            if found:
                scry_map[key] = f"{found['set'].upper()} {found['collector_number']}"
            else:
                need_search.append((key, set_name, card_name, info))

    # 3. Search fallback via /cards/named?fuzzy=... -> prints_search_uri
    unresolved: List[str] = []
    for key, set_name, card_name, info in need_search:
        best = None
        try:
            canonical = scryfall_request(
                "https://api.scryfall.com/cards/named",
                params={"fuzzy": info["clean_name"]},
            )
            prints_resp = scryfall_request(canonical["prints_search_uri"])
            prints = prints_resp.get("data", [])

            sc = info["set_code"]
            in_set = [c for c in prints if c["set"].lower() == sc] if sc else []
            if not in_set and sc == "pwpn":
                in_set = [
                    c
                    for c in prints
                    if c["set"].lower() in ("pwpn", "plg21", "pw21", "pw22", "pw23", "pw24")
                    or "wizardsplaynetwork" in (c.get("promo_types") or [])
                ]
            if not in_set and sc == "ppro":
                in_set = [
                    c
                    for c in prints
                    if c["set"].lower() in ("ppro", "pr23", "slp")
                    or "tourney" in (c.get("promo_types") or [])
                ]
            if not in_set and set_name.lower() == "fnm promos":
                in_set = [c for c in prints if "fnm" in (c.get("promo_types") or [])]
            if not in_set and set_name.lower() == "prerelease cards":
                in_set = [c for c in prints if "prerelease" in (c.get("promo_types") or [])]
            if not in_set and sc == "peoe":
                in_set = [
                    c
                    for c in prints
                    if c["set"].lower() in ("peoe", "eoe")
                    and "promopack" in (c.get("promo_types") or [])
                ]

            best = pick_best_printing(in_set or prints, info)
        except Exception:
            best = None

        if best:
            scry_map[key] = f"{best['set'].upper()} {best['collector_number']}"
        else:
            unresolved.append(key)

    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(scry_map, indent=2, sort_keys=True), encoding="utf-8"
        )

    return scry_map, unresolved


def generate_markdown(
    orders: List[Order],
    include_set_num: bool,
    account_label: str,
) -> str:
    all_items = [it for o in orders for it in o.items]
    rb_items = [it for it in all_items if it.game.lower().startswith("riftbound")]
    mtg_items = [it for it in all_items if it.game == "Magic"]

    # Spend split by game per order
    rb_spend = mtg_spend = mixed_spend = 0.0
    rb_orders = mtg_orders = mixed_orders = 0
    for o in orders:
        has_rb = any(it.game.lower().startswith("riftbound") for it in o.items)
        has_mtg = any(it.game == "Magic" for it in o.items)
        if has_rb and has_mtg:
            mixed_spend += o.grand_total
            mixed_orders += 1
        elif has_rb:
            rb_spend += o.grand_total
            rb_orders += 1
        elif has_mtg:
            mtg_spend += o.grand_total
            mtg_orders += 1
    total_spend = rb_spend + mtg_spend + mixed_spend

    dates = [o.date for o in orders if o.date]
    date_range = f"{dates[-1]} – {dates[0]}" if len(dates) >= 2 else (dates[0] if dates else "N/A")

    rb_unique = len({it.card_name for it in rb_items})
    mtg_keys = {
        (it.card_name, it.set_num) if include_set_num else (it.card_name, "")
        for it in mtg_items
    }
    mtg_unique = len(mtg_keys)

    lines: List[str] = [
        "# TCGplayer Order History — Complete Card Table",
        "",
        f"- **Account**: `{account_label}`",
        f"- **Date Range**: {date_range} (**{len(orders)} orders**)",
        (
            f"- **Total Cards Ordered**: **{sum(it.qty for it in all_items)}** "
            f"({sum(it.qty for it in rb_items)} Riftbound across {rb_unique} unique cards; "
            f"{sum(it.qty for it in mtg_items)} Magic: The Gathering across {mtg_unique} unique printings)"
        ),
        f"- **Total Spend (Sum of Order Grand Totals)**: **\\${total_spend:,.2f}** ({mixed_orders} mixed orders)",
        f"  - **Riftbound**: **\\${rb_spend:,.2f}** ({rb_orders} orders, {sum(it.qty for it in rb_items)} cards)",
        f"  - **Magic: The Gathering**: **\\${mtg_spend:,.2f}** ({mtg_orders} orders, {sum(it.qty for it in mtg_items)} cards)",
    ]
    if mixed_orders:
        lines.append(f"  - **Mixed Orders**: **\\${mixed_spend:,.2f}** ({mixed_orders} orders)")

    lines += [
        "",
        "> [!NOTE]",
        "> TCGplayer shipping emails list card quantities and descriptions without prices. "
        "Order confirmation emails (`... has processed.`) include the **Grand Total** and **per-seller subtotals**, "
        "not individual per-card unit prices (except for single-card orders).",
        "",
    ]

    # Riftbound table
    if rb_items:
        lines += [
            f"## Riftbound: League of Legends Trading Card Game ({sum(it.qty for it in rb_items)} cards, {rb_unique} unique)",
            "",
            "| Card Name | Amount |",
            "| --- | --- |",
        ]
        rb_counts: Dict[str, int] = defaultdict(int)
        for it in rb_items:
            rb_counts[it.card_name] += it.qty
        for name in sorted(rb_counts):
            safe = name.replace("|", "\\|")
            lines.append(f"| {safe} | Amt. {rb_counts[name]} |")
        lines.append("")

    # Magic table
    if mtg_items:
        lines.append(
            f"## Magic: The Gathering ({sum(it.qty for it in mtg_items)} cards, {mtg_unique} unique printings)"
        )
        lines.append("")
        if include_set_num:
            lines += ["| Card Name | Set # | Amount |", "| --- | --- | --- |"]
            mtg_counts: Dict[Tuple[str, str], int] = defaultdict(int)
            for it in mtg_items:
                mtg_counts[(it.card_name, it.set_num or "Unknown")] += it.qty
            for (name, sn) in sorted(mtg_counts):
                safe = name.replace("|", "\\|")
                lines.append(f"| {safe} | {sn} | Amt. {mtg_counts[(name, sn)]} |")
        else:
            lines += ["| Card Name | Amount |", "| --- | --- |"]
            mtg_counts_simple: Dict[str, int] = defaultdict(int)
            for it in mtg_items:
                mtg_counts_simple[it.card_name] += it.qty
            for name in sorted(mtg_counts_simple):
                safe = name.replace("|", "\\|")
                lines.append(f"| {safe} | Amt. {mtg_counts_simple[name]} |")
        lines.append("")

    # Order-by-Order Breakdown
    lines += ["## Order-by-Order Breakdown (with Order Prices)", ""]
    for o in orders:
        o_qty = sum(it.qty for it in o.items)
        has_magic = any(it.game == "Magic" for it in o.items)
        lines.append(
            f"### Order #{o.num} — {o.date} — Grand Total: \\${o.grand_total:,.2f} ({o_qty} cards)"
        )
        lines.append("")
        if include_set_num and has_magic:
            lines += ["| Card Name | Set # | Amount |", "| --- | --- | --- |"]
            grp: Dict[Tuple[str, str], int] = defaultdict(int)
            for it in o.items:
                grp[(it.card_name, it.set_num or "—")] += it.qty
            for (name, sn) in sorted(grp):
                safe = name.replace("|", "\\|")
                amt = (
                    f"Amt. {grp[(name, sn)]} (\\${o.grand_total:,.2f} total)"
                    if len(grp) == 1
                    else f"Amt. {grp[(name, sn)]}"
                )
                lines.append(f"| {safe} | {sn} | {amt} |")
        else:
            lines += ["| Card Name | Amount |", "| --- | --- |"]
            grp_s: Dict[str, int] = defaultdict(int)
            for it in o.items:
                grp_s[it.card_name] += it.qty
            for name in sorted(grp_s):
                safe = name.replace("|", "\\|")
                amt = (
                    f"Amt. {grp_s[name]} (\\${o.grand_total:,.2f} total)"
                    if len(grp_s) == 1
                    else f"Amt. {grp_s[name]}"
                )
                lines.append(f"| {safe} | {amt} |")
        lines.append("")

    return "\n".join(lines)


def write_csv_export(orders: List[Order], csv_path: Path, include_set_num: bool) -> None:
    counts: Dict[Tuple[str, str, str], int] = defaultdict(int)
    for o in orders:
        for it in o.items:
            sn = it.set_num if (include_set_num and it.game == "Magic") else ""
            counts[(it.game, it.card_name, sn)] += it.qty

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Game", "Card Name", "Set #", "Quantity"])
        for (game, name, sn) in sorted(counts):
            writer.writerow([game, name, sn, counts[(game, name, sn)]])


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Parse TCGplayer Gmail orders into a Markdown card warehouse report."
    )
    ap.add_argument("--input", required=True, help="Path to `gmail readonly read` output file")
    ap.add_argument("--output", required=True, help="Path to output Markdown report")
    ap.add_argument("--account", default="Gmail", help="Account label for report header")
    ap.add_argument(
        "--scryfall",
        action="store_true",
        help="Resolve Magic: The Gathering set codes and collector numbers via Scryfall API",
    )
    ap.add_argument(
        "--cache",
        help="Optional JSON cache path for Scryfall lookups (speeds up repeat runs)",
    )
    ap.add_argument("--csv", help="Optional CSV export path for aggregated inventory")
    args = ap.parse_args()

    orders = parse_emails(Path(args.input))
    no_items = [o for o in orders if not o.items]

    unresolved: List[str] = []
    if args.scryfall:
        cache_path = Path(args.cache) if args.cache else None
        scry_map, unresolved = resolve_scryfall_set_numbers(orders, cache_path=cache_path)
        for o in orders:
            for it in o.items:
                if it.game == "Magic":
                    it.set_num = scry_map.get(f"{it.set_name}||{it.card_name}", "Unknown")

    md = generate_markdown(orders, include_set_num=args.scryfall, account_label=args.account)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")

    if args.csv:
        write_csv_export(orders, Path(args.csv), include_set_num=args.scryfall)

    total_cards = sum(it.qty for o in orders for it in o.items)
    rb_spend = sum(
        o.grand_total
        for o in orders
        if any(it.game.lower().startswith("riftbound") for it in o.items)
        and not any(it.game == "Magic" for it in o.items)
    )
    mtg_spend = sum(
        o.grand_total
        for o in orders
        if any(it.game == "Magic" for it in o.items)
        and not any(it.game.lower().startswith("riftbound") for it in o.items)
    )

    print(f"Orders parsed: {len(orders)} (0-item orders: {len(no_items)})")
    print(f"Total cards: {total_cards}")
    print(f"Spend — Riftbound: ${rb_spend:,.2f} | MTG: ${mtg_spend:,.2f}")
    if args.scryfall:
        print(f"Unresolved Scryfall printings: {len(unresolved)}")
        for u in unresolved:
            print(f"  UNRESOLVED: {u}")
    print(f"Wrote Markdown report to: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
