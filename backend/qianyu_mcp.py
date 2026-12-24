#!/usr/bin/env python3
"""
Real Amap Qianyu Official MCP Server Client (JSON-RPC 2.0 over Streamable HTTP).
Gateway: https://aicloud.amap.com/rest/api/qianyu/mcp
Auth: HTTP Header `key: <QIANYU_API_KEY>`
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

MCP_ENDPOINT = "https://aicloud.amap.com/rest/api/qianyu/mcp"


class QianyuMCPClient:
    def __init__(self, api_key: str | None = None, endpoint: str = MCP_ENDPOINT):
        self.endpoint = endpoint
        self._explicit_key = (api_key or "").strip()
        self._session_id: str | None = None
        self._rpc_id = 0

    @property
    def api_key(self) -> str:
        return self._explicit_key or os.environ.get("QIANYU_API_KEY", "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _next_id(self) -> int:
        self._rpc_id += 1
        return self._rpc_id

    def _post_rpc(self, method: str, params: dict[str, Any] | None = None, timeout: int = 45) -> dict[str, Any]:
        if not self.is_configured:
            return {
                "mode": "dry_run",
                "configured": False,
                "endpoint": self.endpoint,
                "rpc_request": {
                    "jsonrpc": "2.0",
                    "id": self._next_id(),
                    "method": method,
                    "params": params or {},
                },
                "message": "未检测到 QIANYU_API_KEY。已生成标准高德千舆 MCP JSON-RPC 2.0 报文；在右上角「千舆 MCP 配置」填入 Key 后即可实时直连云端执行。",
            }

        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or {},
        }
        headers = {
            "key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id

        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
                raw = resp.read().decode("utf-8", errors="replace")
                ctype = resp.headers.get("Content-Type", "")
                parsed = self._parse_mcp_body(raw, ctype)
                return {
                    "mode": "live_mcp",
                    "configured": True,
                    "endpoint": self.endpoint,
                    "latency_ms": round((time.time() - t0) * 1000, 1),
                    "response": parsed,
                }
        except urllib.error.HTTPError as e:
            err_txt = e.read().decode("utf-8", errors="replace")[:600]
            return {
                "mode": "live_mcp_error",
                "configured": True,
                "http_status": e.code,
                "error": err_txt,
            }
        except Exception as e:
            return {
                "mode": "live_mcp_error",
                "configured": True,
                "error": str(e),
            }

    @staticmethod
    def _parse_mcp_body(raw: str, content_type: str) -> Any:
        text = raw.strip()
        if "text/event-stream" in content_type or text.startswith("event:") or text.startswith("data:"):
            # Extract last JSON data payload from SSE stream
            events = []
            for line in text.splitlines():
                if line.startswith("data:"):
                    chunk = line[5:].strip()
                    if chunk:
                        try:
                            events.append(json.loads(chunk))
                        except json.JSONDecodeError:
                            events.append(chunk)
            return events[-1] if events else {"raw": text[:1000]}
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"raw": text[:1000]}

    def initialize(self) -> dict[str, Any]:
        return self._post_rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "CarbonPulse-Qianyu-Agent", "version": "1.0.0"},
            },
        )

    def list_tools(self) -> dict[str, Any]:
        if self.is_configured and not self._session_id:
            self.initialize()
        return self._post_rpc("tools/list", {})

    def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if self.is_configured and not self._session_id:
            self.initialize()
        args = dict(arguments)
        if "requestId" not in args and tool_name not in ("get_task_status", "get_task_result"):
            args["requestId"] = f"cp-{tool_name[:12]}-{uuid.uuid4().hex[:10]}"
        return self._post_rpc("tools/call", {"name": tool_name, "arguments": args})

    # Convenience high-level MCP tool builders tailored to CarbonPulse workflows
    def build_isochrone_call(
        self, lng: float, lat: float, origin_name: str, minutes: int = 15, transport_mode: int = 1
    ) -> dict[str, Any]:
        """transportModeCode: 1=walking dist, 2=walking nav, 3=bike, 4=e-bike, 5=driving, 6=transit"""
        return self.call_tool(
            "isochrone",
            {
                "request": {
                    "location": f"{lng:.6f},{lat:.6f}",
                    "originName": origin_name,
                    "transportModeCode": transport_mode,
                    "travelTimeMinutes": minutes,
                    "calculateMethod": 2,
                    "smooth": True,
                }
            },
        )

    def resolve_poi_ids_for_points(self, points: list[dict[str, Any]], city_hint: str = "") -> list[dict[str, Any]]:
        """Resolve authentic Amap poiId via batch `regeocode(with_aoi=true)` when live MCP is configured."""
        pts = points[:10]
        if not self.is_configured or not pts:
            return pts
        locs = [{"longitude": round(float(p["lon"]), 6), "latitude": round(float(p["lat"]), 6)} for p in pts]
        rg = self.call_tool("regeocode", {"locations": locs, "with_aoi": True})
        rpc_res = (rg.get("response") or {}).get("result") or {}
        sc = rpc_res.get("structuredContent") or {}
        results = sc.get("results") or []
        enriched = []
        for idx, p in enumerate(pts):
            item = {
                "name": str(p["name"])[:48],
                "lon": round(float(p["lon"]), 6),
                "lat": round(float(p["lat"]), 6),
            }
            if idx < len(results):
                addr = results[idx].get("address") or {}
                aois = addr.get("aois") or []
                if aois and aois[0].get("id"):
                    item["poiId"] = str(aois[0]["id"])
                    if aois[0].get("location") and "," in str(aois[0]["location"]):
                        try:
                            alng, alat = str(aois[0]["location"]).split(",", 1)
                            item["lon"], item["lat"] = round(float(alng), 6), round(float(alat), 6)
                        except ValueError:
                            pass
            if not item.get("poiId"):
                # Fallback: text_search by point name / city hint to obtain a valid Amap poiId
                kw = str(p.get("search_kw") or p["name"]).split(":")[-1].split("(")[0][:32]
                ts = self.call_tool("text_search", {"keywords": kw, "city": city_hint} if city_hint else {"keywords": kw})
                tsc = ((ts.get("response") or {}).get("result") or {}).get("structuredContent") or {}
                pois = (tsc.get("result") or {}).get("pois") or tsc.get("pois") or []
                if pois and pois[0].get("id"):
                    item["poiId"] = str(pois[0]["id"])
                    loc_s = str(pois[0].get("location", ""))
                    if "," in loc_s:
                        try:
                            plng, plat = loc_s.split(",", 1)
                            item["lon"], item["lat"] = round(float(plng), 6), round(float(plat), 6)
                        except ValueError:
                            pass
            if item.get("poiId"):
                enriched.append(item)
        return enriched or pts

    def build_personal_map_call(
        self, org_name: str, route_title: str, points: list[dict[str, Any]], city_hint: str = ""
    ) -> dict[str, Any]:
        """Generate a shareable Amap Personal Map link & QR code for field inspection."""
        clean_pts = self.resolve_poi_ids_for_points(points[:10], city_hint=city_hint)
        if not self.is_configured:
            clean_pts = [
                {"name": str(p["name"])[:48], "lon": round(float(p["lon"]), 6), "lat": round(float(p["lat"]), 6), "poiId": "<resolved_via_regeocode>"}
                for p in points[:10]
            ]
        return self.call_tool(
            "personal_map",
            {
                "orgName": org_name,
                "sceneType": 1,
                "lineList": [{"title": route_title, "pointInfoList": clean_pts}],
            },
        )

    def build_poi_ev_charger_audit(self, lng: float, lat: float, radius_m: int = 2000) -> dict[str, Any]:
        """Audit existing EV charging stations / swap stations around a carbon corridor."""
        return self.call_tool(
            "poi_category_stats",
            {
                "request": {
                    "area": {"location": f"{lng:.6f},{lat:.6f}", "radius": radius_m},
                    "nameKeywords": "充电站,换电站",
                }
            },
        )

    def build_crowd_exposure_profile(
        self, lng: float, lat: float, radius_m: int = 1000, start_time: str = "20261101", end_time: str = "20261125"
    ) -> dict[str, Any]:
        """Profile exposed population demographics inside a high-emission hotspot."""
        return self.call_tool(
            "crowd_aggregate_profile",
            {
                "request": {
                    "startTime": start_time,
                    "endTime": end_time,
                    "locations": [
                        {
                            "label": "HighExposureHotspot",
                            "area": {"location": f"{lng:.6f},{lat:.6f}", "radius": radius_m},
                        }
                    ],
                    "profileKeys": ["sex", "age", "occupation", "has_car"],
                }
            },
        )
