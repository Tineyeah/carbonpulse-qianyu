#!/usr/bin/env python3
"""
Five-City CarbonPulse-Qianyu Spatial Carbon & Human Exposure Modeling Engine.

Processes real Amap Qianyu datasets (road_traffic_count + grid_traffic_stats)
and road-delineated natural urban block topologies (GCJ-02) to compute:
  1. VKT-conserving boundary allocation separating arterial vs. local tiers
  2. Joint vehicle-type x powertrain CO2 emissions (TTW & WTW) and PM/NOx toxicity
  3. Block-level Emission-Weighted Human Exposure Index (EWHEI) & Gini inequality
  4. 62-day temporal carbon dynamics (workday / weekend / National Day holiday)
  5. Heavy-truck & NEV brand spectrum + top intervention corridors & hotspots

Supports:
  - Xi'an (full real data in workspace)
  - Yulin-Hengshan (full real data in workspace)
  - Nanchang (real natural blocks in workspace; auto-ingests Qianyu CSVs once collected)
  - Shanghai & Beijing (auto-ingests Qianyu CSVs from data/raw/<city>/ via 500m spatial units or SHP)
"""

from __future__ import annotations

import csv
import datetime
import json
import math
import os
import struct
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box
from shapely.strtree import STRtree
from shapely.validation import make_valid

APP_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = APP_ROOT.parent
CONFIG_PATH = APP_ROOT / "config" / "cities.json"
OUT_ROOT = APP_ROOT / "data" / "processed"
OUT_ROOT.mkdir(parents=True, exist_ok=True)

HEAVY_TRUCK_BRANDS = {
    "一汽解放", "陕汽重卡", "东风商用车", "青岛解放", "福田欧曼", "大运重卡",
    "中国重汽", "豪沃", "乘龙汽车", "红岩", "江淮格尔发", "三一重工", "北奔重汽",
    "远程", "福田奥铃", "江铃", "庆铃", "福田", "解放", "东风", "徐工",
    "宇通", "金龙", "中通客车", "陕汽", "江淮", "福田时代", "跃进"
}

EV_FLAGSHIP_BRANDS = {
    "比亚迪", "特斯拉", "理想", "蔚来", "小鹏", "问界", "极氪", "零跑",
    "埃安", "广汽埃安", "哪吒", "深蓝", "北汽新能源", "几何", "银河",
    "方程豹", "腾势", "小米", "智己", "岚图", "阿维塔", "极狐", "欧拉", "远程"
}


# ---------------------------------------------------------------------------
# Helpers: Shapefile Reader (GCJ-02 native, zero external GIS binary deps)
# ---------------------------------------------------------------------------
def ring_signed_area(coords: list[tuple[float, float]]) -> float:
    area = 0.0
    for i in range(len(coords) - 1):
        area += coords[i][0] * coords[i + 1][1] - coords[i + 1][0] * coords[i][1]
    return 0.5 * area


def read_dbf(path: Path) -> list[dict]:
    with open(path, "rb") as f:
        hdr = f.read(32)
        nrec, hdr_len, rec_len = struct.unpack("<IHH", hdr[4:12])
        fields = []
        while True:
            b = f.read(1)
            if b == b"\x0d" or not b:
                break
            fld = b + f.read(31)
            name = fld[:11].split(b"\x00")[0].decode("ascii")
            ftype = chr(fld[11])
            flen = fld[16]
            fields.append((name, ftype, flen))
        f.seek(hdr_len)
        rows = []
        for _ in range(nrec):
            rec = f.read(rec_len)
            if not rec or rec[0:1] == b"*":
                continue
            row = {}
            pos = 1
            for name, ftype, flen in fields:
                raw = rec[pos : pos + flen].decode("utf-8", errors="replace").strip()
                if ftype == "N" and raw != "":
                    try:
                        row[name] = float(raw) if "." in raw else int(raw)
                    except ValueError:
                        row[name] = 0
                else:
                    row[name] = raw
                pos += flen
            rows.append(row)
        return rows


def read_shp_polygons(
    shp_path: Path, center_lng: float, center_lat: float
) -> tuple[list[Polygon | MultiPolygon], list[Polygon | MultiPolygon]]:
    """Return both metric-projected geometries and original GCJ-02 geometries."""
    kx = 111320.0 * math.cos(math.radians(center_lat))
    ky = 110924.0
    geoms_m = []
    geoms_ll = []
    with open(shp_path, "rb") as f:
        f.read(100)
        while True:
            rhdr = f.read(8)
            if len(rhdr) < 8:
                break
            _, content_len_words = struct.unpack(">II", rhdr)
            content = f.read(content_len_words * 2)
            shape_type = struct.unpack("<i", content[:4])[0]
            if shape_type == 0:
                geoms_m.append(Polygon())
                geoms_ll.append(Polygon())
                continue
            num_parts, num_points = struct.unpack("<ii", content[36:44])
            parts = list(struct.unpack(f"<{num_parts}i", content[44 : 44 + 4 * num_parts]))
            pts_off = 44 + 4 * num_parts
            raw_pts = struct.unpack(f"<{2 * num_points}d", content[pts_off : pts_off + 16 * num_points])
            pts_ll = [(raw_pts[2 * i], raw_pts[2 * i + 1]) for i in range(num_points)]
            pts_m = [((x - center_lng) * kx, (y - center_lat) * ky) for x, y in pts_ll]

            part_indices = parts + [num_points]
            for pts_list, target in ((pts_m, geoms_m), (pts_ll, geoms_ll)):
                outers, holes = [], []
                for p in range(num_parts):
                    ring = pts_list[part_indices[p] : part_indices[p + 1]]
                    if len(ring) < 4:
                        continue
                    if ring[0] != ring[-1]:
                        ring = ring + [ring[0]]
                    if ring_signed_area(ring) <= 0:
                        outers.append(ring)
                    else:
                        holes.append(ring)
                if not outers and holes:
                    outers, holes = holes, []
                if not outers:
                    poly = Polygon()
                elif len(outers) == 1:
                    poly = Polygon(outers[0], holes)
                else:
                    outer_polys = [Polygon(r) for r in outers]
                    assigned = [[] for _ in outers]
                    for h in holes:
                        hp = Point(h[0])
                        placed = False
                        for idx, op in enumerate(outer_polys):
                            if op.contains(hp):
                                assigned[idx].append(h)
                                placed = True
                                break
                        if not placed:
                            outer_polys.append(Polygon(h))
                            assigned.append([])
                    polys = [Polygon(op.exterior.coords, ah) for op, ah in zip(outer_polys, assigned)]
                    poly = MultiPolygon(polys) if len(polys) > 1 else polys[0]
                if not poly.is_valid:
                    poly = make_valid(poly)
                target.append(poly)
    return geoms_m, geoms_ll


def parse_dist(s: str) -> dict[str, int]:
    out = {}
    if not s:
        return out
    for part in s.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            try:
                out[k] = int(v)
            except ValueError:
                pass
    return out


def is_arterial_road(rc: str) -> bool:
    if not rc:
        return False
    for code in rc.split(";"):
        c = code.strip()
        if c in ("41000", "42000", "43000", "44000", "51000"):
            return True
    return False


def date_regime(ds: str) -> str:
    if "20261001" <= ds <= "20261007":
        return "holiday"
    if ds in ("20260927", "20261010"):
        return "workday"
    try:
        dt = datetime.date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
        return "weekend" if dt.weekday() >= 5 else "workday"
    except Exception:
        return "workday"


def gini_coefficient(values: np.ndarray, weights: np.ndarray | None = None) -> float:
    x = np.asarray(values, dtype=np.float64)
    if weights is None:
        w = np.ones_like(x)
    else:
        w = np.asarray(weights, dtype=np.float64)
    mask = np.isfinite(x) & np.isfinite(w) & (w > 0) & (x >= 0)
    x, w = x[mask], w[mask]
    if len(x) < 2 or np.sum(x * w) <= 0:
        return 0.0
    order = np.argsort(x)
    x = x[order]
    w = w[order]
    cum_w = np.cumsum(w)
    cum_xw = np.cumsum(x * w)
    total_w = cum_w[-1]
    total_xw = cum_xw[-1]
    # Trapezoidal Lorenz area
    lorenz_x = np.concatenate(([0.0], cum_w / total_w))
    lorenz_y = np.concatenate(([0.0], cum_xw / total_xw))
    area = float(np.trapezoid(lorenz_y, lorenz_x)) if hasattr(np, "trapezoid") else float(np.trapz(lorenz_y, lorenz_x))
    return float(max(0.0, min(1.0, 1.0 - 2.0 * area)))


def geom_to_geojson_coords(geom, precision: int = 5):
    def fmt_ring(ring):
        return [[round(x, precision), round(y, precision)] for x, y in ring.coords]

    if geom.geom_type == "Polygon":
        if geom.is_empty:
            return None
        rings = [fmt_ring(geom.exterior)] + [fmt_ring(i) for i in geom.interiors]
        return {"type": "Polygon", "coordinates": rings}
    elif geom.geom_type == "MultiPolygon":
        polys = []
        for p in geom.geoms:
            if not p.is_empty:
                polys.append([fmt_ring(p.exterior)] + [fmt_ring(i) for i in p.interiors])
        if not polys:
            return None
        return {"type": "MultiPolygon", "coordinates": polys}
    elif geom.geom_type == "LineString":
        if geom.is_empty:
            return None
        return {"type": "LineString", "coordinates": [[round(x, precision), round(y, precision)] for x, y in geom.coords]}
    elif geom.geom_type == "MultiLineString":
        lines = []
        for l in geom.geoms:
            if not l.is_empty:
                lines.append([[round(x, precision), round(y, precision)] for x, y in l.coords])
        if not lines:
            return None
        return {"type": "MultiLineString", "coordinates": lines}
    return None


def compute_link_emissions(
    veh: float,
    lkm: float,
    ct: dict[str, int],
    cp: dict[str, int],
    ef: dict,
) -> dict[str, float]:
    """
    Jointly allocate vehicle types (PC / Bus / Truck) and powertrain types
    (Gasoline / PHEV / HEV / BEV / Diesel / LNG) using physical consistency,
    returning daily TTW CO2 (kg), WTW CO2 (kg), truck CO2 (kg),
    EV-avoided CO2 (kg), and PM/NOx toxicity-weighted load.
    """
    vkt = veh * lkm
    if vkt <= 0:
        return {
            "vkt": 0.0, "co2_ttw_kg": 0.0, "co2_wtw_kg": 0.0,
            "truck_co2_ttw_kg": 0.0, "pc_co2_ttw_kg": 0.0,
            "ev_saved_ttw_kg": 0.0, "toxicity_load": 0.0,
            "truck_vkt": 0.0, "ev_vkt": 0.0, "bev_vkt": 0.0,
            "diesel_vkt": 0.0, "lng_vkt": 0.0, "gas_vkt": 0.0,
        }

    known_ct = sum(v for k, v in ct.items() if k != "unknown")
    known_cp = sum(v for k, v in cp.items() if k != "unknown")

    if known_ct > 0:
        s_pc = ct.get("0", 0) / known_ct
        s_bus = ct.get("1", 0) / known_ct
        s_trk = ct.get("2", 0) / known_ct
    else:
        s_pc, s_bus, s_trk = 0.92, 0.005, 0.075

    if known_cp > 0:
        p_gas = cp.get("0", 0) / known_cp
        p_phev = cp.get("1", 0) / known_cp
        p_hev = cp.get("2", 0) / known_cp
        p_bev = cp.get("3", 0) / known_cp
        p_dsl = cp.get("4", 0) / known_cp
        p_lng = cp.get("5", 0) / known_cp
    else:
        p_gas, p_phev, p_hev, p_bev, p_dsl, p_lng = 0.65, 0.05, 0.03, 0.22, 0.045, 0.005

    # Allocate diesel & LNG primarily to heavy trucks (physical fleet structure)
    trk_dsl = min(s_trk, p_dsl)
    rem_trk = max(0.0, s_trk - trk_dsl)
    trk_lng = min(rem_trk, p_lng)
    rem_trk = max(0.0, rem_trk - trk_lng)
    # Remaining light/urban trucks split across gasoline & electric light trucks
    trk_bev = rem_trk * min(0.35, p_bev / max(p_bev + p_gas + p_phev, 1e-6))
    trk_gas = max(0.0, rem_trk - trk_bev)

    # Remaining powertrain shares go to passenger cars (+ small bus slice)
    rem_dsl = max(0.0, p_dsl - trk_dsl)
    rem_lng = max(0.0, p_lng - trk_lng)
    rem_gas = max(0.0, p_gas - trk_gas)
    rem_bev = max(0.0, p_bev - trk_bev)
    rem_phev = p_phev
    rem_hev = p_hev

    pc_pool = rem_gas + rem_bev + rem_phev + rem_hev + rem_dsl + rem_lng
    if pc_pool > 1e-9:
        scale_pc = s_pc / pc_pool
        pc_gas = rem_gas * scale_pc
        pc_bev = rem_bev * scale_pc
        pc_phev = rem_phev * scale_pc
        pc_hev = rem_hev * scale_pc
        pc_dsl = rem_dsl * scale_pc
        pc_oth = rem_lng * scale_pc
    else:
        pc_gas, pc_bev, pc_phev, pc_hev, pc_dsl, pc_oth = s_pc, 0, 0, 0, 0, 0

    ttw = ef["co2_g_per_km_ttw"]
    wtw = ef["co2_g_per_km_wtw"]
    tox = ef["toxicity_weight_pm_nox"]

    # Weighted emission factors (g / km)
    trk_ttw_g = (
        trk_dsl * ttw["truck_diesel"]
        + trk_lng * ttw["truck_lng"]
        + trk_gas * ttw["truck_gasoline"]
        + trk_bev * ttw["truck_bev"]
    )
    pc_ttw_g = (
        pc_gas * ttw["pc_gasoline"]
        + pc_phev * ttw["pc_phev"]
        + pc_hev * ttw["pc_hev"]
        + pc_bev * ttw["pc_bev"]
        + pc_dsl * ttw["pc_diesel"]
        + pc_oth * ttw["pc_other"]
    )
    bus_ttw_g = s_bus * ttw["bus_avg"]

    total_ttw_g = trk_ttw_g + pc_ttw_g + bus_ttw_g
    total_wtw_g = (
        trk_dsl * wtw["truck_diesel"]
        + trk_lng * wtw["truck_lng"]
        + trk_gas * wtw["truck_gasoline"]
        + trk_bev * wtw["truck_bev"]
        + pc_gas * wtw["pc_gasoline"]
        + pc_phev * wtw["pc_phev"]
        + pc_hev * wtw["pc_hev"]
        + pc_bev * wtw["pc_bev"]
        + pc_dsl * wtw["pc_diesel"]
        + pc_oth * wtw["pc_other"]
        + s_bus * wtw["bus_avg"]
    )

    tox_factor = (
        trk_dsl * tox["truck_diesel"]
        + trk_lng * tox["truck_lng"]
        + trk_gas * tox["truck_gasoline"]
        + trk_bev * tox["truck_bev"]
        + pc_gas * tox["pc_gasoline"]
        + pc_phev * tox["pc_phev"]
        + pc_hev * tox["pc_hev"]
        + pc_bev * tox["pc_bev"]
        + pc_dsl * tox["pc_diesel"]
        + pc_oth * tox["pc_other"]
        + s_bus * tox["bus_avg"]
    )

    # Counterfactual CO2 avoided by NEVs vs. conventional ICE equivalents (g/km)
    ev_saved_g = (
        pc_bev * (ttw["pc_gasoline"] - ttw["pc_bev"])
        + pc_phev * (ttw["pc_gasoline"] - ttw["pc_phev"])
        + pc_hev * (ttw["pc_gasoline"] - ttw["pc_hev"])
        + trk_bev * (ttw["truck_diesel"] - ttw["truck_bev"])
    )

    return {
        "vkt": vkt,
        "co2_ttw_kg": vkt * total_ttw_g / 1000.0,
        "co2_wtw_kg": vkt * total_wtw_g / 1000.0,
        "truck_co2_ttw_kg": vkt * trk_ttw_g / 1000.0,
        "pc_co2_ttw_kg": vkt * (pc_ttw_g + bus_ttw_g) / 1000.0,
        "ev_saved_ttw_kg": vkt * ev_saved_g / 1000.0,
        "toxicity_load": vkt * tox_factor,
        "truck_vkt": vkt * s_trk,
        "ev_vkt": vkt * (p_bev + p_phev + p_hev),
        "bev_vkt": vkt * p_bev,
        "diesel_vkt": vkt * p_dsl,
        "lng_vkt": vkt * p_lng,
        "gas_vkt": vkt * p_gas,
    }


def resolve_city_paths(city_cfg: dict) -> dict:
    """Locate available shapefile, grid CSV, and road CSV files for a city."""
    cid = city_cfg["id"]
    raw_dir = APP_ROOT / city_cfg.get("raw_dir", f"data/raw/{cid}")

    blocks_shp = None
    if city_cfg.get("blocks_shp"):
        p = (APP_ROOT / city_cfg["blocks_shp"]).resolve()
        if p.exists():
            blocks_shp = p
    if blocks_shp is None and raw_dir.exists():
        shps = sorted(raw_dir.glob("*blocks*.shp"))
        if shps:
            blocks_shp = shps[0]

    grid_csv = None
    if city_cfg.get("grid_csv"):
        p = (APP_ROOT / city_cfg["grid_csv"]).resolve()
        if p.exists() and p.stat().st_size > 100:
            grid_csv = p
    if grid_csv is None and raw_dir.exists():
        merged_g = raw_dir / "merged_grid_traffic.csv"
        if merged_g.exists() and merged_g.stat().st_size > 100:
            grid_csv = merged_g
        else:
            gcsvs = sorted(p for p in raw_dir.glob("*grid*.csv") if p.stat().st_size > 100)
            if gcsvs:
                grid_csv = gcsvs[0]

    road_csvs = []
    for rel in city_cfg.get("road_csvs", []):
        p = (APP_ROOT / rel).resolve()
        if p.exists() and p.stat().st_size > 100:
            road_csvs.append(p)
    if not road_csvs and raw_dir.exists():
        road_csvs = sorted(
            p for p in raw_dir.glob("road_traffic*.csv") if p.stat().st_size > 100
        )

    return {
        "blocks_shp": blocks_shp,
        "grid_csv": grid_csv,
        "road_csvs": road_csvs,
        "raw_dir": raw_dir,
    }


def build_dynamic_hex_or_square_cells(
    road_bounds_m: tuple[float, float, float, float],
    center_lng: float,
    center_lat: float,
    cell_size_m: float = 500.0,
    boundary_file: Path | None = None,
):
    """Build 500m spatial analysis blocks clipped cleanly to city ring boundary (if present)."""
    kx = 111320.0 * math.cos(math.radians(center_lat))
    ky = 110924.0
    clip_poly_m = None
    if boundary_file and boundary_file.exists():
        gj = json.loads(boundary_file.read_text(encoding="utf-8"))
        if gj.get("type") == "Polygon":
            ring_m = [((p[0] - center_lng) * kx, (p[1] - center_lat) * ky) for p in gj["coordinates"][0]]
            clip_poly_m = make_valid(Polygon(ring_m))
            road_bounds_m = clip_poly_m.bounds

    minx, miny, maxx, maxy = road_bounds_m
    xs = np.arange(minx, maxx + cell_size_m, cell_size_m)
    ys = np.arange(miny, maxy + cell_size_m, cell_size_m)
    geoms_m, geoms_ll, attrs = [], [], []
    idx = 0
    for x0 in xs[:-1]:
        for y0 in ys[:-1]:
            x1, y1 = x0 + cell_size_m, y0 + cell_size_m
            cell_m = box(x0, y0, x1, y1)
            if clip_poly_m is not None and not clip_poly_m.intersects(cell_m):
                continue
            idx += 1
            geoms_m.append(cell_m)
            geoms_ll.append(
                box(
                    center_lng + x0 / kx,
                    center_lat + y0 / ky,
                    center_lng + x1 / kx,
                    center_lat + y1 / ky,
                )
            )
            attrs.append(
                {
                    "block_id": f"G{idx:05d}",
                    "district": "环内核心单元",
                    "aoi_cat": "",
                    "aoi_name": "",
                }
            )
    return geoms_m, geoms_ll, attrs


def process_city(city_cfg: dict, ef: dict) -> dict:
    t0 = time.time()
    cid = city_cfg["id"]
    cname = city_cfg["name"]
    center_lng, center_lat = city_cfg["center"]
    kx = 111320.0 * math.cos(math.radians(center_lat))
    ky = 110924.0
    out_dir = OUT_ROOT / cid
    out_dir.mkdir(parents=True, exist_ok=True)

    paths = resolve_city_paths(city_cfg)
    has_blocks = paths["blocks_shp"] is not None
    has_roads = len(paths["road_csvs"]) > 0
    has_grids = paths["grid_csv"] is not None

    print(f"\n================ [{cname} / {cid}] ================")
    print(f"  blocks_shp: {paths['blocks_shp']}")
    print(f"  grid_csv  : {paths['grid_csv']}")
    print(f"  road_csvs : {[p.name for p in paths['road_csvs']]}")

    # Case 1: No road traffic & no natural blocks yet (Shanghai / Beijing before user runs collector)
    if not has_roads and not has_blocks:
        summary = {
            "city_id": cid,
            "name": cname,
            "en_name": city_cfg["en_name"],
            "tier": city_cfg["tier"],
            "archetype": city_cfg["archetype"],
            "center": city_cfg["center"],
            "center_name": city_cfg["center_name"],
            "zoom": city_cfg["zoom"],
            "adcodes": city_cfg["adcodes"],
            "district_names": city_cfg.get("district_names", []),
            "status": "awaiting_qianyu_data",
            "status_label": "待接入千舆实时采集 (一键脚本已就绪)",
            "default_policy": city_cfg["default_policy"],
            "collect_command": f"export QIANYU_API_KEY=<你的Key> && python3 data_pipeline/collect_5cities_qianyu.py run {cid}",
            "kpis": None,
            "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  -> Registered onboarding slot for {cname} (awaiting Qianyu API ingestion).")
        return summary

    # Load natural block geometries if available
    if has_blocks:
        dbf_path = paths["blocks_shp"].with_suffix(".dbf")
        attrs = read_dbf(dbf_path)
        geoms_m, geoms_ll = read_shp_polygons(paths["blocks_shp"], center_lng, center_lat)
        n_blocks = len(geoms_m)
        print(f"  Loaded {n_blocks:,} natural urban blocks from {paths['blocks_shp'].name}")
    else:
        attrs, geoms_m, geoms_ll = [], [], []
        n_blocks = 0

    # Case 2: Has natural blocks (e.g., Nanchang 3,625 blocks) but awaiting Qianyu traffic/grid CSVs
    if not has_roads:
        # Export real natural block topology & AOI geometry immediately so user can explore Nanchang's blocks!
        areas_ha = np.array([max(g.area / 10000.0, 0.01) for g in geoms_m])
        districts = Counter(str(a.get("district", "中心城区")) for a in attrs)
        aoi_cats = Counter(str(a.get("aoi_cat", "")) for a in attrs if a.get("aoi_cat"))
        features = []
        for i in range(n_blocks):
            g_simp = geoms_ll[i].simplify(0.00012, preserve_topology=True)
            gj = geom_to_geojson_coords(g_simp, precision=5)
            if not gj:
                continue
            a = attrs[i]
            features.append({
                "type": "Feature",
                "geometry": gj,
                "properties": {
                    "block_id": str(a.get("block_id", f"B{i+1}")),
                    "district": str(a.get("district", "")),
                    "area_ha": round(float(areas_ha[i]), 2),
                    "aoi_cat": str(a.get("aoi_cat", "")),
                    "aoi_name": str(a.get("aoi_name", "")),
                    "is_aoi": int(a.get("is_aoi", 0) or 0),
                    "nb_cnt": int(a.get("nb_cnt", 0) or 0),
                    "quadrant": "Awaiting_Traffic",
                },
            })
        (out_dir / "blocks_lite.geojson").write_text(
            json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        summary = {
            "city_id": cid,
            "name": cname,
            "en_name": city_cfg["en_name"],
            "tier": city_cfg["tier"],
            "archetype": city_cfg["archetype"],
            "center": city_cfg["center"],
            "center_name": city_cfg["center_name"],
            "zoom": city_cfg["zoom"],
            "adcodes": city_cfg["adcodes"],
            "district_names": city_cfg.get("district_names", list(districts.keys())),
            "status": "topology_ready_awaiting_traffic",
            "status_label": f"自然街区拓扑已就绪 ({n_blocks:,}块) · 待拉取千舆车流/人流",
            "default_policy": city_cfg["default_policy"],
            "collect_command": f"export QIANYU_API_KEY=<你的Key> && python3 data_pipeline/collect_5cities_qianyu.py run {cid}",
            "kpis": {
                "n_blocks": n_blocks,
                "total_area_km2": round(float(areas_ha.sum() / 100.0), 2),
                "median_block_ha": round(float(np.median(areas_ha)), 2),
                "aoi_block_count": int(sum(1 for a in attrs if int(a.get("is_aoi", 0) or 0) == 1)),
                "districts": dict(districts),
                "aoi_categories": dict(aoi_cats),
            },
            "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  -> Exported {len(features):,} real natural block polygons for {cname} (awaiting Qianyu traffic).")
        return summary

    # ------------------------------------------------------------------
    # Case 3: FULL REAL DATA PROCESSING (Xi'an, Yulin-Hengshan, or any ingested city!)
    # ------------------------------------------------------------------
    # Step A: Parse road traffic CSVs (62 days)
    print(f"  [1/4] Parsing {len(paths['road_csvs'])} road traffic CSV file(s)...")
    link_geom_m: dict[tuple, MultiLineString | LineString] = {}
    link_geom_ll: dict[tuple, MultiLineString | LineString] = {}
    link_len_km: dict[tuple, float] = {}
    link_acc = defaultdict(lambda: {
        "wd_days": 0, "hol_days": 0, "wknd_days": 0, "all_days": 0,
        "wd_veh": 0.0, "hol_veh": 0.0, "all_veh": 0.0,
        "wd_vkt": 0.0, "hol_vkt": 0.0,
        "wd_co2_ttw": 0.0, "wd_co2_wtw": 0.0, "hol_co2_ttw": 0.0,
        "wd_trk_co2": 0.0, "wd_pc_co2": 0.0, "wd_ev_saved": 0.0,
        "wd_tox": 0.0, "wd_trk_vkt": 0.0, "wd_ev_vkt": 0.0, "wd_bev_vkt": 0.0,
        "wd_dsl_vkt": 0.0, "wd_lng_vkt": 0.0, "wd_gas_vkt": 0.0,
        "brands": Counter(),
    })
    daily_ts = defaultdict(lambda: {
        "regime": "", "n_links": 0, "veh": 0.0, "vkt": 0.0,
        "art_vkt": 0.0, "loc_vkt": 0.0,
        "co2_ttw_t": 0.0, "co2_wtw_t": 0.0, "trk_co2_t": 0.0, "ev_saved_t": 0.0,
        "tox": 0.0, "trk_vkt": 0.0, "ev_vkt": 0.0, "bev_vkt": 0.0,
        "dsl_vkt": 0.0, "lng_vkt": 0.0, "gas_vkt": 0.0,
    })
    city_brands = Counter()
    city_power = Counter()
    city_cartype = Counter()

    all_road_bounds = [1e18, 1e18, -1e18, -1e18]

    for rf in paths["road_csvs"]:
        with open(rf, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                ds = row["ds"].strip()
                reg = date_regime(ds)
                lname = row.get("linkNameChn", "").strip() or "未命名道路"
                ldir = row.get("direction", "").strip()
                rc = row.get("roadClass", "").strip()
                key = (lname, ldir, rc)
                try:
                    veh = float(row["vehicleCount"])
                except Exception:
                    continue
                art = is_arterial_road(rc)

                if key not in link_len_km:
                    try:
                        gj = json.loads(row["linkCoors"])
                    except Exception:
                        continue
                    lines_m, lines_ll = [], []
                    if gj.get("type") == "MultiLineString":
                        for seg in gj["coordinates"]:
                            if len(seg) >= 2:
                                lines_ll.append(LineString([(p[0], p[1]) for p in seg]))
                                lines_m.append(LineString([((p[0] - center_lng) * kx, (p[1] - center_lat) * ky) for p in seg]))
                    elif gj.get("type") == "LineString" and len(gj.get("coordinates", [])) >= 2:
                        seg = gj["coordinates"]
                        lines_ll.append(LineString([(p[0], p[1]) for p in seg]))
                        lines_m.append(LineString([((p[0] - center_lng) * kx, (p[1] - center_lat) * ky) for p in seg]))
                    if not lines_m:
                        continue
                    gm = MultiLineString(lines_m) if len(lines_m) > 1 else lines_m[0]
                    gl = MultiLineString(lines_ll) if len(lines_ll) > 1 else lines_ll[0]
                    link_geom_m[key] = gm
                    link_geom_ll[key] = gl
                    link_len_km[key] = gm.length / 1000.0
                    bx = gm.bounds
                    all_road_bounds[0] = min(all_road_bounds[0], bx[0])
                    all_road_bounds[1] = min(all_road_bounds[1], bx[1])
                    all_road_bounds[2] = max(all_road_bounds[2], bx[2])
                    all_road_bounds[3] = max(all_road_bounds[3], bx[3])

                lkm = link_len_km[key]
                if lkm <= 0.001:
                    continue

                ct = parse_dist(row.get("carTypeDist", ""))
                cp = parse_dist(row.get("carPowerTypeDist", ""))
                em = compute_link_emissions(veh, lkm, ct, cp, ef)

                # Accumulate brand & fleet histograms (sample every row cleanly)
                for k, v in ct.items():
                    if k != "unknown":
                        city_cartype[k] += v
                for k, v in cp.items():
                    if k != "unknown":
                        city_power[k] += v

                dt = daily_ts[ds]
                dt["regime"] = reg
                dt["n_links"] += 1
                dt["veh"] += veh
                dt["vkt"] += em["vkt"]
                if art:
                    dt["art_vkt"] += em["vkt"]
                else:
                    dt["loc_vkt"] += em["vkt"]
                dt["co2_ttw_t"] += em["co2_ttw_kg"] / 1000.0
                dt["co2_wtw_t"] += em["co2_wtw_kg"] / 1000.0
                dt["trk_co2_t"] += em["truck_co2_ttw_kg"] / 1000.0
                dt["ev_saved_t"] += em["ev_saved_ttw_kg"] / 1000.0
                dt["tox"] += em["toxicity_load"]
                dt["trk_vkt"] += em["truck_vkt"]
                dt["ev_vkt"] += em["ev_vkt"]
                dt["bev_vkt"] += em["bev_vkt"]
                dt["dsl_vkt"] += em["diesel_vkt"]
                dt["lng_vkt"] += em["lng_vkt"]
                dt["gas_vkt"] += em["gas_vkt"]

                la = link_acc[key]
                la["all_days"] += 1
                la["all_veh"] += veh
                if reg == "workday":
                    la["wd_days"] += 1
                    la["wd_veh"] += veh
                    la["wd_vkt"] += em["vkt"]
                    la["wd_co2_ttw"] += em["co2_ttw_kg"]
                    la["wd_co2_wtw"] += em["co2_wtw_kg"]
                    la["wd_trk_co2"] += em["truck_co2_ttw_kg"]
                    la["wd_pc_co2"] += em["pc_co2_ttw_kg"]
                    la["wd_ev_saved"] += em["ev_saved_ttw_kg"]
                    la["wd_tox"] += em["toxicity_load"]
                    la["wd_trk_vkt"] += em["truck_vkt"]
                    la["wd_ev_vkt"] += em["ev_vkt"]
                    la["wd_bev_vkt"] += em["bev_vkt"]
                    la["wd_dsl_vkt"] += em["diesel_vkt"]
                    la["wd_lng_vkt"] += em["lng_vkt"]
                    la["wd_gas_vkt"] += em["gas_vkt"]
                    # Parse brands on workday sample (first 8 days per link to stay fast & exact!)
                    if la["wd_days"] <= 8:
                        for bitem in row.get("carBrandDist", "").split(";"):
                            if ":" in bitem:
                                bk, bv = bitem.split(":", 1)
                                if bk != "unknown":
                                    try:
                                        bvi = int(bv)
                                        la["brands"][bk] += bvi
                                        city_brands[bk] += bvi
                                    except ValueError:
                                        pass
                elif reg == "holiday":
                    la["hol_days"] += 1
                    la["hol_veh"] += veh
                    la["hol_vkt"] += em["vkt"]
                    la["hol_co2_ttw"] += em["co2_ttw_kg"]
                else:
                    la["wknd_days"] += 1

    print(f"  Aggregated {len(link_acc):,} unique directed road links across {len(daily_ts)} days.")

    # If city had no natural block SHP (e.g., newly collected Shanghai/Beijing), create 500m cells clipped to ring boundary
    if not has_blocks:
        bf = (APP_ROOT / city_cfg["boundary_file"]).resolve() if city_cfg.get("boundary_file") else None
        geoms_m, geoms_ll, attrs = build_dynamic_hex_or_square_cells(
            tuple(all_road_bounds), center_lng, center_lat, cell_size_m=500.0, boundary_file=bf
        )
        n_blocks = len(geoms_m)
        print(f"  Generated {n_blocks:,} dynamic 500m spatial cells for {cname}.")

    # Step B: VKT-conserving 35m buffer allocation to spatial blocks
    print(f"  [2/4] Allocating VKT, CO2 & toxicity to {n_blocks:,} blocks (VKT-conserving 35m buffer)...")
    block_tree = STRtree(geoms_m)
    areas_m2 = np.array([max(g.area, 1.0) for g in geoms_m], dtype=np.float64)
    areas_ha = np.maximum(areas_m2 / 10000.0, 0.05)

    # Precompute block centroids & distance to city center
    cx_ll = np.zeros(n_blocks)
    cy_ll = np.zeros(n_blocks)
    dist_center_km = np.zeros(n_blocks)
    for i, gm in enumerate(geoms_m):
        rp = gm.representative_point()
        dist_center_km[i] = math.hypot(rp.x, rp.y) / 1000.0
        cx_ll[i] = center_lng + rp.x / kx
        cy_ll[i] = center_lat + rp.y / ky

    blk_vkt_wd = np.zeros(n_blocks)
    blk_art_vkt_wd = np.zeros(n_blocks)
    blk_loc_vkt_wd = np.zeros(n_blocks)
    blk_co2_ttw_day = np.zeros(n_blocks)  # kg/day
    blk_co2_wtw_day = np.zeros(n_blocks)  # kg/day
    blk_hol_co2_day = np.zeros(n_blocks)
    blk_trk_co2_day = np.zeros(n_blocks)
    blk_pc_co2_day = np.zeros(n_blocks)
    blk_ev_saved_day = np.zeros(n_blocks)
    blk_tox_day = np.zeros(n_blocks)
    blk_trk_vkt = np.zeros(n_blocks)
    blk_ev_vkt = np.zeros(n_blocks)
    blk_bev_vkt = np.zeros(n_blocks)
    blk_dsl_vkt = np.zeros(n_blocks)
    blk_lng_vkt = np.zeros(n_blocks)
    blk_road_len_km = np.zeros(n_blocks)
    blk_art_len_km = np.zeros(n_blocks)

    corridor_records = []

    for key, la in link_acc.items():
        if la["wd_days"] == 0:
            continue
        wd_n = float(la["wd_days"])
        hol_n = float(max(la["hol_days"], 1))
        avg_vkt = la["wd_vkt"] / wd_n
        avg_ttw = la["wd_co2_ttw"] / wd_n
        avg_wtw = la["wd_co2_wtw"] / wd_n
        avg_hol_ttw = (la["hol_co2_ttw"] / hol_n) if la["hol_days"] > 0 else avg_ttw
        avg_trk_co2 = la["wd_trk_co2"] / wd_n
        avg_pc_co2 = la["wd_pc_co2"] / wd_n
        avg_ev_saved = la["wd_ev_saved"] / wd_n
        avg_tox = la["wd_tox"] / wd_n
        avg_trk_vkt = la["wd_trk_vkt"] / wd_n
        avg_ev_vkt = la["wd_ev_vkt"] / wd_n
        avg_bev_vkt = la["wd_bev_vkt"] / wd_n
        avg_dsl_vkt = la["wd_dsl_vkt"] / wd_n
        avg_lng_vkt = la["wd_lng_vkt"] / wd_n
        lkm = link_len_km[key]
        art = is_arterial_road(key[2])

        # Record corridor stats for top corridor GeoJSON
        corridor_records.append({
            "key": key,
            "name": key[0],
            "direction": key[1],
            "road_class": key[2],
            "is_arterial": art,
            "length_km": round(lkm, 3),
            "daily_veh": round(la["wd_veh"] / wd_n, 1),
            "daily_vkt": round(avg_vkt, 1),
            "daily_co2_ttw_t": round(avg_ttw / 1000.0, 3),
            "daily_co2_wtw_t": round(avg_wtw / 1000.0, 3),
            "daily_trk_co2_t": round(avg_trk_co2 / 1000.0, 3),
            "truck_vkt_share": round(avg_trk_vkt / max(avg_vkt, 1e-6), 4),
            "truck_co2_share": round(avg_trk_co2 / max(avg_ttw, 1e-6), 4),
            "ev_vkt_share": round(avg_ev_vkt / max(avg_vkt, 1e-6), 4),
            "diesel_vkt_share": round(avg_dsl_vkt / max(avg_vkt, 1e-6), 4),
            "holiday_co2_ratio": round(avg_hol_ttw / max(avg_ttw, 1e-6), 3),
            "top_brands": [b for b, _ in la["brands"].most_common(5)],
            "top_truck_brands": [b for b, _ in la["brands"].most_common(20) if b in HEAVY_TRUCK_BRANDS][:4],
        })

        geom = link_geom_m[key]
        buf = geom.buffer(35.0, cap_style=2)
        cands = block_tree.query(buf, predicate="intersects")
        if len(cands) == 0:
            continue
        overlaps = []
        tot_ov = 0.0
        for bi in cands:
            try:
                oa = buf.intersection(geoms_m[bi]).area
            except Exception:
                continue
            if oa > 1.0:
                overlaps.append((int(bi), oa))
                tot_ov += oa
        if tot_ov <= 0:
            continue
        for bi, oa in overlaps:
            w = oa / tot_ov
            blk_vkt_wd[bi] += w * avg_vkt
            if art:
                blk_art_vkt_wd[bi] += w * avg_vkt
                blk_art_len_km[bi] += w * lkm
            else:
                blk_loc_vkt_wd[bi] += w * avg_vkt
            blk_road_len_km[bi] += w * lkm
            blk_co2_ttw_day[bi] += w * avg_ttw
            blk_co2_wtw_day[bi] += w * avg_wtw
            blk_hol_co2_day[bi] += w * avg_hol_ttw
            blk_trk_co2_day[bi] += w * avg_trk_co2
            blk_pc_co2_day[bi] += w * avg_pc_co2
            blk_ev_saved_day[bi] += w * avg_ev_saved
            blk_tox_day[bi] += w * avg_tox
            blk_trk_vkt[bi] += w * avg_trk_vkt
            blk_ev_vkt[bi] += w * avg_ev_vkt
            blk_bev_vkt[bi] += w * avg_bev_vkt
            blk_dsl_vkt[bi] += w * avg_dsl_vkt
            blk_lng_vkt[bi] += w * avg_lng_vkt

    # Step C: Join human-flow grids onto blocks (bbox-prefiltered for speed on 4.14M-row Yulin grids.csv!)
    blk_total_pop = np.zeros(n_blocks)
    blk_home_pop = np.zeros(n_blocks)
    blk_work_pop = np.zeros(n_blocks)
    blk_wd_visits = np.zeros(n_blocks)
    blk_hol_visits = np.zeros(n_blocks)
    city_h24 = np.zeros(24)
    city_hh24 = np.zeros(24)
    blk_night_visits = np.zeros(n_blocks)
    blk_peak_visits = np.zeros(n_blocks)
    n_grids_matched = 0

    if has_grids:
        print(f"  [3/4] Spatial-joining human-flow grids from {paths['grid_csv'].name}...")
        # Compute city bbox in lng/lat from blocks
        bxs = [g.bounds for g in geoms_ll if not g.is_empty]
        min_lng = min(b[0] for b in bxs) - 0.01
        min_lat = min(b[1] for b in bxs) - 0.01
        max_lng = max(b[2] for b in bxs) + 0.01
        max_lat = max(b[3] for b in bxs) + 0.01

        with open(paths["grid_csv"], encoding="utf-8-sig") as f:
            r = csv.reader(f)
            hdr = next(r)
            idx = {name: i for i, name in enumerate(hdr)}
            i_lng, i_lat = idx["centerLng"], idx["centerLat"]
            i_tot, i_home, i_comp = idx["totalCount"], idx["homeCount"], idx["companyCount"]
            i_wd, i_hol = idx["workdayDailyCount"], idx["holidayDailyCount"]
            hi = [idx[f"h{t}"] for t in range(24)]
            hhi = [idx[f"hh{t}"] for t in range(24)]

            for row in r:
                lng = float(row[i_lng])
                lat = float(row[i_lat])
                if not (min_lng <= lng <= max_lng and min_lat <= lat <= max_lat):
                    continue
                wd_v = float(row[i_wd])
                tot_v = float(row[i_tot])
                if wd_v <= 0 and tot_v <= 0:
                    continue
                pt = Point((lng - center_lng) * kx, (lat - center_lat) * ky)
                hits = block_tree.query(pt, predicate="intersects")
                if len(hits) == 0:
                    continue
                bi = int(hits[0])
                n_grids_matched += 1
                blk_total_pop[bi] += tot_v
                blk_home_pop[bi] += float(row[i_home])
                blk_work_pop[bi] += float(row[i_comp])
                blk_wd_visits[bi] += wd_v
                blk_hol_visits[bi] += float(row[i_hol])

                h_vals = [float(row[j]) for j in hi]
                hh_vals = [float(row[j]) for j in hhi]
                city_h24 += h_vals
                city_hh24 += hh_vals
                blk_night_visits[bi] += sum(h_vals[19:24])
                blk_peak_visits[bi] += sum(h_vals[7:10]) + sum(h_vals[17:20])

        print(f"  Matched {n_grids_matched:,} non-zero human-flow grids into {int((blk_wd_visits > 0).sum()):,} blocks.")

    # Step D: Compute block-level Carbon & Human Exposure Indicators
    print(f"  [4/4] Computing carbon intensity, EWHEI exposure, inequality & GeoJSON...")
    co2_ttw_yr_t = blk_co2_ttw_day * 365.0 / 1000.0
    co2_wtw_yr_t = blk_co2_wtw_day * 365.0 / 1000.0
    trk_co2_yr_t = blk_trk_co2_day * 365.0 / 1000.0
    pc_co2_yr_t = blk_pc_co2_day * 365.0 / 1000.0
    ev_saved_yr_t = blk_ev_saved_day * 365.0 / 1000.0

    co2_intensity_t_ha_yr = co2_ttw_yr_t / areas_ha
    tox_intensity = blk_tox_day / areas_ha
    human_dens = blk_wd_visits / areas_ha
    pop_dens = blk_total_pop / areas_ha

    # Active blocks mask (blocks with either traffic or human activity)
    active = (blk_vkt_wd > 0) | (blk_wd_visits > 0)
    if active.sum() == 0:
        active = np.ones(n_blocks, dtype=bool)

    log_tox = np.log1p(tox_intensity)
    log_hum = np.log1p(human_dens)
    log_co2 = np.log1p(co2_intensity_t_ha_yr)

    # Standardize on active blocks
    def zscore(arr):
        a = arr[active]
        mu = float(np.mean(a))
        sd = float(np.std(a)) or 1.0
        return (arr - mu) / sd

    z_tox = zscore(log_tox)
    z_hum = zscore(log_hum)
    # Emission-Weighted Human Exposure Index (EWHEI): geometric-like log product normalized 0..100
    raw_ewhei = log_tox * log_hum
    ewhei_p99 = float(np.percentile(raw_ewhei[active], 99)) or 1.0
    ewhei_score = np.clip(100.0 * raw_ewhei / ewhei_p99, 0.0, 100.0)

    # Quadrant classification on active blocks using median of active positive values
    med_co2 = float(np.median(log_co2[blk_vkt_wd > 0])) if (blk_vkt_wd > 0).any() else 1.0
    med_hum = float(np.median(log_hum[blk_wd_visits > 0])) if (blk_wd_visits > 0).any() else 1.0

    quadrants = []
    for i in range(n_blocks):
        hi_c = log_co2[i] >= med_co2 and blk_vkt_wd[i] > 0
        hi_h = log_hum[i] >= med_hum and blk_wd_visits[i] > 0
        if hi_c and hi_h:
            quadrants.append("Q1_HighRisk_Hotspot")
        elif hi_c and not hi_h:
            quadrants.append("Q2_Freight_Corridor")
        elif not hi_c and hi_h:
            quadrants.append("Q3_Green_Vitality")
        else:
            quadrants.append("Q4_Low_Background")

    # Exposure inequality Gini (weighted by resident+workday human activity)
    exp_gini = gini_coefficient(tox_intensity[blk_wd_visits > 0], blk_wd_visits[blk_wd_visits > 0])
    co2_gini = gini_coefficient(co2_intensity_t_ha_yr[blk_vkt_wd > 0], areas_ha[blk_vkt_wd > 0])

    # Build full block DataFrame (kept lean & fast for simulator)
    blk_rows = []
    for i in range(n_blocks):
        a = attrs[i]
        vkt_i = float(blk_vkt_wd[i])
        co2_i = float(co2_ttw_yr_t[i])
        blk_rows.append({
            "block_id": str(a.get("block_id", f"B{i+1}")),
            "district": str(a.get("district", "")),
            "aoi_cat": str(a.get("aoi_cat", "")),
            "aoi_name": str(a.get("aoi_name", "")),
            "lng": round(float(cx_ll[i]), 5),
            "lat": round(float(cy_ll[i]), 5),
            "area_ha": round(float(areas_ha[i]), 3),
            "dist_km": round(float(dist_center_km[i]), 2),
            "vkt_wd": round(vkt_i, 1),
            "art_vkt_share": round(float(blk_art_vkt_wd[i] / max(vkt_i, 1e-6)), 4),
            "co2_ttw_t_yr": round(co2_i, 2),
            "co2_wtw_t_yr": round(float(co2_wtw_yr_t[i]), 2),
            "co2_int_t_ha_yr": round(float(co2_intensity_t_ha_yr[i]), 2),
            "trk_co2_t_yr": round(float(trk_co2_yr_t[i]), 2),
            "pc_co2_t_yr": round(float(pc_co2_yr_t[i]), 2),
            "trk_co2_share": round(float(trk_co2_yr_t[i] / max(co2_i, 1e-6)), 4),
            "ev_vkt_share": round(float(blk_ev_vkt[i] / max(vkt_i, 1e-6)), 4),
            "bev_vkt_share": round(float(blk_bev_vkt[i] / max(vkt_i, 1e-6)), 4),
            "dsl_vkt_share": round(float(blk_dsl_vkt[i] / max(vkt_i, 1e-6)), 4),
            "ev_saved_t_yr": round(float(ev_saved_yr_t[i]), 2),
            "tox_int": round(float(tox_intensity[i]), 1),
            "wd_visits": round(float(blk_wd_visits[i]), 1),
            "hol_visits": round(float(blk_hol_visits[i]), 1),
            "total_pop": round(float(blk_total_pop[i]), 1),
            "human_dens": round(float(human_dens[i]), 1),
            "ewhei": round(float(ewhei_score[i]), 2),
            "quadrant": quadrants[i],
        })

    bdf = pd.DataFrame(blk_rows)
    bdf.to_csv(out_dir / "blocks_table.csv", index=False)

    # Export lightweight GeoJSON for fast browser map rendering
    # For very large counties (e.g., Yulin 9,870 blocks, many uninhabited desert blocks),
    # keep all blocks with activity (vkt>0 or visits>0) up to 4,200 most relevant polygons!
    render_indices = np.where((blk_vkt_wd > 0) | (blk_wd_visits > 0))[0]
    if len(render_indices) > 4200:
        priority = ewhei_score[render_indices] * 2.0 + np.log1p(co2_ttw_yr_t[render_indices]) * 10.0 + np.log1p(blk_wd_visits[render_indices]) * 5.0
        top_pos = np.argsort(priority)[-4200:]
        render_indices = render_indices[top_pos]

    tol = 0.00018 if cid == "yulin" else 0.00011
    geo_features = []
    for i in render_indices:
        g_s = geoms_ll[i].simplify(tol, preserve_topology=True)
        gj = geom_to_geojson_coords(g_s, precision=5)
        if not gj:
            continue
        r = blk_rows[i]
        geo_features.append({
            "type": "Feature",
            "geometry": gj,
            "properties": {
                "id": r["block_id"],
                "dist": r["district"],
                "aoi": r["aoi_name"] or r["aoi_cat"],
                "area": r["area_ha"],
                "dkm": r["dist_km"],
                "co2": r["co2_ttw_t_yr"],
                "co2_int": r["co2_int_t_ha_yr"],
                "trk_s": r["trk_co2_share"],
                "ev_s": r["ev_vkt_share"],
                "dsl_s": r["dsl_vkt_share"],
                "hum": r["human_dens"],
                "ewhei": r["ewhei"],
                "q": r["quadrant"],
                "vkt": r["vkt_wd"],
                "art_s": r["art_vkt_share"],
            },
        })
    (out_dir / "blocks_lite.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": geo_features}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    # Export Top 350 highest-CO2 / heavy-truck corridors GeoJSON
    corridor_records.sort(key=lambda x: x["daily_co2_ttw_t"], reverse=True)
    corridor_features = []
    for cr in corridor_records[:350]:
        gl = link_geom_ll[cr["key"]].simplify(0.0002, preserve_topology=True)
        gj = geom_to_geojson_coords(gl, precision=5)
        if not gj:
            continue
        props = {k: v for k, v in cr.items() if k != "key"}
        corridor_features.append({"type": "Feature", "geometry": gj, "properties": props})
    (out_dir / "corridors.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": corridor_features}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    # Daily time series list
    ts_list = []
    for ds in sorted(daily_ts.keys()):
        d = daily_ts[ds]
        ts_list.append({
            "ds": ds,
            "date": f"{ds[:4]}-{ds[4:6]}-{ds[6:]}",
            "regime": d["regime"],
            "n_links": d["n_links"],
            "vkt_m": round(d["vkt"] / 1e6, 3),
            "co2_ttw_t": round(d["co2_ttw_t"], 1),
            "co2_wtw_t": round(d["co2_wtw_t"], 1),
            "trk_co2_t": round(d["trk_co2_t"], 1),
            "ev_saved_t": round(d["ev_saved_t"], 1),
            "trk_vkt_share": round(d["trk_vkt"] / max(d["vkt"], 1e-6), 4),
            "ev_vkt_share": round(d["ev_vkt"] / max(d["vkt"], 1e-6), 4),
            "dsl_vkt_share": round(d["dsl_vkt"] / max(d["vkt"], 1e-6), 4),
        })

    # Concentric ring gradient (bins)
    max_ring = 35.0 if cid == "yulin" else 15.0
    ring_edges = np.linspace(0, max_ring, 8)
    ring_profile = []
    for b0, b1 in zip(ring_edges[:-1], ring_edges[1:]):
        m = (dist_center_km >= b0) & (dist_center_km < b1) & active
        if m.sum() == 0:
            continue
        ring_profile.append({
            "ring": f"{b0:.0f}-{b1:.0f}km",
            "n_blocks": int(m.sum()),
            "mean_co2_int": round(float(np.mean(co2_intensity_t_ha_yr[m])), 2),
            "mean_ewhei": round(float(np.mean(ewhei_score[m])), 2),
            "trk_co2_share": round(float(trk_co2_yr_t[m].sum() / max(co2_ttw_yr_t[m].sum(), 1e-6)), 4),
            "ev_vkt_share": round(float(blk_ev_vkt[m].sum() / max(blk_vkt_wd[m].sum(), 1e-6)), 4),
        })

    # Citywide totals (workday annualized)
    tot_vkt_wd = float(blk_vkt_wd.sum())
    tot_co2_ttw_yr = float(co2_ttw_yr_t.sum())
    tot_co2_wtw_yr = float(co2_wtw_yr_t.sum())
    tot_trk_co2_yr = float(trk_co2_yr_t.sum())
    tot_ev_saved_yr = float(ev_saved_yr_t.sum())

    wd_days_ts = [x for x in ts_list if x["regime"] == "workday"]
    hol_days_ts = [x for x in ts_list if x["regime"] == "holiday"]
    wd_co2_mean = float(np.mean([x["co2_ttw_t"] for x in wd_days_ts])) if wd_days_ts else 0.0
    hol_co2_mean = float(np.mean([x["co2_ttw_t"] for x in hol_days_ts])) if hol_days_ts else wd_co2_mean

    # Brand spectrums
    top_all_brands = [{"brand": b, "count": int(c)} for b, c in city_brands.most_common(15)]
    top_truck_brands = [{"brand": b, "count": int(c)} for b, c in city_brands.most_common(80) if b in HEAVY_TRUCK_BRANDS][:10]
    top_ev_brands = [{"brand": b, "count": int(c)} for b, c in city_brands.most_common(80) if b in EV_FLAGSHIP_BRANDS][:10]

    # Powertrain breakdown
    tot_cp = sum(city_power.values()) or 1
    power_dist = [
        {"code": k, "label": ef["power_code_map"].get(k, k), "share": round(city_power.get(k, 0) / tot_cp, 4)}
        for k in ("0", "3", "1", "2", "4", "5")
    ]
    tot_ct = sum(city_cartype.values()) or 1
    cartype_dist = [
        {"code": k, "label": ef["vehicle_type_map"].get(k, k), "share": round(city_cartype.get(k, 0) / tot_ct, 4)}
        for k in ("0", "2", "1")
    ]

    # Top hotspots (highest EWHEI) & Top freight corridors (highest truck CO2)
    top_hotspots = bdf.sort_values("ewhei", ascending=False).head(25).to_dict(orient="records")
    top_corridors = [{k: v for k, v in c.items() if k != "key"} for c in corridor_records[:25]]

    # Quadrant summary
    q_counts = Counter(quadrants[i] for i in range(n_blocks) if active[i])
    q_co2 = defaultdict(float)
    q_pop = defaultdict(float)
    for i in range(n_blocks):
        if active[i]:
            q_co2[quadrants[i]] += float(co2_ttw_yr_t[i])
            q_pop[quadrants[i]] += float(blk_wd_visits[i])

    # 48h normalized city profile
    h24_norm = (city_h24 / max(city_h24.sum(), 1.0)).round(5).tolist()
    hh24_norm = (city_hh24 / max(city_hh24.sum(), 1.0)).round(5).tolist()

    summary = {
        "city_id": cid,
        "name": cname,
        "en_name": city_cfg["en_name"],
        "tier": city_cfg["tier"],
        "archetype": city_cfg["archetype"],
        "center": city_cfg["center"],
        "center_name": city_cfg["center_name"],
        "zoom": city_cfg["zoom"],
        "adcodes": city_cfg["adcodes"],
        "status": "live_real_data",
        "status_label": "高德千舆真实全量实证",
        "default_policy": city_cfg["default_policy"],
        "kpis": {
            "n_blocks": n_blocks,
            "n_active_blocks": int(active.sum()),
            "n_rendered_blocks": len(geo_features),
            "n_links": len(link_acc),
            "n_days": len(daily_ts),
            "n_grids_matched": n_grids_matched,
            "total_area_km2": round(float(areas_ha.sum() / 100.0), 2),
            "daily_vkt_million": round(tot_vkt_wd / 1e6, 2),
            "annual_co2_ttw_kt": round(tot_co2_ttw_yr / 1000.0, 1),
            "annual_co2_wtw_kt": round(tot_co2_wtw_yr / 1000.0, 1),
            "annual_truck_co2_kt": round(tot_trk_co2_yr / 1000.0, 1),
            "truck_co2_share": round(tot_trk_co2_yr / max(tot_co2_ttw_yr, 1e-6), 4),
            "truck_vkt_share": round(float(blk_trk_vkt.sum() / max(tot_vkt_wd, 1e-6)), 4),
            "ev_vkt_share": round(float(blk_ev_vkt.sum() / max(tot_vkt_wd, 1e-6)), 4),
            "bev_vkt_share": round(float(blk_bev_vkt.sum() / max(tot_vkt_wd, 1e-6)), 4),
            "diesel_vkt_share": round(float(blk_dsl_vkt.sum() / max(tot_vkt_wd, 1e-6)), 4),
            "lng_vkt_share": round(float(blk_lng_vkt.sum() / max(tot_vkt_wd, 1e-6)), 4),
            "annual_ev_saved_kt": round(tot_ev_saved_yr / 1000.0, 1),
            "arterial_vkt_share": round(float(blk_art_vkt_wd.sum() / max(tot_vkt_wd, 1e-6)), 4),
            "exposure_gini": round(exp_gini, 4),
            "co2_gini": round(co2_gini, 4),
            "mean_ewhei_active": round(float(np.mean(ewhei_score[active])), 2),
            "high_risk_blocks": int(q_counts.get("Q1_HighRisk_Hotspot", 0)),
            "workday_daily_co2_t": round(wd_co2_mean, 1),
            "holiday_daily_co2_t": round(hol_co2_mean, 1),
            "holiday_co2_surge_pct": round(100.0 * (hol_co2_mean - wd_co2_mean) / max(wd_co2_mean, 1e-6), 2),
        },
        "quadrants": {
            q: {
                "blocks": int(q_counts.get(q, 0)),
                "co2_kt_yr": round(q_co2.get(q, 0.0) / 1000.0, 1),
                "co2_share": round(q_co2.get(q, 0.0) / max(tot_co2_ttw_yr, 1e-6), 4),
                "visits_share": round(q_pop.get(q, 0.0) / max(float(blk_wd_visits.sum()), 1e-6), 4),
            }
            for q in ("Q1_HighRisk_Hotspot", "Q2_Freight_Corridor", "Q3_Green_Vitality", "Q4_Low_Background")
        },
        "power_dist": power_dist,
        "cartype_dist": cartype_dist,
        "top_all_brands": top_all_brands,
        "top_truck_brands": top_truck_brands,
        "top_ev_brands": top_ev_brands,
        "ring_profile": ring_profile,
        "daily_ts": ts_list,
        "temporal_48h": {"workday": h24_norm, "holiday": hh24_norm},
        "top_hotspots": top_hotspots,
        "top_corridors": top_corridors,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }

    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    elapsed = time.time() - t0
    print(
        f"  -> DONE {cname} in {elapsed:.1f}s | CO2(TTW)={summary['kpis']['annual_co2_ttw_kt']} kt/yr | "
        f"Truck CO2={summary['kpis']['truck_co2_share']*100:.1f}% | EV={summary['kpis']['ev_vkt_share']*100:.1f}% | "
        f"Exposure Gini={exp_gini:.3f}"
    )
    return summary


def main():
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    ef = cfg["emission_factors"]
    target_ids = set(sys.argv[1:]) if len(sys.argv) > 1 else None

    overview = []
    for city_cfg in cfg["cities"]:
        if target_ids and city_cfg["id"] not in target_ids:
            # Preserve existing summary if already built
            existing = OUT_ROOT / city_cfg["id"] / "summary.json"
            if existing.exists():
                overview.append(json.loads(existing.read_text(encoding="utf-8")))
            continue
        s = process_city(city_cfg, ef)
        overview.append(s)

    # Save compact 5-city comparison manifest
    manifest = {
        "project": cfg["project"],
        "emission_factors": ef,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "cities": [
            {
                "city_id": s["city_id"],
                "name": s["name"],
                "en_name": s["en_name"],
                "tier": s["tier"],
                "archetype": s["archetype"],
                "center": s["center"],
                "center_name": s["center_name"],
                "zoom": s["zoom"],
                "status": s["status"],
                "status_label": s["status_label"],
                "kpis": s.get("kpis"),
                "default_policy": s.get("default_policy"),
                "collect_command": s.get("collect_command"),
            }
            for s in overview
        ],
    }
    (OUT_ROOT / "five_cities_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nSaved five_cities_manifest.json to {OUT_ROOT / 'five_cities_manifest.json'}")


if __name__ == "__main__":
    main()
