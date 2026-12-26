"""EarthEcho lakehouse: bronze -> silver -> gold, built with DuckDB and stored as Parquet files.

  bronze  the raw source files, copied unchanged with a SHA-256 fingerprint and load time
  silver  cleaned, typed tables (one row per crop, one row per soil map cell) with quality checks
  gold    ready-to-use tables the app and the judges can query (shares, profiles, rotation pairs)

Sources: public/crops/ecocrop.json (FAO EcoCrop) and public/soil_bd.json (ISRIC SoilGrids 2.0 texture map of Bangladesh).
Run:     pip install duckdb
         python data-tools/lakehouse/build_lakehouse.py
Writes:  data-tools/lakehouse/out/{bronze,silver,gold}/   (Parquet and JSON, not committed)
         public/lakehouse-manifest.json                   (layers, tables, row counts and quality checks, shown on the trust page)
Query:   python data-tools/lakehouse/build_lakehouse.py --query "SELECT * FROM gold_soil_type_share"
"""
import datetime
import hashlib
import json
import shutil
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data-tools" / "lakehouse" / "out"
SOURCES = {"ecocrop.json": ROOT / "public" / "crops" / "ecocrop.json", "soil_bd.json": ROOT / "public" / "soil_bd.json"}
# the same 12-class to 6-type mapping the app uses in src/soil.js
CLASS_TO_SOIL = {"Clay": "clay", "Silty Clay": "clay", "Sandy Clay": "clay", "Clay Loam": "clayLoam", "Silty Clay Loam": "clayLoam",
                 "Sandy Clay Loam": "clayLoam", "Loam": "loam", "Silty Loam": "siltLoam", "Silt": "siltLoam", "Sandy Loam": "sandyLoam",
                 "Loamy Sand": "sandy", "Sand": "sandy"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build():
    if OUT.exists():
        shutil.rmtree(OUT)
    for layer in ("bronze", "silver", "gold"):
        (OUT / layer).mkdir(parents=True)
    con = duckdb.connect()
    manifest = {"builtAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "engine": f"DuckDB {duckdb.__version__}", "layers": {"bronze": [], "silver": [], "gold": []}, "checks": []}

    # ---------- bronze: raw files, unchanged ----------
    for name, src in SOURCES.items():
        dst = OUT / "bronze" / name
        shutil.copyfile(src, dst)
        manifest["layers"]["bronze"].append({"table": name, "bytes": dst.stat().st_size, "sha256": sha(dst)[:16], "source": json.loads(src.read_text(encoding="utf8")).get("source", "")[:120]})

    # ---------- silver: cleaned and typed ----------
    con.execute(f"""
      CREATE TABLE silver_crops AS
      SELECT c.id AS crop_id, c.en AS name_en, c.bn AS name_bn, c."group" AS crop_group, c.family, c.sci AS scientific_name,
             CAST(c.gmin AS INTEGER) AS cycle_days_min, CAST(c.gmax AS INTEGER) AS cycle_days_max,
             CAST(c.t[1] AS DOUBLE) AS temp_min, CAST(c.t[2] AS DOUBLE) AS temp_opt_low, CAST(c.t[3] AS DOUBLE) AS temp_opt_high, CAST(c.t[4] AS DOUBLE) AS temp_max,
             CAST(c.r[1] AS DOUBLE) AS rain_min, CAST(c.r[2] AS DOUBLE) AS rain_opt_low, CAST(c.r[3] AS DOUBLE) AS rain_opt_high, CAST(c.r[4] AS DOUBLE) AS rain_max,
             CAST(c.ph[1] AS DOUBLE) AS ph_min, CAST(c.ph[2] AS DOUBLE) AS ph_opt_low, CAST(c.ph[3] AS DOUBLE) AS ph_opt_high, CAST(c.ph[4] AS DOUBLE) AS ph_max,
             array_to_string(c.textr, '') AS texture_optimal, array_to_string(c.drar, '') AS drainage_optimal
      FROM (SELECT unnest(crops) AS c FROM read_json_auto('{(OUT / 'bronze' / 'ecocrop.json').as_posix()}'))
    """)
    soil = json.loads((OUT / "bronze" / "soil_bd.json").read_text(encoding="utf8"))
    cells = []
    for r, line in enumerate(soil["grid"]):
        for col, ch in enumerate(line):
            code = ord(ch) - 96  # 1..12 = texture class, anything else = no data (same rule as src/soil.js)
            label = soil["classes"][code] if 1 <= code <= 12 else None
            cells.append((r, col, round(soil["lon0"] + col * soil["dlon"], 4), round(soil["lat0"] + r * soil["dlat"], 4), label, CLASS_TO_SOIL.get(label)))
    con.execute("CREATE TABLE silver_soil_cells(row_i INTEGER, col_i INTEGER, lon DOUBLE, lat DOUBLE, texture_class VARCHAR, app_soil_type VARCHAR)")
    con.executemany("INSERT INTO silver_soil_cells VALUES (?,?,?,?,?,?)", cells)

    # ---------- gold: ready to use ----------
    con.execute("""CREATE TABLE gold_soil_type_share AS
      SELECT app_soil_type, COUNT(*) AS cells, ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS share_percent
      FROM silver_soil_cells WHERE app_soil_type IS NOT NULL GROUP BY app_soil_type ORDER BY cells DESC""")
    con.execute("""CREATE TABLE gold_crops_by_family AS
      SELECT family, COUNT(*) AS crops, string_agg(name_en, ', ' ORDER BY name_en) AS crop_names FROM silver_crops GROUP BY family ORDER BY crops DESC, family""")
    con.execute("""CREATE TABLE gold_crop_profile AS
      SELECT crop_id, name_en, crop_group, family, cycle_days_min, cycle_days_max,
             temp_opt_high - temp_opt_low AS temp_optimum_width_c, rain_opt_high - rain_opt_low AS rain_optimum_width_mm,
             ph_opt_high - ph_opt_low AS ph_optimum_width
      FROM silver_crops ORDER BY name_en""")
    con.execute("""CREATE TABLE gold_rotation_pairs AS
      SELECT a.crop_id AS after_crop, b.crop_id AS next_crop, 'legume follows cereal' AS rule
      FROM silver_crops a JOIN silver_crops b ON a.crop_group = 'cereal' AND b.family = 'Leguminosae'""")

    # ---------- quality checks ----------
    def check(name, sql, expect=True):
        value = con.execute(sql).fetchone()[0]
        ok = bool(value) if expect is True else value == expect
        manifest["checks"].append({"check": name, "ok": ok})
        return ok
    n_json = len(json.loads((SOURCES["ecocrop.json"]).read_text(encoding="utf8"))["crops"])
    check("silver_crops has one row per crop in the source", f"SELECT COUNT(*) = {n_json} FROM silver_crops")
    check("crop ids are unique", "SELECT COUNT(DISTINCT crop_id) = COUNT(*) FROM silver_crops")
    check("no crop is missing a name, family or group", "SELECT COUNT(*) = 0 FROM silver_crops WHERE name_en IS NULL OR family IS NULL OR crop_group IS NULL")
    check("temperature limits are in order", "SELECT COUNT(*) = 0 FROM silver_crops WHERE NOT (temp_min <= temp_opt_low AND temp_opt_low <= temp_opt_high AND temp_opt_high <= temp_max)")
    check("rainfall limits are in order", "SELECT COUNT(*) = 0 FROM silver_crops WHERE NOT (rain_min <= rain_opt_low AND rain_opt_low <= rain_opt_high AND rain_opt_high <= rain_max)")
    check("soil pH limits are in order and between 0 and 14", "SELECT COUNT(*) = 0 FROM silver_crops WHERE NOT (ph_min <= ph_opt_low AND ph_opt_low <= ph_opt_high AND ph_opt_high <= ph_max AND ph_min >= 0 AND ph_max <= 14)")
    check("growing cycle is positive and min <= max", "SELECT COUNT(*) = 0 FROM silver_crops WHERE NOT (cycle_days_min > 0 AND cycle_days_min <= cycle_days_max)")
    check(f"soil map has {soil['rows']} x {soil['cols']} cells", f"SELECT COUNT(*) = {soil['rows'] * soil['cols']} FROM silver_soil_cells")
    check("every mapped soil cell has an app soil type", "SELECT COUNT(*) = 0 FROM silver_soil_cells WHERE texture_class IS NOT NULL AND app_soil_type IS NULL")
    check("soil shares add up to 100 percent", "SELECT ABS(SUM(share_percent) - 100) < 0.5 FROM gold_soil_type_share")
    graph_path = ROOT / "public" / "graph.json"
    if graph_path.exists():
        g = json.loads(graph_path.read_text(encoding="utf8"))
        check("rotation pairs match the knowledge graph (same rule, two engines)", f"SELECT COUNT(*) = {g['counts']['followsWell']} FROM gold_rotation_pairs")

    # ---------- write Parquet and the manifest ----------
    for layer, prefix in (("silver", "silver_"), ("gold", "gold_")):
        for (t,) in con.execute(f"SELECT table_name FROM information_schema.tables WHERE table_name LIKE '{prefix}%' ORDER BY 1").fetchall():
            path = OUT / layer / f"{t[len(prefix):]}.parquet"
            con.execute(f"COPY {t} TO '{path.as_posix()}' (FORMAT PARQUET)")
            cols = [r[0] for r in con.execute(f"DESCRIBE {t}").fetchall()]
            manifest["layers"][layer].append({"table": path.name, "rows": con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], "columns": cols})
    (ROOT / "public" / "lakehouse-manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf8")
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf8")
    return con, manifest


if __name__ == "__main__":
    con, m = build()
    for layer, tables in m["layers"].items():
        print(f"\n{layer.upper()}")
        for t in tables:
            print("  ", t["table"], t.get("rows", ""), t.get("sha256", ""))
    print("\nQuality checks")
    for c in m["checks"]:
        print("  ", "ok  " if c["ok"] else "FAIL", c["check"])
    if "--query" in sys.argv:
        print(con.execute(sys.argv[sys.argv.index("--query") + 1]).fetchall())
    else:
        print("\nSoil types in the map (gold_soil_type_share):")
        for r in con.execute("SELECT * FROM gold_soil_type_share").fetchall():
            print("  ", r)
    if not all(c["ok"] for c in m["checks"]):
        sys.exit(1)
