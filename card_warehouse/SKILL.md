---
name: card-warehouse
description: >-
  Extract, verify, and tabulate Trading Card Game orders (Magic: The Gathering
  and Riftbound: League of Legends TCG) from Team TCGplayer emails across
  connected Gmail accounts, resolve MTG set codes and collector numbers via
  Scryfall (e.g., THB 87), and calculate spend split by game. Use when the user
  asks to audit, inventory, verify, or tabulate TCGplayer card orders from Gmail.
---

# Card Warehouse (TCGplayer Gmail Audit & Inventory)

Audit Team TCGplayer order emails across all connected Gmail accounts, verify
card existence, resolve Magic: The Gathering set codes and collector numbers via
Scryfall, and generate a Markdown inventory with per-game spend totals.

## Prerequisites

- **Read [virtual_env](../virtual_env/SKILL.md) first** to set up the virtual
  environment for this skill using [requirements.txt](./requirements.txt) and
  execute its Python script.
- **Read [os-env-vars](../os-env-vars/SKILL.md)** for OS-specific syntax to set
  environment variables (`AGY_ACCOUNT`).
- The `gmail` plugin CLI must be installed and signed in (use
  `list_plugin_accounts` to discover all connected Gmail accounts).
- Network access to `api.scryfall.com` is required only when `--scryfall` is
  passed.

## Workflow

### 1. Discover Connected Gmail Accounts

Call `list_plugin_accounts` to list every connected Gmail account. Set
`AGY_ACCOUNT` to the target account email before each `gmail` command using the
syntax from [os-env-vars](../os-env-vars/SKILL.md).

### 2. Query TCGplayer Emails Across All Accounts

Search each connected Gmail account for shipped and processed order emails from
Team TCGplayer (with `AGY_ACCOUNT=<email>` set per
[os-env-vars](../os-env-vars/SKILL.md)).

> **Quoting Note**: Avoid inner double quotes (`"`) inside search queries so the
> exact same query works cleanly on both Linux/macOS and Windows `.cmd` shims;
> use Gmail's `subject:(...)` grouping syntax instead.

```text
# Check shipped emails
gmail readonly search 'from:TCGplayer subject:(Your TCGplayer.com order has shipped)' --max 100

# Check processed order confirmations (contain Grand Totals & seller subtotals)
gmail readonly search 'from:TCGplayer subject:(Your TCGplayer.com order has processed)' --max 100
```

> **Why read `has processed` emails for full tabulation?**
> TCGplayer's `"Your TCGplayer.com order ... has shipped."` emails list only
> item quantities and descriptions — **no prices**. The matching
> `"Your TCGplayer.com order ... has processed."` emails contain the full item
> list, per-seller subtotals, and the order **Grand Total**.

### 3. Open & Verify the First Email (When Requested)

If the user asks to verify that the first order's card exists before extracting
the rest:

1. Read the first matching message (with `AGY_ACCOUNT=<email>` set):
   `gmail readonly get <MESSAGE_ID>`
2. Run a quick web search on the card name:
   - **Magic: The Gathering**: verify a related `scryfall.com` result exists.
   - **Riftbound**: verify Riftbound or League of Legends TCG results exist
     (e.g., `riftbound.gg`, `riftboundspoiler.com`, `tcgplayer.com`).
3. Cross-reference the Order Number (e.g., `8D87280E-B60EB8-50DDB`) in Gmail to
   pull its price from the matching `has processed` email.

### 4. Batch-Read All Processed Orders

For each account that has matching TCGplayer orders, fetch the full HTML bodies
in one batch call (with `AGY_ACCOUNT=<email>` set; use `--page-token` if more
than 100 orders exist):

```text
gmail readonly read 'from:TCGplayer subject:(Your TCGplayer.com order has processed)' --max 100
```

Save the UTF-8 output (or use the tool's saved output file path; see
[os-env-vars](../os-env-vars/SKILL.md) for Windows PowerShell UTF-8 redirection
notes).

### 5. Parse Orders, Resolve MTG Set Numbers, and Generate the Report

Run [parse_tcgplayer_orders.py](./scripts/parse_tcgplayer_orders.py) via the
skill's virtual environment (per [virtual_env](../virtual_env/SKILL.md))
against the captured `gmail readonly read` output:

```text
python ./scripts/parse_tcgplayer_orders.py --input <path-to-gmail-read-output.txt> --output <path-to-tcgplayer_card_orders.md> --account <email> --scryfall --cache <optional-path-to-scryfall_map.json>
```

Optional flags:
- Omit `--scryfall` if the user does not need MTG set numbers (`THB 87`, etc.).
- Pass `--csv <path.csv>` to also export a flat CSV (`Game,Card Name,Set #,Quantity`).

### 6. Validate & Present Results

Check the script's stdout summary before replying:

1. Confirm `0-item orders: 0` (every processed order email parsed cleanly).
2. If `--scryfall` was used, confirm `Unresolved Scryfall printings: 0`. If any
   printings are listed as `UNRESOLVED`, resolve them manually against Scryfall
   and add them to the cache JSON or `SET_OVERRIDES`.
3. Present the spend split table (**Riftbound** vs. **Magic: The Gathering**)
   and link the generated Markdown report (or inline the table if it is small).
   Use the standard table format:

```md
| Card Name | Set # | Amount |
| --- | --- | --- |
| Cling to Dust | THB 87 | Amt. 2 |
```
