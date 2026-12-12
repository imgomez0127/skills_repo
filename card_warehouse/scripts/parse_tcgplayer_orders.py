#!/usr/bin/env python3
"""Parse TCGplayer Gmail order emails, and optionally resolve MTG set

This script parses TCGPlayer Gmail order emails and generate a Markdown
inventory + spend-split report. The inventory report will also try to
use the Scryfall API to get set-codes for MTG cards.

Requires: beautifulsoup4, lxml, requests (see requirements.txt).
"""

import argparse
from pathlib import Path

import order_export_lib
import parse_tcgplayer_orders_lib


def main() -> int:
    """Parse CLI arguments and run the TCGplayer order report pipeline.

    Reads exported emails, optionally resolves MTG set codes via Scryfall,
    writes the Markdown report (and optional CSV export), and prints a summary
    to stdout.

    Returns:
      Process exit code (0 on success).
    """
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
        "--set_mapping",
        type=Path,
        default=parse_tcgplayer_orders_lib.DEFAULT_SET_MAPPING,
        help=(
            "Optional JSON path mapping TCGplayer set names to MTG set codes "
            "(defaults to set_mapping in the script directory)"
        ),
    )
    ap.add_argument(
        "--cache",
        help="Optional JSON cache path for Scryfall lookups (speeds up repeat runs)",
    )
    ap.add_argument(
        "--request-delay",
        type=float,
        default=None,
        help="Optional delay in seconds before each Scryfall API request (defaults to ScryfallClient's 0.5s; pass 0 to disable)",
    )
    ap.add_argument("--csv", help="Optional CSV export path for aggregated inventory")
    args = ap.parse_args()

    # TODO: Update to call the modular email router once per-vendor parsers
    # (e.g., TCGplayer, CoolStuffInc, etc.) are dynamically dispatched.
    orders = parse_tcgplayer_orders_lib.parse_emails(Path(args.input), open)
    no_items = [o for o in orders if not o.items]

    unresolved: list[str] = []
    if args.scryfall:
        cache_path = Path(args.cache) if args.cache else None
        set_overrides = (
            parse_tcgplayer_orders_lib.load_set_overrides(args.set_mapping)
            if args.set_mapping
            else {}
        )
        client_kwargs: dict[str, object] = {"set_overrides": set_overrides}
        if args.request_delay is not None:
            client_kwargs["request_delay"] = args.request_delay
        with parse_tcgplayer_orders_lib.ScryfallClient(
            **client_kwargs
        ) as scryfall_client:
            scry_map, unresolved = scryfall_client.resolve_set_numbers(
                orders,
                cache_path=cache_path,
            )
        for o in orders:
            for it in o.items:
                if it.game == "Magic":
                    it.set_num = scry_map.get(f"{it.set_name}||{it.card_name}", "Unknown")

    md = order_export_lib.generate_markdown(
        orders, include_set_num=args.scryfall, account_label=args.account
    )
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")

    if args.csv:
        order_export_lib.write_csv_export(
            orders, Path(args.csv), include_set_num=args.scryfall
        )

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
