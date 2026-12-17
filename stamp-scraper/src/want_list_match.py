"""Match an FVH auction scan against the stamp want list.

Usage:
    python src/scraper.py > scan.txt
    python src/want_list_match.py scan.txt [want_list.csv]

The want list defaults to the 2026 notebook dataset (want_list.csv in the
want-list-2026 folder). Output groups hits by lot.

What it does and does not check:
- The country is read from the lot text (the scraper's country field keeps only
  the first word, so "ITALIAN COLONIES" arrives as "ITALIAN"). The longest want
  country that begins the lot's country words wins.
- A want row with an area (e.g. Offices in China) matches only when the area
  appears in the lot description.
- The Scott number must match; ranges in the lot (13-22) are expanded. Year and
  type are NOT compared, and the scan carries no prices or grades for the
  individual stamp, so a match means "a wanted number is in this lot", nothing
  more. Lots are multi-stamp groups.
"""
from __future__ import annotations

import collections
import csv
import re
import sys
from pathlib import Path

DEFAULT_WANT = Path.home() / "Documents" / "Stamps" / "want-list-2026" / "want_list.csv"
STOP_WORDS = {"USED", "MINT", "MNH", "NH", "LH", "OG", "INCL:", "SET"}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.upper().replace("&", "AND")).strip()


def expand(s: str) -> set[str]:
    m = re.match(r"^([A-Z]*)(\d+)([a-zA-Z]?)(?:-(\d+)([a-zA-Z]?))?$", s)
    if not m:
        return {s.upper()}
    pre, a, sa, b, _sb = m.groups()
    if b is None:
        return {(pre + a + sa).upper(), (pre + a).upper()}
    if len(b) < len(a):
        b = a[: len(a) - len(b)] + b
    lo, hi = int(a), int(b)
    if hi < lo or hi - lo > 300:
        return {(pre + a).upper()}
    return {f"{pre}{n}".upper() for n in range(lo, hi + 1)}


def parse_scan(path: Path) -> list[tuple[str, str, str, str]]:
    """Return (lot, stamp, country line, detail line) for every stamp row."""
    text = path.read_text(encoding="utf-8")
    if "STAMP AUCTION RESULTS" not in text:
        sys.exit(f"{path}: no 'STAMP AUCTION RESULTS' section; was the scraper output saved?")
    lines = text.split("STAMP AUCTION RESULTS", 1)[1].splitlines()
    rows = []
    for i, line in enumerate(lines):
        m = re.match(r"Lot #(\d+)$", line.strip())
        if m and i + 3 < len(lines) and "Stamp #:" in lines[i + 1]:
            rows.append((m.group(1), lines[i + 1].split(":", 1)[1].strip(),
                         lines[i + 2].split(":", 1)[1].strip(), lines[i + 3].strip()))
    return rows


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    scan = Path(sys.argv[1])
    want_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_WANT
    rows = parse_scan(scan)
    want: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    for r in csv.DictReader(want_path.open(encoding="utf-8-sig")):
        want[r["country"]].append(r)
    if not want:
        sys.exit(f"{want_path}: no rows")

    out: dict[tuple[str, str, str], list[tuple[str, str, str, str]]] = collections.OrderedDict()
    for lot, stamp, country_line, detail in rows:
        words = []
        for w in norm(country_line + " " + detail).split():
            if re.search(r"[0-9?#]", w) or w in STOP_WORDS:
                break
            words.append(w)
        country = " ".join(words)
        cands = [k for k in want if country == norm(k) or country.startswith(norm(k) + " ")]
        if not cands:
            continue
        best = max(len(norm(k)) for k in cands)
        for k in (k for k in cands if len(norm(k)) == best):
            nums = expand(stamp)
            for r in want[k]:
                if r["area"] and norm(r["area"]) not in norm(detail):
                    continue
                parts = {p.upper() for p in r["scott"].split("/")}
                base = {re.sub(r"[A-Z]$", "", p) if re.match(r"^[A-Z]*\d+[A-Z]$", p) else p
                        for p in parts}
                if nums & (parts | base):
                    shown = f"({r['scott']})" if r["bracketed"] == "Y" else r["scott"]
                    out.setdefault((lot, k, detail[:90]), []).append(
                        (stamp, r["type"], r["year"], shown))

    print(f"lots parsed: {len({r[0] for r in rows})} | stamp rows: {len(rows)}")
    for (lot, k, d), hits in out.items():
        print(f"LOT {lot} | {k} | {d}")
        for h in hits:
            print("    ", h)
    print(f"lots with matches: {len({k[0] for k in out})}")


if __name__ == "__main__":
    main()
