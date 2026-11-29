"""
graph.py - keep the Neo4j graph in step with the sheet, and read it back for the map.

The sheet is the source of truth. Each run:
  1. creates or updates a Document for every row (matched by ID), with its Organization (creator),
     the Sites (places) it covers and, for regulations, a Regulation node
  2. removes Documents whose row was deleted from the sheet
  3. removes Organizations, Sites and Regulations that no record mentions any more
Nothing in the sheet is ever changed by this.
"""
from __future__ import annotations

CONSTRAINTS = [
    "CREATE CONSTRAINT document_id IF NOT EXISTS FOR (d:Document) REQUIRE d.id IS UNIQUE",
    "CREATE CONSTRAINT site_name IF NOT EXISTS FOR (s:Site) REQUIRE s.name IS UNIQUE",
    "CREATE CONSTRAINT org_name IF NOT EXISTS FOR (o:Organization) REQUIRE o.name IS UNIQUE",
    "CREATE CONSTRAINT regulation_id IF NOT EXISTS FOR (g:Regulation) REQUIRE g.id IS UNIQUE",
]

UPSERT_DOCUMENT = """
MERGE (d:Document {id: $id})
SET d += $props
WITH d
OPTIONAL MATCH (d)-[old:COVERS|CREATED_BY]->()
DELETE old
WITH DISTINCT d
MERGE (o:Organization {name: $creator})
MERGE (d)-[:CREATED_BY]->(o)
WITH d
UNWIND $sites AS site
MERGE (s:Site {name: site.name})
SET s.site_type = site.site_type, s.lat = site.lat, s.lon = site.lon,
    s.coordinate_note = site.coordinate_note
MERGE (d)-[c:COVERS]->(s)
SET c.role = site.role
"""

UPSERT_REGULATION = """
MATCH (d:Document {id: $id})
MERGE (g:Regulation {id: $id})
SET g.title = $title, g.date = $date, g.date_precision = $date_precision,
    g.start_year = $start_year, g.review_status = 'approved', g.category = 'regulation'
WITH g, d
OPTIONAL MATCH (g)-[old:ISSUED_BY|REGULATES|DOCUMENTED_IN]->()
DELETE old
WITH DISTINCT g, d
MATCH (o:Organization {name: $creator})
MATCH (s:Site {name: $jurisdiction})
MERGE (g)-[:DOCUMENTED_IN]->(d)
MERGE (g)-[:ISSUED_BY]->(o)
MERGE (g)-[r:REGULATES]->(s)
SET r.start_date = $date, r.date_precision = $date_precision, r.certainty = 'documented',
    r.category = 'regulation', r.source_ids = [$id], r.review_status = 'approved'
"""

CLEANUP = [
    "MATCH (d:Document) WHERE NOT d.id IN $ids DETACH DELETE d",
    "MATCH (g:Regulation) WHERE NOT (g)-[:DOCUMENTED_IN]->() DETACH DELETE g",
    "MATCH (o:Organization) WHERE NOT (o)--() DELETE o",
    "MATCH (s:Site) WHERE NOT (s)--() DELETE s",
]

COUNTS = ("MATCH (n) WHERE n:Document OR n:Site OR n:Organization OR n:Regulation "
          "RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label")

DOCS_QUERY = """
MATCH (d:Document)
WHERE coalesce(d.needs_scrub, false) = false AND coalesce(d.review_status, 'approved') = 'approved'
OPTIONAL MATCH (d)-[c:COVERS]->(s:Site)
OPTIONAL MATCH (d)-[:CREATED_BY]->(o:Organization)
WITH d, o, collect(DISTINCT {name: s.name, role: c.role}) AS sites
RETURN d AS doc, o.name AS creator, sites,
       EXISTS { MATCH (:Regulation {id: d.id}) } AS is_regulation
"""
SITES_QUERY = "MATCH (s:Site) RETURN s"


def sync_and_read(uri: str, user: str, password: str, records: list[dict]) -> tuple[list[dict], dict, dict]:
    """Write the records to the graph, then read back what the map needs.
    Returns (document rows, sites by name, node counts)."""
    from neo4j import GraphDatabase

    if not records:
        raise ValueError("no records to import; refusing to empty the graph")
    with GraphDatabase.driver(uri, auth=(user, password)) as driver:
        driver.verify_connectivity()
        with driver.session() as session:
            for c in CONSTRAINTS:
                session.run(c).consume()
            for rec in records:
                session.execute_write(lambda tx, r=rec: tx.run(
                    UPSERT_DOCUMENT, id=r["id"], props=r["props"], creator=r["creator"],
                    sites=r["sites"]).consume())
                if rec["regulation"]:
                    pr = rec["props"]
                    session.execute_write(lambda tx, r=rec, pr=pr: tx.run(
                        UPSERT_REGULATION, id=r["id"], title=pr["title"], date=pr["date"],
                        date_precision=pr["date_precision"], start_year=pr["start_year"],
                        creator=r["creator"], jurisdiction=r["jurisdiction"]).consume())
            ids = [r["id"] for r in records]
            for q in CLEANUP:
                session.run(q, ids=ids).consume()
            counts = {c["label"]: c["n"] for c in session.run(COUNTS).data()}
        docs = [{"doc": dict(r["doc"]), "creator": r["creator"], "sites": r["sites"],
                 "is_regulation": r["is_regulation"]}
                for r in driver.execute_query(DOCS_QUERY).records]
        sites = {dict(r["s"])["name"]: dict(r["s"]) for r in driver.execute_query(SITES_QUERY).records}
    return docs, sites, counts
