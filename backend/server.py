#!/usr/bin/env python3
"""
CarbonPulse-Qianyu Zero-Dependency Concurrent HTTP & SSE Server (server.py)

Runs on standard Python 3 (ThreadingHTTPServer) — zero pip installs required!
Endpoints:
  GET  /                          -> Frontend SPA (frontend/index.html)
  GET  /api/manifest              -> Five-city manifest & MCP connection status
  GET  /api/city/<id>/summary     -> Full city carbon & exposure KPIs, 62d TS, brands, hotspots
  GET  /api/city/<id>/blocks      -> Simplified GCJ-02 natural blocks GeoJSON
  GET  /api/city/<id>/corridors   -> Top 350 carbon/heavy-truck corridors GeoJSON
  POST /api/simulate              -> Real-time What-If counterfactual carbon & exposure simulation
  POST /api/agent/stream          -> SSE streaming CarbonPulse Spatial Agent (Thought + MCP Tool Trace + Answer)
  POST /api/mcp/test              -> Live Amap Qianyu MCP tools/list connection test
  POST /api/mcp/personal-map      -> Trigger Amap Qianyu MCP `personal_map` for current city's top hotspots
  POST /api/config/key            -> Set runtime QIANYU_API_KEY in memory (never written to disk)
  POST /api/report/export         -> Export downloadable Markdown executive decision report
"""

from __future__ import annotations

import datetime
import json
import mimetypes
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

BACKEND_DIR = Path(__file__).resolve().parent
APP_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = APP_ROOT / "frontend"

sys.path.insert(0, str(BACKEND_DIR))

from agent import run_agent_stream  # noqa: E402
from qianyu_mcp import QianyuMCPClient  # noqa: E402
from simulator import CityDataStore, simulate_policy  # noqa: E402

STORE = CityDataStore()
MCP_CLIENT = QianyuMCPClient()


class CarbonPulseHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {self.address_string()} - {fmt % args}\n")

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200, extra_headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, obj, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=status)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        # API routes
        if path == "/api/manifest":
            m = STORE.get_manifest()
            m["mcp_configured"] = MCP_CLIENT.is_configured
            m["mcp_endpoint"] = MCP_CLIENT.endpoint
            return self._send_json(m)

        if path == "/api/reload":
            STORE.reload()
            return self._send_json({"ok": True, "reloaded_at": datetime.datetime.now().isoformat()})

        if path.startswith("/api/city/"):
            parts = path.strip("/").split("/")
            if len(parts) == 4:
                _, _, city_id, resource = parts
                if resource == "summary":
                    s = STORE.get_summary(city_id)
                    if not s:
                        return self._send_json({"error": "city not found"}, 404)
                    return self._send_json(s)
                if resource in ("blocks", "corridors"):
                    data = STORE.get_geojson_bytes(city_id, resource)
                    if not data:
                        return self._send_json({"type": "FeatureCollection", "features": []})
                    return self._send_bytes(data, "application/geo+json; charset=utf-8")

        # Static frontend files
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        fpath = (FRONTEND_DIR / rel).resolve()
        if FRONTEND_DIR in fpath.parents and fpath.is_file():
            ctype, _ = mimetypes.guess_type(str(fpath))
            if not ctype:
                ctype = "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            return self._send_bytes(fpath.read_bytes(), ctype)

        return self._send_json({"error": f"Not found: {path}"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_json_body()

        if path == "/api/config/key":
            key = str(body.get("api_key", "")).strip()
            MCP_CLIENT._explicit_key = key
            MCP_CLIENT._session_id = None
            return self._send_json({"ok": True, "mcp_configured": MCP_CLIENT.is_configured})

        if path == "/api/mcp/test":
            res = MCP_CLIENT.list_tools()
            return self._send_json(res)

        if path == "/api/simulate":
            city_id = str(body.get("city_id", "xian"))
            res = simulate_policy(
                STORE,
                city_id=city_id,
                truck_ev_replace_pct=float(body.get("truck_ev_replace_pct", 45)),
                pc_ev_replace_pct=float(body.get("pc_ev_replace_pct", 25)),
                lez_radius_km=float(body.get("lez_radius_km", 5.0)),
                lez_ice_reduction_pct=float(body.get("lez_ice_reduction_pct", 30)),
                arterial_diversion_pct=float(body.get("arterial_diversion_pct", 35)),
                scope=str(body.get("scope", "ttw")),
                include_block_deltas=bool(body.get("include_block_deltas", True)),
            )
            return self._send_json(res)

        if path == "/api/mcp/personal-map":
            city_id = str(body.get("city_id", "xian"))
            s = STORE.get_summary(city_id)
            if not s or not s.get("top_hotspots"):
                return self._send_json({"error": "当前城市暂无热点数据"}, 400)
            pts = [
                {
                    "name": f"热点{i+1}:{h['district']}-{h['aoi_name'] or h['aoi_cat'] or h['block_id']}",
                    "lon": h["lng"],
                    "lat": h["lat"],
                }
                for i, h in enumerate(s["top_hotspots"][:8])
            ]
            res = MCP_CLIENT.build_personal_map_call(
                org_name=f"碳脉·千舆·{s['name']}零碳优先治理踏勘图",
                route_title=f"{s['name']}Top8高暴露街区踏勘路线",
                points=pts,
                city_hint=s["name"],
            )
            return self._send_json(res)

        if path == "/api/report/export":
            city_id = str(body.get("city_id", "xian"))
            sim_p = body.get("params") or {}
            s = STORE.get_summary(city_id)
            if not s or s.get("status") != "live_real_data":
                return self._send_json({"error": "该城市尚未完成数据入库"}, 400)
            sim = simulate_policy(
                STORE,
                city_id=city_id,
                truck_ev_replace_pct=float(sim_p.get("truck_ev_replace_pct", 45)),
                pc_ev_replace_pct=float(sim_p.get("pc_ev_replace_pct", 25)),
                lez_radius_km=float(sim_p.get("lez_radius_km", 5.0)),
                lez_ice_reduction_pct=float(sim_p.get("lez_ice_reduction_pct", 30)),
                arterial_diversion_pct=float(sim_p.get("arterial_diversion_pct", 35)),
                scope=str(sim_p.get("scope", "ttw")),
                include_block_deltas=False,
            )
            k = s["kpis"]
            m = sim["metrics"]
            md = f"""# 「碳脉·千舆」{s['name']}交通碳排诊断与零碳走廊规划决策报告

> 作者：高超（复旦大学 & 长安大学） | 生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  
> 数据底座：高德千舆 `road_traffic_count`（{k['n_days']}天 × {k['n_links']:,}条有向路段）+ `grid_traffic_stats`（{k['n_grids_matched']:,}个高精度人流网格）+ {k['n_blocks']:,}个路网自然街区  
> 核算口径：{sim['scope']}

## 一、城市交通碳排与人群暴露基准诊断

| 指标 | 实证数值 |
| :--- | ---: |
| 覆盖总面积 / 自然街区数 | {k['total_area_km2']} km² / {k['n_blocks']:,} 块 |
| 工作日道路总走行量 (VKT) | {k['daily_vkt_million']} 百万车公里/日 |
| 年道路尾气碳排 (TTW) / 全生命周期 (WTW) | {k['annual_co2_ttw_kt']} kt / {k['annual_co2_wtw_kt']} kt CO₂/年 |
| 货车/重卡 VKT 占比 / 碳排贡献占比 | {k['truck_vkt_share']*100:.1f}% / **{k['truck_co2_share']*100:.1f}%** |
| 新能源车 (NEV) 渗透率 / 已年减碳量 | {k['ev_vkt_share']*100:.1f}% / -{k['annual_ev_saved_kt']} kt CO₂/年 |
| 人群尾气暴露基尼系数 / 红警街区数 | {k['exposure_gini']} / {k['high_risk_blocks']} 个 |
| 国庆黄金周日碳排相对工作日跃迁 | {k['holiday_co2_surge_pct']:+.2f}% |

## 二、反事实政策组合推演结果

- **重卡电动化/换电替代**：{sim['params']['truck_ev_replace_pct']:.0f}%
- **乘用车新能源替代**：{sim['params']['pc_ev_replace_pct']:.0f}%
- **核心低排放区 (LEZ)**：半径 {sim['params']['lez_radius_km']:.1f} km，燃油车限排 {sim['params']['lez_ice_reduction_pct']:.0f}%
- **过境干道货运绕行分流**：{sim['params']['arterial_diversion_pct']:.0f}%

**核心减排与健康效益**：
- 年净减碳量：**-{m['co2_saved_kt_yr']} kt CO₂/年**（降幅 **-{m['co2_saved_pct']}%**），碳市场年估值约 **¥{m['ets_value_wan_cny']:,.1f} 万元**，等效植树 **{m['equiv_trees_wan']:,.1f} 万棵**；
- 人口加权尾气暴露指数（EWHEI）由 **{m['base_pw_exposure']}** 降至 **{m['new_pw_exposure']}**（降幅 **-{m['exposure_drop_pct']}%**）；
- 消除红警高危街区 **{m['cleared_hotspots']}** 个，暴露基尼系数从 **{m['base_exposure_gini']}** 优化至 **{m['new_exposure_gini']}**。

## 三、Top 10 优先治理受益街区清单

| 街区ID | 行政区 | 功能/地标 | 距中心(km) | 基准EWHEI | 治理后EWHEI | 年减碳(t) |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: |
"""
            for b in sim["top_beneficiaries"][:10]:
                md += f"| {b['block_id']} | {b['district']} | {b['aoi']} | {b['dist_km']} | {b['base_ewhei']} | {b['new_ewhei']} | -{b['co2_saved_t_yr']} |\n"

            md += "\n## 四、Top 10 高排重卡与干道走廊清单\n\n| 道路名称 | 方向 | 长度(km) | 日碳排(t) | 重卡碳排占比 | 新能源占比 | 主力重卡品牌 |\n| :--- | :---: | ---: | ---: | ---: | ---: | :--- |\n"
            for c in s["top_corridors"][:10]:
                md += f"| {c['name']} | {c['direction']} | {c['length_km']} | {c['daily_co2_ttw_t']} | {c['truck_co2_share']*100:.1f}% | {c['ev_vkt_share']*100:.1f}% | {'、'.join(c['top_truck_brands']) or '-'} |\n"

            return self._send_json({"filename": f"CarbonPulse_{city_id}_Report.md", "markdown": md})

        if path == "/api/agent/stream":
            prompt = str(body.get("prompt", "")).strip()
            active_city = str(body.get("city_id", "xian"))
            sim_params = body.get("sim_params") or None

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            try:
                for evt in run_agent_stream(prompt, active_city, STORE, MCP_CLIENT, sim_params):
                    chunk = f"data: {json.dumps(evt, ensure_ascii=False)}\n\n".encode("utf-8")
                    self.wfile.write(chunk)
                    self.wfile.flush()
                self.wfile.write(b"data: {\"type\":\"done\"}\n\n")
                self.wfile.flush()
            except BrokenPipeError:
                pass
            return

        return self._send_json({"error": f"Unknown POST endpoint: {path}"}, 404)


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main():
    host = os.environ.get("CARBONPULSE_HOST", "127.0.0.1")
    port = int(os.environ.get("CARBONPULSE_PORT", "8765"))
    if "--port" in sys.argv:
        idx = sys.argv.index("--port")
        if idx + 1 < len(sys.argv):
            port = int(sys.argv[idx + 1])
    if "--api-key" in sys.argv:
        idx = sys.argv.index("--api-key")
        if idx + 1 < len(sys.argv):
            MCP_CLIENT._explicit_key = sys.argv[idx + 1].strip()
    server = ReusableThreadingHTTPServer((host, port), CarbonPulseHandler)
    print(f"CarbonPulse-Qianyu Server running at http://{host}:{port}", flush=True)
    print(f"Qianyu MCP Configured: {MCP_CLIENT.is_configured} ({MCP_CLIENT.endpoint})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
