"""
map_files.py - turn records into the public map files.

  documents.json       public fields of every publishable record
  sites.geojson        one point per place, with record counts and year range
  connections.geojson  one line per pair of places that appear in the same record
  meta.json            when it was built, counts, year range

Only whitelisted fields are published. Never published: notes, entered_by, contains_pii, and any
record marked as containing personal information. A PDF is linked only when its rights are
'public domain' or 'permission granted' AND the file is in the repository's files/ folder.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from itertools import combinations

from places import public_point

PRECISION = {4: "year", 7: "month", 10: "day"}
HOSTABLE = {"public domain", "permission granted"}
PUBLIC_FIELDS = ["id", "title", "language", "date", "end_date", "date_precision", "date_certainty",
                 "start_year", "end_year", "passages", "register", "description", "chlordecone_finding",
                 "link"]
FORBIDDEN = {"internal_notes", "notes", "entered_by", "contains_pii", "needs_scrub"}


def build_record(row: dict, place_info) -> dict:
    """One converted sheet row -> the parameters for the graph (and the map)."""
    date, end = row["date"], row.get("end_date", "")
    passages = [p for p in (row.get("passage"), row.get("passage_2")) if p]
    props = {
        "title": row["title"], "language": row["language"], "date": date, "end_date": end or None,
        "date_precision": PRECISION[len(date)], "date_certainty": row["date_certainty"],
        "start_year": int(date[:4]), "end_year": int(end[:4]) if end else None,
        "passages": passages, "register": row["register"], "description": row["description"],
        "chlordecone_finding": row.get("chlordecone_finding") or None,
        "contains_pii": row["contains_pii"], "needs_scrub": row["contains_pii"] in ("yes", "unsure"),
        "file_type": row["file_type"], "link": row.get("link") or None,
        "file_name": row.get("file_name") or None, "rights": row["rights"],
        "internal_notes": row.get("notes") or None,      # stays in the graph, never published
        "entered_by": row.get("entered_by") or None, "review_status": "approved",
    }
    sites, seen = [], set()
    for role, col in (("primary", "node_1"), ("secondary", "node_2"), ("secondary", "node_3")):
        if row.get(col):
            info = place_info(row[col])          # follows 'Same as', so Brasil -> Brazil
            if info["name"] not in seen:
                seen.add(info["name"])
                sites.append({"role": role, **info})
    is_regulation = "Regulation" in passages and row["register"] == "Regulatory records"
    return {"id": row["id"], "props": props, "creator": row["creator"], "sites": sites,
            "regulation": is_regulation, "jurisdiction": sites[0]["name"]}


def public_doc(d: dict, creator: str, sites: list[dict], is_regulation: bool, files: set[str]) -> dict:
    out = {k: d.get(k) for k in PUBLIC_FIELDS}
    out["creator"] = creator
    order = {"primary": 0, "secondary": 1}
    out["sites"] = [s["name"] for s in sorted(sites, key=lambda s: order.get(s.get("role"), 2)) if s.get("name")]
    out["is_regulation"] = bool(is_regulation)
    out["pdf"], out["pdf_pending"] = None, False
    name = d.get("file_name")
    if "pdf" in (d.get("file_type") or "") and name:
        if d.get("rights") in HOSTABLE and name in files:
            out["pdf"] = f"files/{name}"
        else:
            out["pdf_pending"] = True
    return out


def docs_from_records(records: list[dict], files: set[str]) -> tuple[list[dict], dict]:
    """Map input straight from the sheet (used when the graph can't be reached)."""
    docs, sites = [], {}
    for rec in records:
        if rec["props"]["needs_scrub"]:
            continue
        for s in rec["sites"]:
            sites[s["name"]] = s
        docs.append(public_doc({**rec["props"], "id": rec["id"]}, rec["creator"], rec["sites"],
                               rec["regulation"], files))
    return docs, sites


def docs_from_graph(rows: list[dict], files: set[str]) -> list[dict]:
    return [public_doc(r["doc"], r["creator"], r["sites"], r["is_regulation"], files) for r in rows]


def build_outputs(docs: list[dict], sites: dict) -> dict:
    per_site, pairs = defaultdict(list), defaultdict(list)
    for d in docs:
        for s in d["sites"]:
            per_site[s].append(d)
        for a, b in combinations(sorted(set(d["sites"])), 2):
            pairs[(a, b)].append(d)

    def years(ds):
        ys = [d["start_year"] for d in ds] + [d["end_year"] for d in ds if d.get("end_year")]
        return min(ys), max(ys)

    points = {n: public_point(i) for n, i in sites.items()}
    site_features = []
    for name, ds in sorted(per_site.items()):
        pt = points.get(name)
        if pt is None:
            continue  # places with no single point appear in record lists, not as a dot
        y0, y1 = years(ds)
        site_features.append({
            "type": "Feature", "geometry": {"type": "Point", "coordinates": [pt[1], pt[0]]},
            "properties": {"name": name, "site_type": sites[name].get("site_type"), "doc_count": len(ds),
                           "doc_ids": [d["id"] for d in ds], "first_year": y0, "last_year": y1,
                           "precision": sites[name].get("site_type")},
        })

    conn_features = []
    for (a, b), ds in sorted(pairs.items()):
        pa, pb = points.get(a), points.get(b)
        if pa is None or pb is None:
            continue
        y0, y1 = years(ds)
        conn_features.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[pa[1], pa[0]], [pb[1], pb[0]]]},
            "properties": {"from": a, "to": b, "doc_count": len(ds), "doc_ids": [d["id"] for d in ds],
                           "first_year": y0, "last_year": y1},
        })

    all_years = [d["start_year"] for d in docs] + [d["end_year"] for d in docs if d.get("end_year")]
    meta = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "documents": len(docs), "sites": len(site_features), "connections": len(conn_features),
            "year_min": min(all_years) if all_years else None,
            "year_max": max(all_years) if all_years else None}
    return {"documents.json": sorted(docs, key=lambda d: d["date"]),
            "sites.geojson": {"type": "FeatureCollection", "features": site_features},
            "connections.geojson": {"type": "FeatureCollection", "features": conn_features},
            "meta.json": meta}


def safety_check(outputs: dict) -> None:
    text = json.dumps(outputs)
    for k in FORBIDDEN:
        if f'"{k}"' in text:
            raise SystemExit(f"SAFETY CHECK FAILED: field '{k}' would be published. Nothing was published.")
