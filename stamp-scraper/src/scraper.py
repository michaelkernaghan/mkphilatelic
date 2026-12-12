import csv
import os
import re
import requests
from bs4 import BeautifulSoup
import time
from pathlib import Path
from typing import Dict, List
from collections import defaultdict

# The want list built from the notebook (Documents/Stamps/want-list-2026). Set
# STAMP_WANT_LIST to point somewhere else. If the file is missing the want-list
# check is skipped and the scan runs as before.
WANT_LIST = Path(os.environ.get(
    "STAMP_WANT_LIST",
    Path.home() / "Documents" / "Stamps" / "want-list-2026" / "want_list.csv"))

# Words that mark a lot holding more than the stamps it names.
MIXED_LOT_WORDS = re.compile(
    r"collection|accum|range of|approx\.|mixture|lot of|stock ?book|album|binder|"
    r"selection|group of|assortment|remainder|balance|hundreds|thousands|mostly|incl\.|including",
    re.IGNORECASE)
SCOTT_NUMBER = re.compile(r"#\s*([A-Z]{0,3}\d+[a-zA-Z]?(?:-[A-Z]{0,3}\d+[a-zA-Z]?)?)")


def load_want_list(path: Path = WANT_LIST) -> Dict[str, List[dict]]:
    """Return {COUNTRY: [want rows]}; empty if the file is not there."""
    wants: Dict[str, List[dict]] = defaultdict(list)
    if not path.exists():
        return wants
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            wants[row["country"].upper()].append(row)
    return wants


def expand_scott(token: str) -> set:
    """'168-82' -> {168..182}; 'J5-7' -> {J5, J6, J7}; '166a' -> {166A}."""
    m = re.match(r"^([A-Z]*)(\d+)([a-zA-Z]?)(?:-[A-Z]*(\d+)([a-zA-Z]?))?$", token)
    if not m:
        return {token.upper()}
    prefix, first, suffix, last, _ = m.groups()
    if last is None:
        return {(prefix + first + suffix).upper()}
    if len(last) < len(first):  # '168-82' means 168 to 182
        last = first[:len(first) - len(last)] + last
    lo, hi = int(first), int(last)
    if hi < lo or hi - lo > 400:
        return {prefix + first}
    return {f"{prefix}{n}" for n in range(lo, hi + 1)}


def wanted_keys(row: dict) -> set:
    """The numbers that satisfy one want row: each slash part, and its number without a suffix letter."""
    keys = set()
    for part in row["scott"].split("/"):
        part = part.strip()
        if not part or part.lower() == "any":
            continue
        keys.add(part.upper())
        m = re.match(r"^([A-Za-z]*\d+)[A-Za-z]$", part)
        if m:
            keys.add(m.group(1).upper())
    return keys


def check_lot_against_wants(lot: str, text: str, wants: Dict[str, List[dict]]) -> List[tuple]:
    """Compare one lot description with the want list.

    Returns (rank, lot, country, reason, text) tuples:
      rank 1  a listed Scott number, or a range, covers a wanted number
      rank 2  a mixed lot (collection, accumulation...) headed by a wanted country,
              or a lot headed by a wanted country that lists no Scott numbers
      rank 3  a mixed lot under another heading that names a wanted country
    """
    found = []
    upper = text.upper()
    mixed = bool(MIXED_LOT_WORDS.search(text))
    numbers = SCOTT_NUMBER.findall(text)
    # The want list stops at 1940: a lot whose every stated year is later cannot hold
    # a wanted stamp unless it lists the number outright.
    years = [int(y) for y in re.findall(r"\b(1[89]\d{2}|20[0-2]\d)(?!\d)", text)]
    modern_only = bool(years) and min(years) > 1940
    for country in sorted(wants, key=len, reverse=True):
        heads = re.match(re.escape(country) + r"\b", upper) is not None
        if heads:
            on_offer = set()
            for token in numbers:
                on_offer |= expand_scott(token)
            # A lettered number on offer (166a) is also shown against a plain want (166).
            plain = {m.group(1) for n in on_offer if (m := re.match(r"^([A-Z]*\d+)[A-Z]$", n))}
            hits = [row for row in wants[country]
                    if wanted_keys(row) & on_offer
                    or {part.strip().upper() for part in row["scott"].split("/")} & plain]
            if hits:
                def label(row: dict) -> str:
                    exact = {part.strip().upper() for part in row["scott"].split("/")} & on_offer
                    where = f"{row['type']}{', ' + row['area'] if row['area'] else ''}, {row['year']}"
                    return f"{row['scott']} ({where}{'' if exact else '; same number, check the variety'})"
                wanted = ", ".join(label(row) for row in hits)
                found.append((1, lot, country, f"lists wanted {wanted}", text))
            elif modern_only:
                pass
            elif mixed:
                found.append((2, lot, country, "mixed lot for a country on the want list", text))
            elif not numbers:
                found.append((2, lot, country, "no Scott numbers listed, country is on the want list", text))
            break  # the heading country is settled; do not also report it as a mention
        if mixed and not modern_only and re.search(r"\b" + re.escape(country) + r"\b", upper):
            found.append((3, lot, country, "mixed lot that names this country", text))
    return found


def print_want_list_report(found: List[tuple], wants: Dict[str, List[dict]]) -> None:
    print("\n" + "=" * 80)
    print("WANT LIST CHECK")
    print("=" * 80)
    if not wants:
        print(f"\nWant list not found at {WANT_LIST}; check skipped.")
        return
    names = sorted(wants)
    print(f"\nWant list: {sum(len(v) for v in wants.values())} entries, {len(names)} countries "
          f"({names[0].title()} to {names[-1].title()}). Countries after that are not checked yet.")
    titles = {1: "ON OFFER AND WANTED", 2: "MAY CONTAIN WANTED STAMPS (look at the lot)",
              3: "MIXED LOTS THAT NAME A WANTED COUNTRY"}
    for rank in (1, 2, 3):
        rows = sorted({f for f in found if f[0] == rank}, key=lambda f: (int(f[1]), f[2]))
        print(f"\n{titles[rank]}: {len(rows)}")
        for _, lot, country, reason, text in rows:
            clean = " ".join(text.encode("ascii", "replace").decode("ascii").split())
            print(f"\nLot #{lot}  {country}")
            print(f"  Why: {reason}")
            print(f"  Description: {clean[:300]}")
    print("\n" + "=" * 80 + "\n")


def fetch_and_process_stamps(url):
    print(f"Attempting to fetch data from: {url}")

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
    }

    try:
        print("Sending request...")
        response = requests.get(url, headers=headers, timeout=10)
        print(f"Response status code: {response.status_code}")

        if response.status_code != 200:
            print(f"Error: Received status code {response.status_code}")
            return

        print("Parsing HTML content...")
        soup = BeautifulSoup(response.text, 'html.parser')

        print(f"\nNumber of <span> tags found: {len(soup.find_all('span'))}")
        print("\nProcessing stamps...\n")

        # Year pattern to match stamps from 1800s to 1940
        year_pattern = r'18\d{2}|19[0-3]\d|1940'

        # Keywords to exclude (collections, covers, etc. - not individual stamps)
        exclude_keywords = [
            "CATALOGUE", "Booklets", "SPECIMEN", "cover", "Cover", "COVER",
            "Souvenir", "CINDERELLAS", "BANK NOTE", "POSTCARDS", "COVERS",
            "COINS", "Accum", "Range of", "approx.", "Annual", "Packs",
            "POSTAGE", "Face $", "sheets", "SHEETS", "Plate blocks",
            "Plate Blocks", "P.O.", "FIRST DAY", "FDC", "CANCELS",
            "POSTAL STATIONERY", "FIELDPOST", "FLIGHT", "Registration"
        ]

        # Countries to exclude
        exclude_countries = [
            "CANADA",
            "PRINCE EDWARD ISLAND",
            "NOVA SCOTIA",
            "GIBRALTAR",
            "BRITISH COLUMBIA",
            "TOBAGO",
            "VANCOUVER ISLAND",
            "GREENLAND",
            "BRITISH GUIANA",
            "NEVIS",
            "CAPE OF GOOD HOPE",
        ]

        # Newfoundland: only #106 and #141 are still wanted; skip all others.
        newfoundland_keep = {"106", "141"}

        # Great Britain: only back-of-the-book (Officials, Dues, Revenues, War
        # Tax, Occupation, Parcel Post). Scott BoB numbers start with a letter
        # prefix (O, J, AR, MR, N, Q...); regular postage starts with a digit.

        # Dictionary to store results by country
        results: Dict[str, List[tuple]] = defaultdict(list)

        # Want-list check: runs on every lot description BEFORE the filters below,
        # so collections and other mixed lots are looked at too.
        wants = load_want_list()
        want_found: List[tuple] = []

        spans = soup.find_all('span')
        current_lot = None

        for span in spans:
            text = span.get_text().strip()

            # Check if this is a lot number (e.g., "11." or "123.")
            lot_match = re.match(r'^(\d{1,3})\.\s*$', text)
            if lot_match:
                current_lot = lot_match.group(1)
                continue

            # Skip if no current lot or text is too short
            if not current_lot or len(text) < 20:
                continue

            if wants:
                want_found.extend(check_lot_against_wants(current_lot, text, wants))

            # Check if this looks like a stamp listing (starts with country name)
            country_match = re.match(r'^([A-Z][A-Z\s:\.&]+?)(?:\s+(?:Semi-Postals|Syncopated|Blocks|SEMI-OFFICIAL))?[\s\d]', text)
            if not country_match:
                continue

            country = country_match.group(1).strip().rstrip(':')

            # Fix multi-word country names (common philatelic entities)
            # Multi-word country names, longest match first per prefix
            multi_word_countries = [
                "BRITISH COLUMBIA",
                "BRITISH GUIANA",
                "BRITISH HONDURAS",
                "CAPE OF GOOD HOPE",
                "CAYMAN ISLANDS",
                "COOK ISLANDS",
                "COSTA RICA",
                "FALKLAND ISLANDS",
                "FEDERATED MALAY STATES",
                "GOLD COAST",
                "GREAT BRITAIN",
                "HONG KONG",
                "NEW BRUNSWICK",
                "NEW GUINEA",
                "NEW ZEALAND",
                "NORTH BORNEO",
                "NOVA SCOTIA",
                "ORANGE FREE STATE",
                "PAPUA NEW GUINEA",
                "PITCAIRN ISLANDS",
                "PRINCE EDWARD ISLAND",
                "SAN MARINO",
                "SIERRA LEONE",
                "SOLOMON ISLANDS",
                "SOUTH AFRICA",
                "SOUTH AUSTRALIA",
                "SOUTH WEST AFRICA",
                "STRAITS SETTLEMENTS",
                "TRINIDAD AND TOBAGO",
                "TURKS AND CAICOS",
                "UNITED STATES",
                "VIRGIN ISLANDS",
            ]

            # Try to match multi-word country names from the text
            text_upper = text.upper()
            for mw_country in multi_word_countries:
                if text_upper.startswith(mw_country):
                    country = mw_country
                    break

            # Skip excluded countries
            if country in exclude_countries:
                current_lot = None
                continue

            # Skip excluded items
            if any(keyword in text for keyword in exclude_keywords):
                current_lot = None
                continue

            # Check for year in valid range
            if not re.search(year_pattern, text):
                current_lot = None
                continue

            # Find stamp numbers (e.g., #55, #102, #168-82, #O3, #J5-7)
            stamp_numbers = re.findall(r'#([A-Z]{0,2}\d+[a-zA-Z]?(?:-\d+[a-zA-Z]?)?)', text)

            if stamp_numbers:
                clean_text = text.encode('ascii', 'replace').decode('ascii')
                for stamp_num in stamp_numbers:
                    if country == "NEWFOUNDLAND":
                        base = stamp_num.split('-')[0].rstrip('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ')
                        if base not in newfoundland_keep:
                            continue
                    if country == "GREAT BRITAIN" and not stamp_num[0].isalpha():
                        continue
                    results[country].append((current_lot, stamp_num, clean_text))
                    print(f"Lot #{current_lot}: {country} - Stamp #{stamp_num}")

            current_lot = None

        # Print results in a clean format
        if results:
            print("\n" + "="*80)
            print("STAMP AUCTION RESULTS")
            print("="*80 + "\n")
            
            for country in sorted(results.keys()):
                print(f"\n{country}:")
                print("-" * len(country) + "-\n")
                
                for auction_ref, stamp_num, description in sorted(results[country], key=lambda x: int(x[0])):
                    print(f"\nLot #{auction_ref}")
                    print(f"  Stamp #: {stamp_num}")
                    print(f"  Description: {description}")
                
            print("\n" + "="*80)
            print(f"Total countries: {len(results)}")
            print(f"Total stamps found: {sum(len(stamps) for stamps in results.values())}")
            print("="*80 + "\n")
        else:
            print("\nNo matching stamps found.")

        print_want_list_report(want_found, wants)

    except requests.exceptions.Timeout:
        print("Error: The request timed out")
    except requests.exceptions.ConnectionError:
        print("Error: Failed to connect to the website")
    except Exception as e:
        print(f"An unexpected error occurred: {str(e)}")

def main():
    url = "http://www.fvhstamps.com/WeeklyAuctions/FvhWA.htm"
    print("Starting stamp scraper...")
    start_time = time.time()
    
    try:
        fetch_and_process_stamps(url)
    except Exception as e:
        print(f"Fatal error: {e}")
    
    end_time = time.time()
    print(f"Script completed in {end_time - start_time:.2f} seconds")

if __name__ == "__main__":
    main() 