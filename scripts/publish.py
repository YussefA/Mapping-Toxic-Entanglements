#!/usr/bin/env python3
"""
publish.py - the whole pipeline in one command: sheet -> graph -> public map.

  1. Read Página1 (and the Places tab) from the Google Sheet
  2. Check every row; any problem stops the run and names the row to fix
  3. Look up new place names and add them to the Places tab
  4. Update the Neo4j graph (if it can't be reached, the map is built from the sheet and a warning is shown)
  5. Write the public map files and the map page into site/

On GitHub this runs from .github/workflows/publish-map.yml, which then puts site/ online.

Run it on your own computer, without Google or Neo4j:
  python scripts/publish.py --csv Pagina1.csv --places places.csv --no-graph
  python -m http.server -d site 8000        then open http://localhost:8000
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import map_files  # noqa: E402
import pagina1  # noqa: E402
import places  # noqa: E402
from validate_sheet import load_guide, validate  # noqa: E402

SUMMARY: list[str] = []


def say(line: str = "") -> None:
    print(line)
    SUMMARY.append(line)


def write_summary(ok: bool) -> None:
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path:
        return
    head = "## Map published" if ok else "## Map not published: fix the sheet and run again"
    with open(path, "a", encoding="utf-8") as f:
        f.write(head + "\n\n" + "\n".join(f"- {l}" if l and not l.startswith(("#", "-")) else l
                                           for l in SUMMARY) + "\n")


def stop(problems: list[str]) -> None:
    say("")
    say(f"### {len(problems)} thing(s) to fix in the sheet")
    for p in problems:
        say(f"- {p}")
    say("")
    say("The public map was not changed. Fix these in Página1, then run the workflow again.")
    write_summary(ok=False)
    sys.exit(1)


def map_url() -> str:
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        return ""
    owner, name = repo.split("/", 1)
    if name.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner.lower()}.github.io/"
    return f"https://{owner.lower()}.github.io/{name}/"


def open_source(args, config):
    from sheet_io import GoogleSheet, LocalFiles

    if args.csv:
        return LocalFiles(args.csv, args.places)
    key = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not key:
        sys.exit("No GOOGLE_SERVICE_ACCOUNT_JSON secret. See the README, step 'Let GitHub read the sheet'.")
    return GoogleSheet(config["sheet_id"], key, config["data_tab"], config["places_tab"])


def main() -> None:
    p = argparse.ArgumentParser(description="Publish the map from the sheet")
    p.add_argument("--csv", type=Path, help="read Página1 from a CSV file instead of Google")
    p.add_argument("--places", type=Path, default=ROOT / "places.csv", help="Places file used with --csv")
    p.add_argument("--no-graph", action="store_true", help="skip Neo4j and build the map from the sheet")
    p.add_argument("--out", type=Path, default=ROOT / "site")
    p.add_argument("--lookup-file", type=Path, help=argparse.SUPPRESS)   # canned lookups, for testing
    args = p.parse_args()
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    guide = load_guide(HERE / "mte_column_guide.csv")

    # 1. Read
    source = open_source(args, config)
    header, raw = source.read_data()
    if not pagina1.is_pagina1(header):
        sys.exit(f"The '{config['data_tab']}' tab doesn't look like Página1 (columns: {', '.join(header)}).")
    rows, notes, problems = pagina1.convert(raw, header, guide)
    say(f"Read {len(rows)} records from {config['data_tab']}.")

    # 2. Check
    errors, warnings = validate(rows, pagina1.OUT_COLUMNS, guide)
    # PDFs whose rights aren't cleared are fine: the record is published with its link, the PDF waits.
    errors = [e for e in errors if "a PDF can only be hosted" not in e]
    problems += errors

    # 3. Places
    book = places.PlaceBook(source.read_places())
    if args.lookup_file:
        canned = json.loads(args.lookup_file.read_text(encoding="utf-8"))
        lookup = lambda name: canned.get(name)  # noqa: E731
    else:
        lookup = places.Nominatim(f"MTE-kepone-map/1.0 (+https://github.com/{os.getenv('GITHUB_REPOSITORY', 'local')})")
    names = [r[c] for r in rows for c in ("node_1", "node_2", "node_3") if r.get(c)]
    place_notes, place_problems = places.resolve(names, book, lookup)
    source.add_places(book.added)          # saved even if the run stops, so lookups aren't repeated
    problems += place_problems
    if problems:
        stop(problems)
    if place_notes:
        say("")
        say("### New places (check that each landed in the right spot)")
        for n in place_notes:
            say(f"- {n}")
        say("If one is wrong, write that place more fully in Página1 (e.g. 'Paris, France') and run again.")

    records = [map_files.build_record(r, book.info) for r in rows if r.get("id")]
    files = {f.name for f in (ROOT / "files").glob("*.pdf")}

    # 4. Graph
    creds = [os.getenv(k) for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")]
    docs = None
    say("")
    if args.no_graph:
        say("Graph: skipped (--no-graph).")
    elif not all(creds):
        say("WARNING: Graph not updated: the NEO4J_URI / NEO4J_USERNAME / NEO4J_PASSWORD secrets aren't set. "
            "The map was built straight from the sheet.")
    else:
        import graph
        try:
            graph_rows, graph_sites, counts = graph.sync_and_read(*creds, records)
            docs = map_files.docs_from_graph(graph_rows, files)
            sites = graph_sites
            say("Graph updated: " + ", ".join(f"{n} {label}" for label, n in counts.items()) + ".")
        except Exception as e:
            say(f"WARNING: Graph not updated ({type(e).__name__}: {e}). If the Neo4j database is paused, "
                "open console.neo4j.io and click Resume, then run again. The map was built straight from the sheet.")
    if docs is None:
        docs, sites = map_files.docs_from_records(records, files)

    # 5. Map files + page
    outputs = map_files.build_outputs(docs, sites)
    map_files.safety_check(outputs)
    if args.out.exists():
        shutil.rmtree(args.out)
    (args.out / "data").mkdir(parents=True)
    for name, data in outputs.items():
        (args.out / "data" / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.copy(ROOT / "frontend" / "index.html", args.out / "index.html")
    hosted = [d["pdf"] for d in docs if d["pdf"]]
    if hosted:
        (args.out / "files").mkdir()
        for rel in hosted:
            shutil.copy(ROOT / rel, args.out / rel)
    (args.out / ".nojekyll").write_text("")

    m = outputs["meta.json"]
    say(f"Map: {m['documents']} records, {m['sites']} places, {m['connections']} connections, "
        f"{m['year_min']}–{m['year_max']}. {len(hosted)} PDF(s) hosted.")
    waiting = [d["id"] for d in docs if d["pdf_pending"]]
    if waiting:
        say(f"PDFs not hosted yet (rights not cleared, or file not in files/): {', '.join(waiting)}.")
    for n in notes:
        print(f"NOTE  {n}")
    url = map_url()
    if url:
        say("")
        say(f"**Open the map: {url}** (refresh the page if it still shows the old version)")
    write_summary(ok=True)


if __name__ == "__main__":
    main()
