#!/usr/bin/env python3
"""
Build Pure-Static GitHub Pages Deployment Bundle inside `carbonpulse_5cities/docs/`.

Exports:
  - docs/.nojekyll
  - docs/index.html, styles.css, app.js, vendor/*
  - docs/data/manifest.json
  - docs/data/<city>/summary.json, blocks_lite.geojson, corridors.geojson, sim_blocks.json
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd

APP_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = APP_ROOT / "frontend"
PROCESSED_DIR = APP_ROOT / "data" / "processed"
CONFIG_PATH = APP_ROOT / "config" / "cities.json"
DOCS_DIR = APP_ROOT / "docs"
DATA_OUT = DOCS_DIR / "data"


def build_sim_blocks_json(csv_path: Path, out_path: Path) -> int:
    """Convert blocks_table.csv into compact columnar JSON for ultra-fast browser simulation."""
    df = pd.read_csv(csv_path)
    # Keep active blocks only (vkt_wd > 0 or wd_visits > 0) for lean payload & exact metrics
    active = df[(df["vkt_wd"] > 0) | (df["wd_visits"] > 0)].copy()
    if active.empty:
        active = df.copy()

    def col_round(name: str, nd: int = 2):
        return [round(float(x), nd) for x in active[name].fillna(0.0).tolist()]

    aoi_list = []
    for nm, cat in zip(active["aoi_name"].fillna(""), active["aoi_cat"].fillna("")):
        s = str(nm).strip() or str(cat).strip() or "城市街区"
        aoi_list.append(s)

    payload = {
        "n": len(active),
        "id": [str(x) for x in active["block_id"].tolist()],
        "dist_name": [str(x) for x in active["district"].fillna("").tolist()],
        "aoi": aoi_list,
        "lng": col_round("lng", 5),
        "lat": col_round("lat", 5),
        "area": col_round("area_ha", 2),
        "dkm": col_round("dist_km", 2),
        "vkt": col_round("vkt_wd", 1),
        "art": col_round("art_vkt_share", 3),
        "co2_ttw": col_round("co2_ttw_t_yr", 2),
        "co2_wtw": col_round("co2_wtw_t_yr", 2),
        "trk_co2": col_round("trk_co2_t_yr", 2),
        "trk_s": col_round("trk_co2_share", 3),
        "tox": col_round("tox_int", 1),
        "vis": col_round("wd_visits", 1),
        "hum": col_round("human_dens", 1),
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(active)


def main():
    if DOCS_DIR.exists():
        shutil.rmtree(DOCS_DIR)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    DATA_OUT.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")

    # 1. Copy frontend assets
    for item in FRONTEND_DIR.iterdir():
        dst = DOCS_DIR / item.name
        if item.is_dir():
            shutil.copytree(item, dst)
        else:
            shutil.copy2(item, dst)

    # 2. Sync manifest with updated project title & author metadata
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    manifest = json.loads((PROCESSED_DIR / "five_cities_manifest.json").read_text(encoding="utf-8"))
    manifest["project"] = cfg["project"]
    manifest["mcp_configured"] = False
    manifest["mcp_endpoint"] = "https://aicloud.amap.com/rest/api/qianyu/mcp"
    (PROCESSED_DIR / "five_cities_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA_OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # 3. Copy city spatial artifacts + build compact sim_blocks.json
    total_bytes = 0
    for c in manifest["cities"]:
        cid = c["city_id"]
        src_dir = PROCESSED_DIR / cid
        dst_dir = DATA_OUT / cid
        dst_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("summary.json", "blocks_lite.geojson", "corridors.geojson"):
            sp = src_dir / fname
            if sp.exists():
                dp = dst_dir / fname
                shutil.copy2(sp, dp)
                total_bytes += dp.stat().st_size
        csv_p = src_dir / "blocks_table.csv"
        if csv_p.exists():
            sp_out = dst_dir / "sim_blocks.json"
            n_act = build_sim_blocks_json(csv_p, sp_out)
            total_bytes += sp_out.stat().st_size
            print(f"  [{cid:8s}] exported summary + geojson + sim_blocks ({n_act:,} active units, {sp_out.stat().st_size/1024:.0f} KB)")

    print(f"\nStatic GitHub Pages site built at {DOCS_DIR} (data payload: {total_bytes/1e6:.2f} MB)")


if __name__ == "__main__":
    main()
