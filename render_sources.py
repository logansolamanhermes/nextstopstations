#!/usr/bin/env python3
"""Render sources-master.csv as a readable markdown document.

The CSV is the machine-readable master; this is the same data grouped by country so a
human can scan it. Status is carried through verbatim so the document never claims a
site is reachable when it is not.
"""
import csv
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(HERE, "sources-master.csv")
OUT = os.path.join(HERE, "sources-master.md")

STATUS_NOTE = {
    "ok": "reachable",
    "exists": "reachable (refuses bots)",
    "unreachable-from-host": "real site, blocks this IP",
    "timeout": "timed out",
    "no-dns": "domain does not resolve",
    "": "not yet checked",
}


def esc(s):
    return (s or "").replace("|", "\\|").strip()


def main():
    rows = list(csv.DictReader(open(CSV_PATH, encoding="utf-8")))
    by_country = {}
    for r in rows:
        by_country.setdefault(r["country"], []).append(r)

    from collections import Counter
    counts = Counter(r["status"] for r in rows)

    lines = [
        "# Metro operator sources — master catalogue",
        "",
        f"{len(rows)} cities across {len(by_country)} countries.",
        "Each row names the operator's own site (and a GTFS feed where one is published).",
        "Station counts are deliberately **not** in this file; they are checked separately",
        "against these sources when each city is processed.",
        "",
        "## Verification status",
        "",
    ]
    for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
        label = STATUS_NOTE.get(k, k)
        lines.append(f"- **{label}** — {v}")
    lines += [
        "",
        "> `real site, blocks this IP` means the domain resolves to a real address but",
        "> refuses connections from this server. The URL is correct; it simply cannot be",
        "> read from here. Those cities need the operator's data fetched another way.",
        "",
        "---",
        "",
    ]

    for country in sorted(by_country):
        lines.append(f"## {country}")
        lines.append("")
        lines.append("| City | Operator | Source | GTFS | Status |")
        lines.append("|---|---|---|---|---|")
        for r in sorted(by_country[country], key=lambda r: r["city"]):
            src = r["source_url"]
            link = f"[{src.split('//')[-1].split('/')[0]}]({src})" if src else "—"
            gtfs = "yes" if r["gtfs_url"] else "—"
            status = STATUS_NOTE.get(r["status"], r["status"] or "not checked")
            lines.append(
                f"| {esc(r['city'])} | {esc(r['operator'])} | {link} | {gtfs} | {status} |")
        lines.append("")

    lines += [
        "---",
        "",
        "## Cities with no source URL yet",
        "",
    ]
    missing = [r for r in rows if not r["source_url"]]
    if missing:
        for r in missing:
            lines.append(f"- **{r['city']}** ({r['country']}) — {r['notes'] or 'no source found'}")
    else:
        lines.append("None.")

    open(OUT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"wrote {OUT}: {len(rows)} cities, {len(by_country)} countries, "
          f"{len(missing)} without a URL")


if __name__ == "__main__":
    main()