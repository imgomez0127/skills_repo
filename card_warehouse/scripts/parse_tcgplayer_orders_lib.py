#!/usr/bin/env python3
"""Library for parsing TCGplayer orders."""

import itertools
import json
import re
import sys
import time
import unicodedata
from collections.abc import Mapping, MutableMapping, Sequence
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
)
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

import requests
from bs4 import BeautifulSoup


_USER_AGENT = "CardWarehouseTCGplayerParser/1.0"
_CONTEXT_MANAGER = AbstractAsyncContextManager | AbstractContextManager
DEFAULT_SET_MAPPING = Path(__file__).resolve().parent / "set_mapping"


def load_set_overrides(
    path: Path | str = DEFAULT_SET_MAPPING,
) -> MutableMapping[str, str]:
    """Load Set code mapping from TCGplayer set names to MTG set codes.

    If the product is a sealed product the mapping will resolve to
    'N/A (Sealed Product)'.

    Args:
      path: File path to the override mapping. Defaults to `set_mapping` in
        this module's directory.

    Returns:
      A mapping from lowercased set name to override.
    """
    raw_mapping: Mapping[str, str] = json.loads(
        Path(path).read_text(encoding="utf-8")
    )
    return {k.lower(): v for k, v in raw_mapping.items()}


@dataclass
class Card:
    """Card from an Order"""
    qty: int
    game: str
    set_name: str
    card_name: str
    condition: str
    set_num: str = ""


@dataclass
class CardOrder:
    """Card Order from an Email."""

    date: str
    subject: str
    grand_total: float
    items: list[Card] = field(default_factory=list)
    num: int = 0


def _parse_date(email_body: str) -> str:
    """Gets reported date from an email."""
    date_match = re.search(r"(?m)^Date:\s*(.+)$", email_body)
    date_raw = date_match.group(1).strip() if date_match else ""
    date_short = re.search(r"(\d{1,2}\s+\w{3}\s+\d{4})", date_raw)
    return date_short.group(1) if date_short else date_raw


def _parse_subject(email_body: str) -> str:
    """Gets the subject line from an email."""
    subject_line_match = re.search(r"(?m)^Subject:\s*(.+)$", email_body)
    return subject_line_match.group(1).strip() if subject_line_match else ""


def _parse_total(email_body: str) -> float:
    """Gets price total from an email."""
    total_match = re.search(
        r"(?i)Grand Total:\s*\$?([\d,]+\.\d{2})", email_body
    )
    return float(total_match.group(1).replace(",", "")) if total_match else 0.0


def get_card_info(card_order_row: Sequence[str]) -> Card | None:
    """Get Item from a TCGplayer email.

    Kind of hacky, but any string parsing is relatively hacky.
    but TCGplayer emails are of the format
    | Qty | Desc     |
    | X   | Card Name|
    So this just checks if the row has enough columns that the first
    card column is an int to indicate the amount and assumes the
    rest of the structure is correct.

    Args:
        card_order_row: Row from the card order.

    Returns:
        OrderItem from the row
    """
    if 2 <= len(card_order_row) <= 4 and card_order_row[0].isdigit():
        qty = int(card_order_row[0])
        desc = card_order_row[1]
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
        return Card(
                    qty=qty,
                    game=game,
                    set_name=set_name,
                    card_name=card_name,
                    condition=condition,
                )


def _extract_table_rows(body: str) -> list[list[str]]:
    """Extract table row cell text from email HTML.

    Parses `<tr>` elements using BeautifulSoup with lxml and normalizes
    whitespace within each direct `<td>` and `<th>` child cell.

    Args:
      body: Raw HTML or email message body string.

    Returns:
      A list of non-empty rows, where each row is a list of cell text strings.
    """
    soup = BeautifulSoup(body, "lxml")
    rows: list[list[str]] = []
    for tr in soup.select("tr"):
        cells = [
            re.sub(r"\s+", " ", cell.get_text(" ", strip=True)).strip()
            for cell in tr.find_all(["td", "th"], recursive=False)
        ]
        if cells:
            rows.append(cells)
    return rows


# TODO: Make email parsing modular so multiple vendor parsers can be loaded
# dynamically based on email source (e.g., TCGplayer, CoolStuffInc, etc.):
# add a top-level function that parses the email first and dynamically calls
# the respective website parser.
def parse_emails(
        input_path: Path,
        file_opener: _CONTEXT_MANAGER
) -> list[CardOrder]:
    """Parse batched Gmail email output into structured CardOrder records.

    Supports both multi-message `gmail readonly read` dumps separated by
    `--- Message N ---` headers and single-message `gmail readonly get` files.

    Args:
      input_path: Path to the text file containing exported Gmail messages.

    Returns:
      A list of parsed CardOrder instances.
    """
    with file_opener(input_path, "r", encoding="utf-8") as f:
        text = f.read()
    parts = re.split(r"(?m)^--- Message (\d+) ---\r?$", text)

    # Support single-message files from `gmail readonly get` as well
    if len(parts) < 3:
        parts = ["", "1", text]

    orders: list[CardOrder] = []
    for num, body in itertools.batched(parts[1:], n=2):
        date = _parse_date(body)
        subject = _parse_subject(body)
        total = _parse_total(body)

        cards: list[Card] = []
        for row in _extract_table_rows(body):
            if card := get_card_info(row):
                cards.append(card)
        orders.append(
            CardOrder(
                num=int(num),
                date=date,
                subject=subject,
                grand_total=total,
                items=cards,
            )
        )

    return orders


# TODO: Review and refactor ScryfallClient (remaining unrefactored parsing and
# Scryfall lookup logic).
class ScryfallClient:
    """Client for resolving Magic: The Gathering card printings via Scryfall.

    Maintains a persistent `requests.Session` configured with Scryfall's
    required headers and caches the Scryfall set list for the lifetime of the
    instance so repeated lookups reuse connections and metadata.
    """

    def __init__(
        self,
        user_agent: str = _USER_AGENT,
        timeout: float = 30.0,
        request_delay: float = 0.5,
        session: requests.Session | None = None,
        set_overrides: Mapping[str, str] | None = None,
    ) -> None:
        """Initialize a ScryfallClient with a reusable HTTP session.

        Args:
          user_agent: User-Agent header value sent with Scryfall requests.
          timeout: Request timeout in seconds.
          request_delay: Optional seconds to sleep before each request for rate
            limiting. Pass None or 0 to disable delaying between requests.
          session: Optional existing requests.Session to reuse.
          set_overrides: Optional mapping of lowercased TCGplayer set names to
            MTG set codes (or `'N/A (Sealed Product)'`).
        """
        self._user_agent = user_agent
        self._timeout = timeout
        self._request_delay = request_delay
        self._set_overrides: Mapping[str, str] = set_overrides or {}
        self._set_name_to_code: dict[str, str] | None = None
        self._session = session if session is not None else requests.Session()
        self._session.headers.update(
            {
                "User-Agent": self._user_agent,
                "Accept": "application/json",
            }
        )

    def request(
        self,
        url: str,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        max_retries: int = 2,
    ) -> dict[str, Any]:
        """Perform a rate-limited Scryfall API request with 429 retry handling.

        Sends a POST request when `payload` is provided, otherwise sends a GET
        request. Sleeps briefly before each attempt and honors the `Retry-After`
        header on HTTP 429 responses.

        Args:
          url: Full Scryfall API endpoint URL.
          payload: Optional JSON body for POST requests.
          params: Optional query parameters for the request.
          max_retries: Maximum number of retries on HTTP 429 responses.

        Returns:
          The parsed JSON response as a dictionary.

        Raises:
          requests.HTTPError: If the request returns a non-retried error status.
          RuntimeError: If the request still fails after all retry attempts.
        """
        for attempt in range(max_retries + 1):
            if self._request_delay > 0:
                time.sleep(self._request_delay)
            if payload is not None:
                resp = self._session.post(
                    url, json=payload, params=params, timeout=self._timeout
                )
            else:
                resp = self._session.get(
                    url, params=params, timeout=self._timeout
                )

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

    def resolve_set_numbers(
        self,
        orders: Sequence[CardOrder],
        cache_path: Path | None = None,
        set_overrides: Mapping[str, str] | None = None,
    ) -> tuple[dict[str, str], list[str]]:
        """Resolve Magic: The Gathering (set, card) pairs to Scryfall 'SET NUM' codes.

        Uses an optional JSON cache, batch lookups via `/cards/collection`, and
        fuzzy-name search fallbacks via `/cards/named` for variants and promos.

        Args:
          orders: Parsed card orders containing items to resolve.
          cache_path: Optional path to a JSON file used to read and persist
            resolved `set_name||card_name` mappings.
          set_overrides: Optional mapping of lowercased TCGplayer set names to
            MTG set codes (or `'N/A (Sealed Product)'`). Defaults to the
            client's configured `set_overrides`.

        Returns:
          A tuple `(scry_map, unresolved)` where `scry_map` maps
          `"{set_name}||{card_name}"` to `"{SET} {collector_number}"` strings
          and `unresolved` lists keys that could not be matched.
        """
        scry_map: dict[str, str] = {}
        if cache_path and cache_path.exists():
            scry_map = json.loads(cache_path.read_text(encoding="utf-8"))

        overrides = (
            set_overrides if set_overrides is not None else self._set_overrides
        )

        # Collect unique Magic pairs not yet in cache
        pairs: dict[str, tuple[str, str]] = {}
        for o in orders:
            for it in o.items:
                if it.game == "Magic":
                    key = f"{it.set_name}||{it.card_name}"
                    if key not in scry_map:
                        pairs[key] = (it.set_name, it.card_name)

        if not pairs:
            return scry_map, []

        # 1. Fetch (or reuse cached) Scryfall set list
        set_name_to_code = self._get_set_name_to_code()

        batchable: list[
            tuple[str, str, str, dict[str, Any], dict[str, str]]
        ] = []
        need_search: list[tuple[str, str, str, dict[str, Any]]] = []
        for key, (set_name, card_name) in pairs.items():
            info = self._parse_mtg_card_info(
                set_name, card_name, set_name_to_code, overrides
            )
            has_variant = bool(info["variants"]) or (
                info["flavor_name"] is not None
            )
            sc = info["set_code"]
            if sc == "N/A (Sealed Product)":
                scry_map[key] = sc
            elif sc and info["explicit_num"] and sc != "plst":
                batchable.append(
                    (
                        key,
                        set_name,
                        card_name,
                        info,
                        {"set": sc, "collector_number": info["explicit_num"]},
                    )
                )
            elif sc and not has_variant and sc not in (
                "sld",
                "plst",
                "pwpn",
                "ppro",
                "slp",
                "peoe",
            ):
                batchable.append(
                    (
                        key,
                        set_name,
                        card_name,
                        info,
                        {"set": sc, "name": info["clean_name"]},
                    )
                )
            else:
                need_search.append((key, set_name, card_name, info))

        # 2. Batch lookup via POST /cards/collection (75 per request)
        need_search.extend(self._batch_lookup_cards(batchable, scry_map))

        # 3. Search fallback via /cards/named?fuzzy=... -> prints_search_uri
        unresolved: list[str] = []
        for key, set_name, _card_name, info in need_search:
            best = self._search_card_printing(set_name, info)
            if best:
                scry_map[key] = (
                    f"{best['set'].upper()} {best['collector_number']}"
                )
            else:
                unresolved.append(key)

        if cache_path:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps(scry_map, indent=2, sort_keys=True),
                encoding="utf-8",
            )

        return scry_map, unresolved

    def close(self) -> None:
        """Close the underlying requests.Session."""
        self._session.close()

    def __enter__(self) -> Self:
        """Enter the context manager and return this client."""
        return self

    def __exit__(self, *_: object) -> None:
        """Exit the context manager and close the underlying session."""
        self.close()

    def _get_set_name_to_code(self) -> dict[str, str]:
        """Fetch and cache the lowercased Scryfall set-name-to-code mapping.

        Returns:
          A dictionary mapping lowercased Scryfall set names to set codes.
        """
        if self._set_name_to_code is None:
            sets_resp = self.request("https://api.scryfall.com/sets")
            self._set_name_to_code = {
                s["name"].lower(): s["code"].lower()
                for s in sets_resp.get("data", [])
            }
        return self._set_name_to_code

    def _batch_lookup_cards(
        self,
        batchable: Sequence[
            tuple[str, str, str, dict[str, Any], dict[str, str]]
        ],
        scry_map: MutableMapping[str, str],
    ) -> list[tuple[str, str, str, dict[str, Any]]]:
        """Resolve cards in batches of 75 via Scryfall's `/cards/collection`.

        Args:
          batchable: Sequence of `(key, set_name, card_name, info, identifier)`
            tuples eligible for collection batch lookup.
          scry_map: Mutable mapping populated in-place for matched cards.

        Returns:
          A list of `(key, set_name, card_name, info)` tuples that were not
          matched and need search fallback.
        """
        unmatched: list[tuple[str, str, str, dict[str, Any]]] = []
        for idx in range(0, len(batchable), 75):
            chunk = batchable[idx : idx + 75]
            resp = self.request(
                "https://api.scryfall.com/cards/collection",
                payload={"identifiers": [c[4] for c in chunk]},
            )
            by_set_num: dict[str, dict[str, Any]] = {}
            by_set_name: dict[str, dict[str, Any]] = {}
            for card in resp.get("data", []):
                sc = card["set"].lower()
                cn = re.sub(r"^0+", "", card["collector_number"])
                by_set_num[f"{sc}||{cn}"] = card
                cname = self._strip_accents(card["name"]).lower()
                by_set_name[f"{sc}||{cname}"] = card
                if "//" in card["name"]:
                    front = (
                        self._strip_accents(card["name"].split("//")[0])
                        .strip()
                        .lower()
                    )
                    by_set_name[f"{sc}||{front}"] = card

            for key, set_name, card_name, info, _ in chunk:
                sc = info["set_code"]
                if info["explicit_num"]:
                    found = by_set_num.get(f"{sc}||{info['explicit_num']}")
                else:
                    clean_lower = self._strip_accents(
                        info["clean_name"]
                    ).lower()
                    found = by_set_name.get(f"{sc}||{clean_lower}")
                if found:
                    scry_map[key] = (
                        f"{found['set'].upper()} {found['collector_number']}"
                    )
                else:
                    unmatched.append((key, set_name, card_name, info))

        return unmatched

    def _search_card_printing(
        self,
        set_name: str,
        info: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        """Resolve a single card via fuzzy-name lookup and printings search.

        Args:
          set_name: Original TCGplayer set name.
          info: Parsed card metadata dictionary from `_parse_mtg_card_info`.

        Returns:
          The best-matching Scryfall card dictionary, or None if lookup fails.
        """
        try:
            canonical = self.request(
                "https://api.scryfall.com/cards/named",
                params={"fuzzy": info["clean_name"]},
            )
            prints_resp = self.request(canonical["prints_search_uri"])
            prints = prints_resp.get("data", [])
            in_set = self._filter_prints_by_set(
                prints, set_name, info["set_code"]
            )
            return self._pick_best_printing(in_set or prints, info)
        except Exception:
            return None

    @staticmethod
    def _filter_prints_by_set(
        prints: Sequence[dict[str, Any]],
        set_name: str,
        set_code: str | None,
    ) -> list[dict[str, Any]]:
        """Filter candidate printings to those matching a target set or promo.

        Args:
          prints: Candidate Scryfall card printing dictionaries.
          set_name: Original TCGplayer set name.
          set_code: Resolved lowercased Scryfall set code, if known.

        Returns:
          Filtered list of printings matching the target set or promo category.
        """
        in_set = (
            [c for c in prints if c["set"].lower() == set_code]
            if set_code
            else []
        )
        if not in_set and set_code == "pwpn":
            in_set = [
                c
                for c in prints
                if c["set"].lower()
                in ("pwpn", "plg21", "pw21", "pw22", "pw23", "pw24")
                or "wizardsplaynetwork" in (c.get("promo_types") or [])
            ]
        if not in_set and set_code == "ppro":
            in_set = [
                c
                for c in prints
                if c["set"].lower() in ("ppro", "pr23", "slp")
                or "tourney" in (c.get("promo_types") or [])
            ]
        if not in_set and set_name.lower() == "fnm promos":
            in_set = [
                c for c in prints if "fnm" in (c.get("promo_types") or [])
            ]
        if not in_set and set_name.lower() == "prerelease cards":
            in_set = [
                c
                for c in prints
                if "prerelease" in (c.get("promo_types") or [])
            ]
        if not in_set and set_code == "peoe":
            in_set = [
                c
                for c in prints
                if c["set"].lower() in ("peoe", "eoe")
                and "promopack" in (c.get("promo_types") or [])
            ]
        return in_set

    @staticmethod
    def _strip_accents(s: str) -> str:
        """Remove diacritical marks from a string using NFKD normalization.

        Args:
          s: Input string to normalize.

        Returns:
          The string with combining accent characters stripped.
        """
        return "".join(
            c
            for c in unicodedata.normalize("NFKD", s)
            if not unicodedata.combining(c)
        )

    @staticmethod
    def _parse_mtg_card_info(
        set_name: str,
        card_name: str,
        set_name_to_code: Mapping[str, str],
        set_overrides: Mapping[str, str],
    ) -> dict[str, Any]:
        """Extract normalized MTG lookup fields from TCGplayer set and card names.

        Resolves the Scryfall set code (checking overrides before the Scryfall
        set map), parses parenthesized collector numbers and treatment variants,
        and splits out any flavor name prefix.

        Args:
          set_name: Set name as listed by TCGplayer.
          card_name: Card name string as listed by TCGplayer, possibly including
            parenthesized collector numbers, variants, or a flavor name prefix.
          set_name_to_code: Mapping of lowercased Scryfall set names to set
            codes.
          set_overrides: Mapping of lowercased TCGplayer set names to override
            set codes.

        Returns:
          A dictionary containing `set_code`, `clean_name`, `flavor_name`,
          `explicit_num`, and `variants`.
        """
        low_set = set_name.lower()
        set_code = set_overrides.get(low_set) or set_name_to_code.get(low_set)

        explicit_num: str | None = None
        variants: list[str] = []
        for val in re.findall(r"\(([^)]+)\)", card_name):
            v = val.strip()
            m = re.match(r"^0*(\d+[a-z]?)$", v, re.IGNORECASE)
            if m:
                explicit_num = m.group(1)
            else:
                variants.append(v.lower())

        clean_name = re.sub(r"\s*\([^)]+\)", "", card_name).strip()
        flavor_name: str | None = None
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

    @staticmethod
    def _score_card(
        card: Mapping[str, Any], variants: Sequence[str]
    ) -> float:
        """Score a candidate printing against requested card variants.

        Args:
          card: Candidate Scryfall card dictionary.
          variants: Lowercased variant strings parsed from the card name.

        Returns:
          Numeric score where higher values indicate a better match.
        """
        v_str = " ".join(variants)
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

        score = 0.0
        fe = " ".join(card.get("frame_effects") or []).lower()
        pt = " ".join(card.get("promo_types") or []).lower()
        bc = (card.get("border_color") or "").lower()
        fr = (card.get("frame") or "").lower()

        if wants_borderless:
            score += 10 if bc == "borderless" else -5
        if wants_showcase:
            score += 10 if "showcase" in fe else -5
        if wants_retro:
            score += 10 if fr in ("1997", "1993") else -5
        if wants_extended:
            score += 10 if "extendedart" in fe else -5
        if wants_full_art:
            score += 10 if card.get("full_art") else -5
        if wants_anime:
            score += 10 if ("anime" in pt or bc == "borderless") else -5

        if not has_special:
            if (
                bc != "borderless"
                and "showcase" not in fe
                and "extendedart" not in fe
                and not card.get("promo")
                and "boosterfun" not in pt
            ):
                score += 10
            cn = card.get("collector_number", "")
            if cn.isdigit():
                score -= int(cn) / 10000.0
        return score

    @classmethod
    def _pick_best_printing(
        cls,
        cards: Sequence[dict[str, Any]],
        info: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        """Select the best-matching Scryfall card printing for parsed card info.

        Prioritizes exact collector number matches, then flavor name matches,
        and finally scores remaining candidates based on requested
        frame/border/promo variants (or prefers standard non-promo printings
        when no variant is specified).

        Args:
          cards: Candidate Scryfall card dictionaries.
          info: Parsed card metadata dictionary from `_parse_mtg_card_info`.

        Returns:
          The best-matching Scryfall card dictionary, or None if `cards` is
          empty.
        """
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
            matches = [
                c for c in cards if (c.get("flavor_name") or "").lower() == fn
            ]
            if matches:
                cards = matches

        return max(
            cards, key=lambda c: cls._score_card(c, info["variants"])
        )
