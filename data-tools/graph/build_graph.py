"""Build EarthEcho's crop knowledge graph in Kuzu, an embedded graph database that is queried with Cypher.

Source data: public/crops/ecocrop.json (FAO EcoCrop). Rotation rules come from the app's own knowledge text
("Follow a cereal with a legume, and avoid two crops of the same family one after the other").

Graph:   (Crop)-[IN_FAMILY]->(Family)   (Crop)-[IN_GROUP]->(CropGroup)
         (Crop)-[SUITS_TEXTURE]->(Texture)   (Crop)-[NEEDS_DRAINAGE]->(Drainage)
         (Crop)-[FOLLOWS_WELL]->(Crop)   a legume that follows a cereal
         (Crop)-[AVOID_AFTER]->(Crop)    same plant family, so pests and disease carry over

Run:    pip install kuzu
        python data-tools/graph/build_graph.py
Writes: data-tools/graph/earthecho.kuzu   (the database, not committed)
        api/_lib/graph-data.js            (the same graph exported for the assistant, which runs on Vercel)
        public/graph.json                 (the same graph for the trust page)
"""
import json
import shutil
import sys
from pathlib import Path

import kuzu

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data-tools" / "graph" / "earthecho.kuzu"
TEXTURE = {"L": "Light", "M": "Medium", "H": "Heavy", "O": "Organic", "W": "Any texture"}
DRAINAGE = {"W": "Well drained", "I": "Impeded", "E": "Excessive", "P": "Poor"}
RULE_SOURCE = "FAO conservation agriculture, crop rotation principles"


def build():
    crops = json.loads((ROOT / "public" / "crops" / "ecocrop.json").read_text(encoding="utf8"))["crops"]
    if DB_PATH.exists():
        shutil.rmtree(DB_PATH, ignore_errors=True)
        DB_PATH.unlink(missing_ok=True)
    db = kuzu.Database(str(DB_PATH))
    c = kuzu.Connection(db)
    for q in [
        "CREATE NODE TABLE Crop(id STRING, en STRING, bn STRING, sci STRING, grp STRING, family STRING, PRIMARY KEY(id))",
        "CREATE NODE TABLE Family(name STRING, PRIMARY KEY(name))",
        "CREATE NODE TABLE CropGroup(name STRING, PRIMARY KEY(name))",
        "CREATE NODE TABLE Texture(code STRING, name STRING, PRIMARY KEY(code))",
        "CREATE NODE TABLE Drainage(code STRING, name STRING, PRIMARY KEY(code))",
        "CREATE REL TABLE IN_FAMILY(FROM Crop TO Family)",
        "CREATE REL TABLE IN_GROUP(FROM Crop TO CropGroup)",
        "CREATE REL TABLE SUITS_TEXTURE(FROM Crop TO Texture)",
        "CREATE REL TABLE NEEDS_DRAINAGE(FROM Crop TO Drainage)",
        "CREATE REL TABLE FOLLOWS_WELL(FROM Crop TO Crop, reason STRING, source STRING)",
        "CREATE REL TABLE AVOID_AFTER(FROM Crop TO Crop, reason STRING, source STRING)",
    ]:
        c.execute(q)
    for code, name in TEXTURE.items():
        c.execute("CREATE (:Texture {code:$c, name:$n})", {"c": code, "n": name})
    for code, name in DRAINAGE.items():
        c.execute("CREATE (:Drainage {code:$c, name:$n})", {"c": code, "n": name})
    for f in sorted({x["family"] for x in crops}):
        c.execute("CREATE (:Family {name:$n})", {"n": f})
    for g in sorted({x["group"] for x in crops}):
        c.execute("CREATE (:CropGroup {name:$n})", {"n": g})
    for x in crops:
        c.execute("CREATE (:Crop {id:$id, en:$en, bn:$bn, sci:$sci, grp:$g, family:$f})",
                  {"id": x["id"], "en": x["en"], "bn": x.get("bn", ""), "sci": x["sci"], "g": x["group"], "f": x["family"]})
    for x in crops:
        c.execute("MATCH (a:Crop {id:$id}), (b:Family {name:$n}) CREATE (a)-[:IN_FAMILY]->(b)", {"id": x["id"], "n": x["family"]})
        c.execute("MATCH (a:Crop {id:$id}), (b:CropGroup {name:$n}) CREATE (a)-[:IN_GROUP]->(b)", {"id": x["id"], "n": x["group"]})
        for t in sorted(set(x["textr"])):
            c.execute("MATCH (a:Crop {id:$id}), (b:Texture {code:$t}) CREATE (a)-[:SUITS_TEXTURE]->(b)", {"id": x["id"], "t": t})
        for d in sorted(set(x["drar"])):
            c.execute("MATCH (a:Crop {id:$id}), (b:Drainage {code:$d}) CREATE (a)-[:NEEDS_DRAINAGE]->(b)", {"id": x["id"], "d": d})
    # rotation rules, written once in Cypher so the rule is visible and testable
    c.execute("""MATCH (a:Crop), (b:Crop) WHERE a.grp = 'cereal' AND b.family = 'Leguminosae'
                 CREATE (a)-[:FOLLOWS_WELL {reason:'A legume adds nitrogen for the next crop; follow a cereal with a legume.', source:$s}]->(b)""", {"s": RULE_SOURCE})
    c.execute("""MATCH (a:Crop), (b:Crop) WHERE a.family = b.family AND a.id <> b.id
                 CREATE (a)-[:AVOID_AFTER {reason:'Same plant family: pests, disease and weeds carry over.', source:$s}]->(b)""", {"s": RULE_SOURCE})
    return c


def rows(c, q, params=None):
    r = c.execute(q, params or {})
    out = []
    while r.has_next():
        out.append(r.get_next())
    return out


def export(c):
    nodes = [{"id": r[0], "en": r[1], "bn": r[2], "group": r[3], "family": r[4]}
             for r in rows(c, "MATCH (a:Crop) RETURN a.id, a.en, a.bn, a.grp, a.family ORDER BY a.id")]
    edges = {
        "followsWell": [[r[0], r[1]] for r in rows(c, "MATCH (a:Crop)-[:FOLLOWS_WELL]->(b:Crop) RETURN a.id, b.id ORDER BY a.id, b.id")],
        "avoidAfter": [[r[0], r[1]] for r in rows(c, "MATCH (a:Crop)-[:AVOID_AFTER]->(b:Crop) RETURN a.id, b.id ORDER BY a.id, b.id")],
        "texture": [[r[0], r[1]] for r in rows(c, "MATCH (a:Crop)-[:SUITS_TEXTURE]->(t:Texture) RETURN a.id, t.code ORDER BY a.id, t.code")],
        "drainage": [[r[0], r[1]] for r in rows(c, "MATCH (a:Crop)-[:NEEDS_DRAINAGE]->(d:Drainage) RETURN a.id, d.code ORDER BY a.id, d.code")],
    }
    data = {"source": "FAO EcoCrop (public/crops/ecocrop.json) + rotation rules from FAO conservation agriculture",
            "builtWith": "Kuzu graph database, data-tools/graph/build_graph.py", "ruleSource": RULE_SOURCE,
            "counts": {k: len(v) for k, v in edges.items()} | {"crops": len(nodes)},
            "crops": nodes, **edges}
    (ROOT / "public" / "graph.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    (ROOT / "api" / "_lib" / "graph-data.js").write_text(
        "// Generated by data-tools/graph/build_graph.py from the Kuzu graph. Do not edit by hand.\n"
        "export default " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf8")
    return data


def demo(c):
    print("\nExample Cypher queries")
    print("1. Legumes that follow rice:")
    for r in rows(c, "MATCH (:Crop {id:'rice'})-[:FOLLOWS_WELL]->(b:Crop) RETURN b.en ORDER BY b.en"):
        print("   ", r[0])
    print("2. Crops to avoid right after tomato (same family):")
    for r in rows(c, "MATCH (:Crop {id:'tomato'})-[:AVOID_AFTER]->(b:Crop) RETURN b.en ORDER BY b.en"):
        print("   ", r[0])
    print("3. Crops that suit heavy or any soil texture and impeded drainage (paddy-type land):")
    for r in rows(c, """MATCH (a:Crop)-[:SUITS_TEXTURE]->(t:Texture), (a)-[:NEEDS_DRAINAGE]->(:Drainage {code:'I'}) WHERE t.code IN ['H','W'] RETURN DISTINCT a.en ORDER BY a.en"""):
        print("   ", r[0])


if __name__ == "__main__":
    conn = build()
    data = export(conn)
    print("Graph built:", data["counts"])
    demo(conn)
    if "--check" in sys.argv:
        assert data["counts"]["crops"] >= 60 and data["counts"]["followsWell"] > 0 and data["counts"]["avoidAfter"] > 0
        print("\nGraph checks passed")
