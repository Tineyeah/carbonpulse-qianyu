#!/usr/bin/env python3
"""
CarbonPulse-Qianyu What-If Counterfactual Policy Simulation Engine.

Evaluates coupled low-carbon transport & human-exposure mitigation interventions
at the natural urban block scale:
  1. Heavy-duty truck electrification / swap corridor replacement (truck_ev_replace_pct)
  2. Passenger vehicle ICE -> BEV replacement (pc_ev_replace_pct)
  3. Concentric Low Emission Zone (LEZ) cordon (lez_radius_km, lez_ice_reduction_pct)
  4. Arterial through-freight bypass / ring-road diversion (arterial_diversion_pct)
  5. TTW (tailpipe) vs. WTW (grid-lifecycle) emission accounting toggle

Computes exact block-level deltas, citywide annual CO2 savings (kt/yr),
carbon-market economic valuation (China ETS ~95 CNY/t CO2), population-weighted
exposure reduction (%), exposure inequality Gini improvement, and Q1 hotspot clearance.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

APP_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_ROOT = APP_ROOT / "data" / "processed"

# China national ETS reference price (CNY / metric ton CO2) & mature tree absorption (22 kg CO2/yr)
ETS_PRICE_CNY_PER_T = 95.0
TREE_KG_CO2_PER_YR = 22.0


def gini_weighted(values: np.ndarray, weights: np.ndarray) -> float:
    x = np.asarray(values, dtype=np.float64)
    w = np.asarray(weights, dtype=np.float64)
    mask = np.isfinite(x) & np.isfinite(w) & (w > 0) & (x >= 0)
    x, w = x[mask], w[mask]
    if len(x) < 2 or np.sum(x * w) <= 0:
        return 0.0
    order = np.argsort(x)
    x, w = x[order], w[order]
    cum_w = np.cumsum(w)
    cum_xw = np.cumsum(x * w)
    lx = np.concatenate(([0.0], cum_w / cum_w[-1]))
    ly = np.concatenate(([0.0], cum_xw / cum_xw[-1]))
    area = float(np.trapezoid(ly, lx)) if hasattr(np, "trapezoid") else float(np.trapz(ly, lx))
    return float(max(0.0, min(1.0, 1.0 - 2.0 * area)))


class CityDataStore:
    def __init__(self):
        self._summaries: dict[str, dict] = {}
        self._tables: dict[str, pd.DataFrame] = {}

    def reload(self):
        self._summaries.clear()
        self._tables.clear()

    def get_manifest(self) -> dict:
        p = PROCESSED_ROOT / "five_cities_manifest.json"
        if not p.exists():
            return {"cities": []}
        return json.loads(p.read_text(encoding="utf-8"))

    def get_summary(self, city_id: str) -> dict | None:
        if city_id not in self._summaries:
            p = PROCESSED_ROOT / city_id / "summary.json"
            if not p.exists():
                return None
            self._summaries[city_id] = json.loads(p.read_text(encoding="utf-8"))
        return self._summaries[city_id]

    def get_blocks_df(self, city_id: str) -> pd.DataFrame | None:
        if city_id not in self._tables:
            p = PROCESSED_ROOT / city_id / "blocks_table.csv"
            if not p.exists():
                return None
            self._tables[city_id] = pd.read_csv(p)
        return self._tables[city_id]

    def get_geojson_bytes(self, city_id: str, kind: str) -> bytes | None:
        fname = "blocks_lite.geojson" if kind == "blocks" else "corridors.geojson"
        p = PROCESSED_ROOT / city_id / fname
        if not p.exists():
            return None
        return p.read_bytes()


def simulate_policy(
    store: CityDataStore,
    city_id: str,
    truck_ev_replace_pct: float = 45.0,
    pc_ev_replace_pct: float = 25.0,
    lez_radius_km: float = 5.0,
    lez_ice_reduction_pct: float = 30.0,
    arterial_diversion_pct: float = 35.0,
    scope: str = "ttw",
    include_block_deltas: bool = True,
) -> dict[str, Any]:
    summary = store.get_summary(city_id)
    df = store.get_blocks_df(city_id)
    if summary is None or df is None or summary.get("status") != "live_real_data":
        return {
            "error": f"城市 {city_id} 尚未导入千舆车流与人流实证数据，请先运行一键采集脚本。",
            "city_id": city_id,
            "status": summary.get("status") if summary else "missing",
        }

    # Clamp inputs safely
    r_trk_ev = max(0.0, min(1.0, float(truck_ev_replace_pct) / 100.0))
    r_pc_ev = max(0.0, min(1.0, float(pc_ev_replace_pct) / 100.0))
    r_lez_rad = max(0.0, min(40.0, float(lez_radius_km)))
    r_lez_cut = max(0.0, min(0.85, float(lez_ice_reduction_pct) / 100.0))
    r_divert = max(0.0, min(0.85, float(arterial_diversion_pct) / 100.0))
    is_wtw = (scope or "ttw").lower() == "wtw"

    # WTW electric replacement efficiency: BEV saves 100% TTW CO2 vs ICE, ~68% WTW (grid mix)
    ev_co2_eff_pc = 0.678 if is_wtw else 1.0
    ev_co2_eff_trk = 0.720 if is_wtw else 1.0
    # Toxicity reduction (PM2.5/NOx): BEV eliminates tailpipe exhaust (~92% reduction vs diesel/gasoline)
    ev_tox_eff_trk = 0.955
    ev_tox_eff_pc = 0.880

    area_ha = np.maximum(df["area_ha"].values.astype(np.float64), 0.05)
    dist_km = df["dist_km"].values.astype(np.float64)
    art_share = df["art_vkt_share"].values.astype(np.float64)
    wd_visits = df["wd_visits"].values.astype(np.float64)
    human_dens = df["human_dens"].values.astype(np.float64)

    base_trk_co2 = df["trk_co2_t_yr"].values.astype(np.float64)
    base_pc_co2 = df["pc_co2_t_yr"].values.astype(np.float64)
    base_ttw = df["co2_ttw_t_yr"].values.astype(np.float64)
    base_wtw = df["co2_wtw_t_yr"].values.astype(np.float64)
    wtw_ratio = np.where(base_ttw > 1e-6, base_wtw / np.maximum(base_ttw, 1e-6), 1.2)

    base_co2 = base_wtw if is_wtw else base_ttw
    base_trk_s = base_trk_co2 * (wtw_ratio if is_wtw else 1.0)
    base_pc_s = np.maximum(base_co2 - base_trk_s, 0.0)

    # 1) Concentric Low Emission Zone (LEZ) mask
    in_lez = (dist_km <= r_lez_rad).astype(np.float64)
    # 2) Arterial through-freight diversion applies to dense blocks (human_dens > median) with arterial share
    pos_hum = human_dens[human_dens > 0]
    hum_med = float(np.median(pos_hum)) if len(pos_hum) > 0 else 100.0
    dense_mask = (human_dens >= hum_med * 0.75).astype(np.float64)
    divert_factor_blk = r_divert * art_share * dense_mask

    # Post-policy truck CO2 inside each block:
    # - EV replacement cuts remaining truck CO2 everywhere
    # - LEZ cuts ICE truck access inside cordon
    # - Arterial diversion shifts through-freight out of dense populated blocks (15% net distance penalty relocated outside core -> 85% local exposure drop, 15% citywide VKT efficiency gain from green routing)
    trk_local_mult = (1.0 - r_trk_ev * ev_co2_eff_trk) * (1.0 - in_lez * r_lez_cut * 0.85) * (1.0 - divert_factor_blk * 0.70)
    pc_local_mult = (1.0 - r_pc_ev * ev_co2_eff_pc) * (1.0 - in_lez * r_lez_cut * 0.55)

    new_trk_co2 = base_trk_s * np.clip(trk_local_mult, 0.0, 1.0)
    new_pc_co2 = base_pc_s * np.clip(pc_local_mult, 0.0, 1.0)
    new_co2 = new_trk_co2 + new_pc_co2

    # Note: Diverted through-freight doesn't vanish completely from city CO2; 75% relocates to outer ring
    # while saving 100% of urban-core human exposure! Account for relocated CO2 fairly in citywide net CO2:
    relocated_trk_co2_total = float(np.sum(base_trk_s * (1.0 - r_trk_ev * ev_co2_eff_trk) * divert_factor_blk * 0.70 * 0.75))

    # Toxicity & EWHEI recomputation
    base_tox_int = df["tox_int"].values.astype(np.float64)
    trk_co2_share = df["trk_co2_share"].values.astype(np.float64)
    # Diesel trucks dominate toxicity (~2.8x weight relative to CO2 share)
    trk_tox_share = np.clip((trk_co2_share * 2.8) / np.maximum(trk_co2_share * 2.8 + (1.0 - trk_co2_share), 1e-6), 0.0, 0.96)
    trk_tox_mult = (1.0 - r_trk_ev * ev_tox_eff_trk) * (1.0 - in_lez * r_lez_cut * 0.90) * (1.0 - divert_factor_blk * 0.82)
    pc_tox_mult = (1.0 - r_pc_ev * ev_tox_eff_pc) * (1.0 - in_lez * r_lez_cut * 0.60)
    new_tox_int = base_tox_int * (trk_tox_share * trk_tox_mult + (1.0 - trk_tox_share) * pc_tox_mult)

    # Re-evaluate EWHEI on the SAME baseline p99 scale so drops are directly comparable!
    active = (df["vkt_wd"].values > 0) | (wd_visits > 0)
    base_raw_ewhei = np.log1p(base_tox_int) * np.log1p(human_dens)
    p99_scale = float(np.percentile(base_raw_ewhei[active], 99)) if active.any() else 1.0
    p99_scale = p99_scale or 1.0

    base_ewhei = np.clip(100.0 * base_raw_ewhei / p99_scale, 0.0, 100.0)
    new_ewhei = np.clip(100.0 * (np.log1p(new_tox_int) * np.log1p(human_dens)) / p99_scale, 0.0, 100.0)

    # Citywide aggregates
    base_co2_kt = float(np.sum(base_co2)) / 1000.0
    new_co2_kt = (float(np.sum(new_co2)) + relocated_trk_co2_total) / 1000.0
    co2_saved_kt = max(0.0, base_co2_kt - new_co2_kt)
    co2_saved_pct = 100.0 * co2_saved_kt / max(base_co2_kt, 1e-6)

    # Population-weighted exposure mean & Gini
    pop_w = np.maximum(wd_visits, 0.0)
    pop_sum = float(np.sum(pop_w)) or 1.0
    base_pw_exp = float(np.sum(base_ewhei * pop_w) / pop_sum)
    new_pw_exp = float(np.sum(new_ewhei * pop_w) / pop_sum)
    exp_drop_pct = 100.0 * (base_pw_exp - new_pw_exp) / max(base_pw_exp, 1e-6)

    base_gini = gini_weighted(base_tox_int[wd_visits > 0], wd_visits[wd_visits > 0])
    new_gini = gini_weighted(new_tox_int[wd_visits > 0], wd_visits[wd_visits > 0])

    # High-risk Q1 hotspots cleared (EWHEI >= 60 threshold or baseline Q1 downgraded below threshold)
    base_high_risk = int(np.sum(base_ewhei >= 55.0))
    new_high_risk = int(np.sum(new_ewhei >= 55.0))
    cleared_hotspots = max(0, base_high_risk - new_high_risk)

    # Top 12 most-benefited blocks
    delta_ewhei = base_ewhei - new_ewhei
    delta_co2_t = base_co2 - new_co2
    top_idx = np.argsort(delta_ewhei * np.log1p(wd_visits))[-12:][::-1]
    top_beneficiaries = []
    for i in top_idx:
        row = df.iloc[int(i)]
        top_beneficiaries.append({
            "block_id": str(row["block_id"]),
            "district": str(row["district"]),
            "aoi": str(row["aoi_name"] if pd.notna(row["aoi_name"]) and row["aoi_name"] else (row["aoi_cat"] if pd.notna(row["aoi_cat"]) else "城市街区")),
            "lng": float(row["lng"]),
            "lat": float(row["lat"]),
            "dist_km": float(row["dist_km"]),
            "base_ewhei": round(float(base_ewhei[i]), 1),
            "new_ewhei": round(float(new_ewhei[i]), 1),
            "ewhei_drop": round(float(delta_ewhei[i]), 1),
            "co2_saved_t_yr": round(float(delta_co2_t[i]), 1),
            "wd_visits": int(row["wd_visits"]),
        })

    # Compact per-block map override payload (only active blocks to keep response snappy)
    block_updates = {}
    if include_block_deltas:
        new_co2_int = new_co2 / area_ha
        bids = df["block_id"].values
        for i in np.where(active)[0]:
            block_updates[str(bids[i])] = [
                round(float(new_co2_int[i]), 1),
                round(float(new_ewhei[i]), 1),
                round(float(delta_ewhei[i]), 1),
            ]

    return {
        "city_id": city_id,
        "city_name": summary["name"],
        "scope": "WTW (含电网全生命周期)" if is_wtw else "TTW (道路尾气直排)",
        "params": {
            "truck_ev_replace_pct": truck_ev_replace_pct,
            "pc_ev_replace_pct": pc_ev_replace_pct,
            "lez_radius_km": lez_radius_km,
            "lez_ice_reduction_pct": lez_ice_reduction_pct,
            "arterial_diversion_pct": arterial_diversion_pct,
            "scope": scope,
        },
        "metrics": {
            "base_co2_kt_yr": round(base_co2_kt, 1),
            "new_co2_kt_yr": round(new_co2_kt, 1),
            "co2_saved_kt_yr": round(co2_saved_kt, 1),
            "co2_saved_pct": round(co2_saved_pct, 2),
            "ets_value_wan_cny": round(co2_saved_kt * 1000.0 * ETS_PRICE_CNY_PER_T / 10000.0, 1),
            "equiv_trees_wan": round(co2_saved_kt * 1e6 / TREE_KG_CO2_PER_YR / 10000.0, 1),
            "base_pw_exposure": round(base_pw_exp, 2),
            "new_pw_exposure": round(new_pw_exp, 2),
            "exposure_drop_pct": round(exp_drop_pct, 2),
            "base_exposure_gini": round(base_gini, 4),
            "new_exposure_gini": round(new_gini, 4),
            "base_high_risk_blocks": base_high_risk,
            "new_high_risk_blocks": new_high_risk,
            "cleared_hotspots": cleared_hotspots,
            "lez_covered_blocks": int(np.sum((dist_km <= r_lez_rad) & active)),
        },
        "top_beneficiaries": top_beneficiaries,
        "block_updates": block_updates,
    }
