#!/usr/bin/env python3
"""
Five-City Amap Qianyu Official MCP Server Collector & Auto-Ingestor (collect_5cities_qianyu.py)

Collects real Amap Qianyu datasets via Official MCP JSON-RPC 2.0 Streamable HTTP
(`https://aicloud.amap.com/rest/api/qianyu/mcp`):
  - `road_traffic_count` (up to 61 days across two windows, incl. National Day Golden Week)
  - `grid_traffic_stats` (1-year fine-grained 48h workday/holiday human-flow grids)
  - `get_task_status` & `get_task_result` (0 credits)

Automatically downloads CSV files and invokes `build_carbon_engine.py` to update
the Five-City CarbonPulse-Qianyu analytical engine!
"""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = APP_ROOT / "config" / "cities.json"
RAW_ROOT = APP_ROOT / "data" / "raw"

sys.path.insert(0, str(APP_ROOT / "backend"))
from qianyu_mcp import QianyuMCPClient  # noqa: E402


def parse_mcp_tool_payload(res: dict) -> tuple[dict, bool]:
    """Extract structured dict and isError flag from QianyuMCPClient response."""
    if res.get("mode") != "live_mcp":
        raise RuntimeError(f"MCP call failed: {json.dumps(res, ensure_ascii=False)}")
    rpc_res = (res.get("response") or {}).get("result") or {}
    is_err = bool(rpc_res.get("isError", False))
    sc = rpc_res.get("structuredContent")
    if isinstance(sc, dict) and sc:
        return sc, is_err
    content = rpc_res.get("content") or []
    for item in content:
        txt = item.get("text", "")
        if txt:
            try:
                return json.loads(txt), is_err
            except json.JSONDecodeError:
                return {"text": txt}, is_err
    return rpc_res, is_err


def dp_simplify(pts: list[list[float]], eps: float) -> list[list[float]]:
    if len(pts) <= 2:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]
        bx, by = pts[b]
        dx, dy = bx - ax, by - ay
        d2 = dx * dx + dy * dy
        max_d, idx = -1.0, -1
        for i in range(a + 1, b):
            px, py = pts[i]
            if d2 == 0:
                dist = math.hypot(px - ax, py - ay)
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / d2))
                dist = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if dist > max_d:
                max_d, idx = dist, i
        if max_d > eps and idx != -1:
            keep[idx] = True
            stack.append((a, idx))
            stack.append((idx, b))
    return [pts[i] for i in range(len(pts)) if keep[i]]


def make_compact_geojson_from_shp(shp_path: Path, max_bytes: int = 50000) -> dict:
    b = shp_path.read_bytes()
    off = 100
    polys = []
    while off < len(b):
        _, clen = struct.unpack(">ii", b[off : off + 8])
        off += 8
        rec = b[off : off + clen * 2]
        off += clen * 2
        st = struct.unpack("<i", rec[:4])[0]
        if st != 5:
            continue
        nparts, npts = struct.unpack("<ii", rec[36:44])
        parts = struct.unpack(f"<{nparts}i", rec[44 : 44 + 4 * nparts])
        pts_raw = struct.unpack(f"<{npts*2}d", rec[44 + 4 * nparts : 44 + 4 * nparts + 16 * npts])
        pts = [[pts_raw[i], pts_raw[i + 1]] for i in range(0, len(pts_raw), 2)]
        rings = []
        for k, s in enumerate(parts):
            e = parts[k + 1] if k + 1 < nparts else npts
            rings.append(pts[s:e])
        polys.append(rings)

    gj = {"type": "MultiPolygon", "coordinates": []}
    for eps in (0.0003, 0.0006, 0.001, 0.002, 0.004):
        spolys = []
        for poly in polys:
            srings = []
            for r in poly:
                sr = dp_simplify(r[:-1], eps)
                if len(sr) < 3:
                    continue
                sr = [[round(x, 5), round(y, 5)] for x, y in sr]
                sr.append(sr[0])
                srings.append(sr)
            if srings:
                spolys.append(srings)
        gj = {"type": "MultiPolygon", "coordinates": spolys}
        if len(json.dumps(gj, separators=(",", ":"))) <= max_bytes:
            return gj
    return gj


def build_city_area_targets(city_cfg: dict) -> list[dict]:
    cid = city_cfg["id"]
    if city_cfg.get("boundary_file"):
        bf = (APP_ROOT / city_cfg["boundary_file"]).resolve()
        if bf.exists():
            return [{"tag": f"{cid}_ring", "area": {"geojson": json.loads(bf.read_text(encoding="utf-8"))}}]
    if city_cfg.get("districts_shp"):
        dshp = (APP_ROOT / city_cfg["districts_shp"]).resolve()
        if dshp.exists():
            gj = make_compact_geojson_from_shp(dshp)
            return [{"tag": f"{cid}_core4", "area": {"geojson": gj}}]
    return [{"tag": f"{cid}_{ac}", "area": {"adcode": ac}} for ac in city_cfg["adcodes"]]


def build_task_plan(city_cfg: dict, road_days: int, skip_road: bool, skip_grid: bool) -> list[dict]:
    targets = build_city_area_targets(city_cfg)
    road_windows = [("20261029", "20261128")]
    if road_days >= 62:
        road_windows = [("20260929", "20261028"), ("20261029", "20261128")]

    plan = []
    for t in targets:
        if not skip_road:
            for w_idx, (st, et) in enumerate(road_windows, 1):
                plan.append({
                    "kind": "road",
                    "mcp_tool": "road_traffic_count",
                    "task_key": f"road_{t['tag']}_p{w_idx}",
                    "area": t["area"],
                    "startTime": st,
                    "endTime": et,
                    "out_file": f"road_traffic_{t['tag']}_{st}_{et}.csv",
                })
        if not skip_grid:
            plan.append({
                "kind": "grid",
                "mcp_tool": "grid_traffic_stats",
                "task_key": f"grid_{t['tag']}",
                "area": t["area"],
                "startTime": "20251201",
                "endTime": "20261126",
                "out_file": f"grid_traffic_{t['tag']}_20251201_20261126.csv",
            })
    return plan


def state_file(cid: str) -> Path:
    d = RAW_ROOT / cid
    d.mkdir(parents=True, exist_ok=True)
    return d / "qianyu_mcp_tasks.json"


def load_state(cid: str) -> dict:
    sf = state_file(cid)
    return json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}


def save_state(cid: str, st: dict):
    state_file(cid).write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_plan(cities: list[dict], args):
    for c in cities:
        plan = build_task_plan(c, args.road_days, args.skip_road, args.skip_grid)
        print(f"\n[{c['name']} ({c['id']})] 共 {len(plan)} 个高德千舆 MCP 异步任务:")
        for item in plan:
            area_desc = f"adcode={item['area']['adcode']}" if "adcode" in item["area"] else "Ring/Core GeoJSON"
            print(f"  - {item['task_key']:26s} | {item['mcp_tool']:18s} | {area_desc:18s} | {item['startTime']}~{item['endTime']}")


def cmd_submit(cities: list[dict], args, mcp: QianyuMCPClient):
    for c in cities:
        cid = c["id"]
        st = load_state(cid)
        plan = build_task_plan(c, args.road_days, args.skip_road, args.skip_grid)
        print(f"\n=== [MCP SUBMIT] {c['name']} ({len(plan)} 项) ===", flush=True)
        for item in plan:
            tk = item["task_key"]
            if tk in st and st[tk].get("taskId") and st[tk].get("status") != "failed":
                print(f"  [SKIP] {tk} 已提交 (taskId={st[tk]['taskId']}, status={st[tk].get('status')})", flush=True)
                continue
            req_id = f"cp5-{tk}-{uuid.uuid4().hex[:8]}"
            mcp_args = {
                "requestId": req_id,
                "request": {
                    "area": item["area"],
                    "startTime": item["startTime"],
                    "endTime": item["endTime"],
                },
            }
            print(f"  [SUBMIT] {tk} -> MCP:{item['mcp_tool']} ({item['startTime']}..{item['endTime']})", flush=True)
            raw_res = mcp.call_tool(item["mcp_tool"], mcp_args)
            payload, is_err = parse_mcp_tool_payload(raw_res)
            if is_err or not payload.get("taskId"):
                print(f"  [ERR] {tk}: {json.dumps(payload, ensure_ascii=False)}", flush=True)
                continue
            st[tk] = {
                "kind": item["kind"],
                "mcp_tool": item["mcp_tool"],
                "task_key": tk,
                "startTime": item["startTime"],
                "endTime": item["endTime"],
                "out_file": item["out_file"],
                "requestId": req_id,
                "taskId": payload["taskId"],
                "taskType": payload.get("taskType", ""),
                "status": "submitted",
            }
            save_state(cid, st)
            print(f"    -> taskId={payload['taskId']} ({payload.get('taskType')})", flush=True)
            time.sleep(0.5)


def cmd_wait(cities: list[dict], args, mcp: QianyuMCPClient):
    """Poll ALL cities' pending tasks in parallel until every task finishes."""
    pending = []
    states = {}
    for c in cities:
        cid = c["id"]
        st = load_state(cid)
        states[cid] = st
        for tk, v in st.items():
            if v.get("taskId") and v.get("status") not in ("done", "downloaded", "failed"):
                pending.append((cid, c["name"], tk))

    if not pending:
        print("所有任务均已完成或无待轮询任务。", flush=True)
        return

    print(f"\n=== [MCP WAIT] 并行轮询 {len(pending)} 个异步任务 ===", flush=True)
    while pending:
        for item in list(pending):
            cid, cname, tk = item
            v = states[cid][tk]
            try:
                raw_res = mcp.call_tool("get_task_status", {"taskId": v["taskId"], "taskType": v.get("taskType", "")})
                d, is_err = parse_mcp_tool_payload(raw_res)
            except Exception as e:
                print(f"  [{time.strftime('%H:%M:%S')}] {cname}/{tk} poll retry: {e}", flush=True)
                continue
            code = d.get("status")
            pct = d.get("percent", d.get("progress", ""))
            sname = d.get("statusName", d.get("phase", ""))
            print(f"  [{time.strftime('%H:%M:%S')}] {cname}/{tk}: status={code} ({sname}) {pct}", flush=True)
            if code == 2 or str(d.get("phase", "")).upper() == "COMPLETED":
                v["status"] = "done"
                save_state(cid, states[cid])
                pending.remove(item)
            elif code == 3 or is_err:
                v["status"] = "failed"
                v["error"] = d
                save_state(cid, states[cid])
                pending.remove(item)
        if pending:
            time.sleep(10)


def extract_download_url(d: dict) -> str | None:
    if not isinstance(d, dict):
        return None
    for k in ("downloadUrl", "url", "fileUrl", "ossUrl"):
        if isinstance(d.get(k), str) and d[k].startswith("http"):
            return d[k]
    for v in d.values():
        if isinstance(v, dict):
            u = extract_download_url(v)
            if u:
                return u
    return None


def cmd_result(cities: list[dict], args, mcp: QianyuMCPClient):
    for c in cities:
        cid = c["id"]
        st = load_state(cid)
        raw_dir = RAW_ROOT / cid
        raw_dir.mkdir(parents=True, exist_ok=True)
        print(f"\n=== [MCP RESULT] 下载 {c['name']} 数据文件 ===", flush=True)
        for tk, v in st.items():
            if not v.get("taskId") or v.get("status") in ("downloaded", "failed"):
                continue
            raw_res = mcp.call_tool("get_task_result", {"taskId": v["taskId"], "taskType": v.get("taskType", "")})
            d, is_err = parse_mcp_tool_payload(raw_res)
            (raw_dir / f"result_{tk}.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            dl = extract_download_url(d)
            if dl:
                out_p = raw_dir / v["out_file"]
                print(f"  [DOWNLOAD] {tk} -> {out_p.name} ...", flush=True)
                urllib.request.urlretrieve(dl, out_p)
                v["status"] = "downloaded"
                v["bytes"] = out_p.stat().st_size
                save_state(cid, st)
                print(f"    OK ({v['bytes']/1e6:.2f} MB)", flush=True)
            else:
                print(f"  [WARN] {tk} 未解析到 downloadUrl: {json.dumps(d, ensure_ascii=False)[:400]}", flush=True)


def cmd_ingest(cities: list[dict], args):
    cids = [c["id"] for c in cities]
    cmd = [sys.executable, str(APP_ROOT / "data_pipeline" / "build_carbon_engine.py")] + cids
    print(f"\n=== [INGEST] 调用碳排精算引擎重算: {', '.join(cids)} ===", flush=True)
    subprocess.run(cmd, check=True)


def main():
    parser = argparse.ArgumentParser(description="五城碳脉·千舆官方 MCP Server 统一采集与入库工具")
    parser.add_argument("action", choices=["plan", "submit", "wait", "result", "ingest", "run"])
    parser.add_argument("cities", nargs="+", help="城市ID: nanchang shanghai beijing xian yulin 或 all")
    parser.add_argument("--road-days", type=int, default=62, choices=[31, 62])
    parser.add_argument("--api-key", type=str, default="")
    parser.add_argument("--skip-road", action="store_true")
    parser.add_argument("--skip-grid", action="store_true")
    args = parser.parse_args()
    if args.api_key:
        os.environ["QIANYU_API_KEY"] = args.api_key.strip()

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    all_cities = {c["id"]: c for c in cfg["cities"]}
    selected = [all_cities[k] for k in ("nanchang", "shanghai", "beijing")] if "all" in args.cities else [all_cities[k] for k in args.cities]

    if args.action == "plan":
        cmd_plan(selected, args)
        return
    if args.action == "ingest":
        cmd_ingest(selected, args)
        return

    mcp = QianyuMCPClient(api_key=os.environ.get("QIANYU_API_KEY", ""))
    if not mcp.is_configured:
        sys.exit("请提供 QIANYU_API_KEY 或 --api-key")

    if args.action == "submit":
        cmd_submit(selected, args, mcp)
    elif args.action == "wait":
        cmd_wait(selected, args, mcp)
    elif args.action == "result":
        cmd_result(selected, args, mcp)
    elif args.action == "run":
        cmd_submit(selected, args, mcp)
        cmd_wait(selected, args, mcp)
        cmd_result(selected, args, mcp)
        cmd_ingest(selected, args)


if __name__ == "__main__":
    main()
