#!/usr/bin/env python3
"""Library for formatting and exporting parsed TCGplayer orders."""

import csv
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

import parse_tcgplayer_orders_lib


# TODO: Refactor the agent output formatting code in this module
# (generate_markdown and write_csv_export).
def generate_markdown(
    orders: Sequence[parse_tcgplayer_orders_lib.CardOrder],
    include_set_num: bool,
    account_label: str,
) -> str:
    """Generate a Markdown inventory and spend-split report for card orders.

    Builds summary totals split by game (Riftbound, Magic: The Gathering, and
    mixed orders), aggregated per-game card tables, and an order-by-order
    breakdown.

    Args:
      orders: Sequence of parsed CardOrder records.
      include_set_num: Whether to include a `Set #` column for MTG cards.
      account_label: Account identifier displayed in the report header.

    Returns:
      The complete Markdown report as a string.
    """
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
    date_range = (
        f"{dates[-1]} – {dates[0]}"
        if len(dates) >= 2
        else (dates[0] if dates else "N/A")
    )

    rb_unique = len({it.card_name for it in rb_items})
    mtg_keys = {
        (it.card_name, it.set_num) if include_set_num else (it.card_name, "")
        for it in mtg_items
    }
    mtg_unique = len(mtg_keys)

    lines: list[str] = [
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
        lines.append(
            f"  - **Mixed Orders**: **\\${mixed_spend:,.2f}** ({mixed_orders} orders)"
        )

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
        rb_counts: dict[str, int] = defaultdict(int)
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
            mtg_counts: dict[tuple[str, str], int] = defaultdict(int)
            for it in mtg_items:
                mtg_counts[(it.card_name, it.set_num or "Unknown")] += it.qty
            for name, sn in sorted(mtg_counts):
                safe = name.replace("|", "\\|")
                lines.append(f"| {safe} | {sn} | Amt. {mtg_counts[(name, sn)]} |")
        else:
            lines += ["| Card Name | Amount |", "| --- | --- |"]
            mtg_counts_simple: dict[str, int] = defaultdict(int)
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
            grp: dict[tuple[str, str], int] = defaultdict(int)
            for it in o.items:
                grp[(it.card_name, it.set_num or "—")] += it.qty
            for name, sn in sorted(grp):
                safe = name.replace("|", "\\|")
                amt = (
                    f"Amt. {grp[(name, sn)]} (\\${o.grand_total:,.2f} total)"
                    if len(grp) == 1
                    else f"Amt. {grp[(name, sn)]}"
                )
                lines.append(f"| {safe} | {sn} | {amt} |")
        else:
            lines += ["| Card Name | Amount |", "| --- | --- |"]
            grp_s: dict[str, int] = defaultdict(int)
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


def write_csv_export(
    orders: Sequence[parse_tcgplayer_orders_lib.CardOrder],
    csv_path: Path,
    include_set_num: bool,
) -> None:
    """Write aggregated card inventory counts to a CSV file.

    Creates parent directories if needed and writes columns
    `Game, Card Name, Set #, Quantity` sorted by key.

    Args:
      orders: Sequence of parsed CardOrder records.
      csv_path: Destination path for the CSV file.
      include_set_num: Whether to populate the `Set #` column for MTG cards.
    """
    counts: dict[tuple[str, str, str], int] = defaultdict(int)
    for o in orders:
        for it in o.items:
            sn = it.set_num if (include_set_num and it.game == "Magic") else ""
            counts[(it.game, it.card_name, sn)] += it.qty

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Game", "Card Name", "Set #", "Quantity"])
        for game, name, sn in sorted(counts):
            writer.writerow([game, name, sn, counts[(game, name, sn)]])
