#!/usr/bin/env python3
"""
CarbonPulse-Qianyu Spatial Decision Agent Orchestrator (agent.py)

Transparent multi-step Agentic workflow combining:
  1. Local High-Precision Spatial Carbon & Exposure Engine (VKT-conserving natural blocks)
  2. What-If Counterfactual Policy Simulator
  3. Real Amap Qianyu Official MCP Server Tools (isochrone, poi_category_stats,
     crowd_aggregate_profile, personal_map, etc.)

Yields structured events for Server-Sent Events (SSE) live tracing in the UI,
so judges see every Thought -> Tool Call -> Observation -> Map Action -> Executive Decision!
"""

from __future__ import annotations

import datetime
import json
import re
from typing import Any, Generator

from qianyu_mcp import QianyuMCPClient
from simulator import CityDataStore, simulate_policy


CITY_ALIASES = {
    "xian": ["西安", "xian", "xi'an", "城墙", "明城墙", "钟楼"],
    "yulin": ["榆林", "横山", "yulin", "煤运", "陕北"],
    "nanchang": ["南昌", "nanchang", "赣江", "八一"],
    "shanghai": ["上海", "shanghai", "浦东", "外环", "集卡"],
    "beijing": ["北京", "beijing", "二环", "五环", "首都"],
}


def detect_cities(prompt: str, active_city: str) -> list[str]:
    p = prompt.lower()
    found = []
    for cid, kws in CITY_ALIASES.items():
        if any(k in p for k in kws):
            found.append(cid)
    if not found:
        return [active_city or "xian"]
    return found


def extract_number(prompt: str, patterns: list[str], default: float) -> float:
    for pat in patterns:
        m = re.search(pat, prompt)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    return default


def run_agent_stream(
    prompt: str,
    active_city: str,
    store: CityDataStore,
    mcp: QianyuMCPClient,
    sim_params: dict[str, Any] | None = None,
) -> Generator[dict[str, Any], None, None]:
    p = prompt.strip()
    p_low = p.lower()
    cities = detect_cities(p, active_city)
    primary = cities[0]
    manifest = store.get_manifest()
    city_map = {c["city_id"]: c for c in manifest.get("cities", [])}

    is_compare = any(k in p_low for k in ["对比", "比较", "五城", "双城", "差异", "compare", "梯度"])
    is_sim = any(k in p_low for k in ["推演", "模拟", "电动化", "换电", "低排放", "lez", "限行", "分流", "减碳", "方案", "政策", "规划", "走廊"])
    is_mcp_map = any(k in p_low for k in ["踏勘", "个人地图", "二维码", "mcp", "等时圈", "充电", "人群画像", "千舆"])
    is_ingest = any(k in p_low for k in ["采集", "接入", "上海", "北京", "南昌", "状态"]) and any(
        k in p_low for k in ["采集", "接入", "脚本", "状态", "拉取", "怎么加"]
    )

    yield {
        "type": "thought",
        "title": "时空意图解析与工具链编排",
        "content": (
            f"识别目标城市：{', '.join(city_map.get(c, {}).get('name', c) for c in cities)}；"
            f"任务模式：{'跨城梯度对比' if is_compare else ''}"
            f"{' + 反事实减碳推演' if is_sim else ''}"
            f"{' + 高德千舆 MCP 实时验证' if (is_mcp_map or is_sim) else '空间碳排与暴露诊断'}。"
            f"当前千舆 MCP 连接状态：{'已直连云端 (Live MCP)' if mcp.is_configured else '标准报文沙盒预览 (配置 Key 即实时执行)'}。"
        ),
    }

    # Branch 1: Multi-city ingestion / onboarding status query
    if is_ingest:
        yield {
            "type": "tool_call",
            "tool": "local:five_city_manifest",
            "args": {"cities": list(city_map.keys())},
        }
        status_rows = [
            {
                "city": c["name"],
                "status": c["status_label"],
                "n_blocks": (c.get("kpis") or {}).get("n_blocks", "-"),
                "annual_co2_kt": (c.get("kpis") or {}).get("annual_co2_ttw_kt", "-"),
                "collect_cmd": c.get("collect_command", "已就绪"),
            }
            for c in manifest.get("cities", [])
        ]
        yield {"type": "tool_result", "tool": "local:five_city_manifest", "result": status_rows}
        md = [
            "### 五城高德千舆数据接入状态与一键补采方案\n",
            "| 城市 | 城市梯度定位 | 当前状态 | 自然街区/单元 | 年交通碳排 (TTW) |",
            "| :--- | :--- | :--- | ---: | ---: |",
        ]
        for c in manifest.get("cities", []):
            k = c.get("kpis") or {}
            co2_str = f"{k['annual_co2_ttw_kt']} kt/yr" if k.get("annual_co2_ttw_kt") else "待拉取"
            md.append(
                f"| **{c['name']}** | {c['tier']} | {c['status_label']} | {k.get('n_blocks', '待生成')} | {co2_str} |"
            )
        md.append("\n#### 补全南昌、上海、北京三城真实数据只需两步：")
        md.append("```bash")
        md.append('export QIANYU_API_KEY="你的高德千舆 Web 服务 Key"')
        md.append("# 1) 先查看待提交的异步任务清单与范围（0 积分）：")
        md.append("python3 carbonpulse_5cities/data_pipeline/collect_5cities_qianyu.py plan nanchang shanghai beijing")
        md.append("# 2) 一键提交 + 轮询 + 下载 + 自动重算入库（--road-days 31 省积分 / 62 含国庆）：")
        md.append("python3 carbonpulse_5cities/data_pipeline/collect_5cities_qianyu.py run nanchang shanghai beijing --road-days 31")
        md.append("```")
        md.append("\n数据入库后刷新界面，南昌、上海、北京将自动激活全部 3D 碳排地图、人群暴露热点、政策反事实模拟与五城梯度对比！")
        yield {"type": "answer", "content": "\n".join(md)}
        return

    # Branch 2: Cross-city comparison (all live cities, or specifically named cities)
    if is_compare:
        live_cities = [c["city_id"] for c in manifest.get("cities", []) if c["status"] == "live_real_data"]
        target_compare = [c for c in cities if c in live_cities]
        if len(target_compare) < 2:
            target_compare = live_cities

        yield {
            "type": "tool_call",
            "tool": "local:cross_city_carbon_benchmark",
            "args": {"cities": target_compare},
        }
        comp_data = []
        for cid in target_compare:
            s = store.get_summary(cid)
            if not s:
                continue
            k = s["kpis"]
            comp_data.append({
                "city": s["name"],
                "tier": s["tier"],
                "n_blocks": k["n_blocks"],
                "n_links": k["n_links"],
                "daily_vkt_million": k["daily_vkt_million"],
                "annual_co2_ttw_kt": k["annual_co2_ttw_kt"],
                "annual_co2_wtw_kt": k["annual_co2_wtw_kt"],
                "truck_vkt_share_pct": round(k["truck_vkt_share"] * 100, 1),
                "truck_co2_share_pct": round(k["truck_co2_share"] * 100, 1),
                "ev_vkt_share_pct": round(k["ev_vkt_share"] * 100, 1),
                "diesel_vkt_share_pct": round(k["diesel_vkt_share"] * 100, 1),
                "annual_ev_saved_kt": k["annual_ev_saved_kt"],
                "exposure_gini": k["exposure_gini"],
                "holiday_co2_surge_pct": k["holiday_co2_surge_pct"],
                "top_truck_brands": [b["brand"] for b in s.get("top_truck_brands", [])[:4]],
            })
        yield {"type": "tool_result", "tool": "local:cross_city_carbon_benchmark", "result": comp_data}

        lines = [
            "### 跨城交通碳排结构与人群暴露不平等深度对比\n",
            "| 核心指标 | " + " | ".join(f"**{d['city']}**" for d in comp_data) + " |",
            "| :--- | " + " | ".join("---:" for _ in comp_data) + " |",
            "| 城市类型 | " + " | ".join(d["tier"] for d in comp_data) + " |",
            "| 自然街区 / 监测路段 | " + " | ".join(f"{d['n_blocks']:,} 块 / {d['n_links']:,} 条" for d in comp_data) + " |",
            "| 工作日总走行量 (VKT) | " + " | ".join(f"{d['daily_vkt_million']} 百万车公里/日" for d in comp_data) + " |",
            "| 年道路尾气碳排 (TTW) | " + " | ".join(f"**{d['annual_co2_ttw_kt']} kt CO₂/年**" for d in comp_data) + " |",
            "| 年全生命周期碳排 (WTW) | " + " | ".join(f"{d['annual_co2_wtw_kt']} kt CO₂/年" for d in comp_data) + " |",
            "| 货车/重卡 VKT 占比 | " + " | ".join(f"{d['truck_vkt_share_pct']}%" for d in comp_data) + " |",
            "| **货车/重卡碳排贡献占比** | " + " | ".join(f"**{d['truck_co2_share_pct']}%**" for d in comp_data) + " |",
            "| 柴油车 VKT 占比 | " + " | ".join(f"{d['diesel_vkt_share_pct']}%" for d in comp_data) + " |",
            "| 新能源车 (NEV) 渗透率 | " + " | ".join(f"**{d['ev_vkt_share_pct']}%**" for d in comp_data) + " |",
            "| 新能源已实现年减碳量 | " + " | ".join(f"-{d['annual_ev_saved_kt']} kt CO₂/年" for d in comp_data) + " |",
            "| 人群尾气暴露基尼系数 | " + " | ".join(f"**{d['exposure_gini']}**" for d in comp_data) + " |",
            "| 国庆黄金周日碳排跃迁 | " + " | ".join(f"{d['holiday_co2_surge_pct']:+.1f}%" for d in comp_data) + " |",
            "| 主力重卡品牌光谱 | " + " | ".join("、".join(d["top_truck_brands"]) or "-" for d in comp_data) + " |",
            "\n#### 核心科学发现与差异化治理路径",
        ]
        if len(comp_data) >= 2:
            top_co2 = max(comp_data, key=lambda x: x["annual_co2_ttw_kt"])
            top_trk = max(comp_data, key=lambda x: x["truck_co2_share_pct"])
            top_ev = max(comp_data, key=lambda x: x["ev_vkt_share_pct"])
            top_gini = max(comp_data, key=lambda x: x["exposure_gini"])
            lines.append(
                f"1. **五城碳排与电动化梯度**：规模上 **{top_co2['city']}** 年道路尾气碳排最高（**{top_co2['annual_co2_ttw_kt']} kt/年**）；电动化转型上 **{top_ev['city']}** 新能源渗透率领跑全谱（**{top_ev['ev_vkt_share_pct']}%**，已年减碳 **{top_ev['annual_ev_saved_kt']} kt**）。"
            )
            lines.append(
                f"2. **重卡主宰效应与暴露不平等**：**{top_trk['city']}** 仅凭 **{top_trk['truck_vkt_share_pct']}%** 的货车走行量即贡献高达 **{top_trk['truck_co2_share_pct']}%** 的道路碳排（主力品牌：{'、'.join(top_trk['top_truck_brands'])}）；而 **{top_gini['city']}** 人群尾气暴露基尼系数最高（**{top_gini['exposure_gini']}**），暴露风险高度极化。"
            )
            lines.append(
                "3. **分城精准治理范式**：超一线与历史大都市（北京、上海、西安）应主攻**「核心低排放区 (LEZ) + 外环过境集卡/货车电动化分流」**以压降高密人口暴露；省会成长型城市（南昌）侧重**「跨江廊道公交电动化 + 滨江慢行保护」**；能源重卡枢纽（榆林横山）则应直击痛点，打造**「煤运干线新能源重卡换电走廊 + 穿城货车绕行」**。"
            )
        pending_names = [c["name"] for c in manifest.get("cities", []) if c["status"] != "live_real_data"]
        if pending_names:
            lines.append(
                f"3. **五城扩展就绪**：{'、'.join(pending_names)} 已配置标准千舆采集槽位，接入真实数据后将补齐超一线港口/首都梯度，形成完整五城中国城市交通碳谱。"
            )
        yield {"type": "answer", "content": "\n".join(lines)}
        return

    # Branch 3: Single-city deep diagnosis + counterfactual simulation + live Qianyu MCP tool orchestration
    summary = store.get_summary(primary)
    if not summary or summary.get("status") != "live_real_data":
        # Gracefully explain city status and offer immediate onboarding details
        yield {
            "type": "tool_call",
            "tool": "local:get_city_status",
            "args": {"city_id": primary},
        }
        yield {"type": "tool_result", "tool": "local:get_city_status", "result": summary or {"status": "not_found"}}
        cname = summary["name"] if summary else primary
        cmd = (summary or {}).get("collect_command", f"python3 data_pipeline/collect_5cities_qianyu.py run {primary}")
        yield {
            "type": "answer",
            "content": (
                f"### {cname} 当前状态：{(summary or {}).get('status_label', '待采集')}\n\n"
                f"系统严格坚持**零虚构、100%高德千舆真实数据溯源**原则。{cname} 的空间配置与采集管线已就绪"
                f"{'（已加载 ' + str(summary['kpis']['n_blocks']) + ' 个真实自然街区多边形）' if summary and summary.get('kpis') else ''}，"
                f"运行以下命令即可一键拉取高德千舆真实车流与人流并自动入库：\n\n```bash\n{cmd}\n```\n\n"
                f"目前你可以立即切换至 **西安** 或 **榆林横山** 体验全量真实数据的碳排诊断、政策推演与高德千舆 MCP 实时编排！"
            ),
        }
        return

    # Step 1: Pull city diagnostics & top hotspots/corridors
    yield {
        "type": "tool_call",
        "tool": "local:city_carbon_diagnostics",
        "args": {"city_id": primary, "top_k": 5},
    }
    k = summary["kpis"]
    top_hs = summary.get("top_hotspots", [])[:5]
    top_cor = summary.get("top_corridors", [])[:5]
    diag_obs = {
        "city": summary["name"],
        "annual_co2_ttw_kt": k["annual_co2_ttw_kt"],
        "truck_co2_share": f"{k['truck_co2_share']*100:.1f}%",
        "ev_vkt_share": f"{k['ev_vkt_share']*100:.1f}%",
        "exposure_gini": k["exposure_gini"],
        "top3_hotspots": [
            {"block_id": h["block_id"], "district": h["district"], "aoi": h["aoi_name"] or h["aoi_cat"] or "混合街区", "ewhei": h["ewhei"], "co2_t_yr": h["co2_ttw_t_yr"]}
            for h in top_hs[:3]
        ],
        "top3_corridors": [
            {"road": f"{c['name']}({c['direction']})", "daily_co2_t": c["daily_co2_ttw_t"], "truck_co2_share": f"{c['truck_co2_share']*100:.1f}%", "top_truck_brands": c["top_truck_brands"]}
            for c in top_cor[:3]
        ],
    }
    yield {"type": "tool_result", "tool": "local:city_carbon_diagnostics", "result": diag_obs}

    # Step 2: Run What-If Policy Counterfactual Simulation
    dp = dict(summary.get("default_policy") or {})
    if sim_params:
        dp.update({k_: v_ for k_, v_ in sim_params.items() if v_ is not None})
    # Override from natural language numbers if user explicitly stated percentages/km
    trk_pct = extract_number(p, [r"重卡.*?(\d+(?:\.\d+)?)\s*%", r"货车.*?(\d+(?:\.\d+)?)\s*%", r"电动化.*?(\d+(?:\.\d+)?)\s*%"], dp.get("truck_ev_replace_pct", 50))
    pc_pct = extract_number(p, [r"乘用车.*?(\d+(?:\.\d+)?)\s*%", r"私家车.*?(\d+(?:\.\d+)?)\s*%"], dp.get("pc_ev_replace_pct", 25))
    lez_km = extract_number(p, [r"(\d+(?:\.\d+)?)\s*(?:km|公里|千米)"], dp.get("lez_radius_km", 5.0))
    lez_cut = extract_number(p, [r"限行.*?(\d+(?:\.\d+)?)\s*%", r"低排放.*?(\d+(?:\.\d+)?)\s*%"], dp.get("lez_ice_reduction_pct", 35))
    div_pct = extract_number(p, [r"分流.*?(\d+(?:\.\d+)?)\s*%", r"绕行.*?(\d+(?:\.\d+)?)\s*%"], dp.get("arterial_diversion_pct", 35))
    scope = "wtw" if ("wtw" in p_low or "全生命周期" in p_low or "电网" in p_low) else dp.get("scope", "ttw")

    yield {
        "type": "tool_call",
        "tool": "local:counterfactual_policy_simulator",
        "args": {
            "city_id": primary,
            "truck_ev_replace_pct": trk_pct,
            "pc_ev_replace_pct": pc_pct,
            "lez_radius_km": lez_km,
            "lez_ice_reduction_pct": lez_cut,
            "arterial_diversion_pct": div_pct,
            "scope": scope,
        },
    }
    sim_res = simulate_policy(
        store,
        primary,
        truck_ev_replace_pct=trk_pct,
        pc_ev_replace_pct=pc_pct,
        lez_radius_km=lez_km,
        lez_ice_reduction_pct=lez_cut,
        arterial_diversion_pct=div_pct,
        scope=scope,
        include_block_deltas=False,
    )
    yield {
        "type": "tool_result",
        "tool": "local:counterfactual_policy_simulator",
        "result": sim_res.get("metrics"),
    }

    # Push live map action so frontend updates sliders, draws LEZ ring, and flies to city
    yield {
        "type": "map_action",
        "city_id": primary,
        "params": sim_res["params"],
        "focus_point": [top_hs[0]["lng"], top_hs[0]["lat"]] if top_hs else summary["center"],
    }

    # Step 3: Orchestrate real Amap Qianyu MCP Tools on top hotspot / corridor!
    mcp_artifacts = {}
    if top_hs:
        h0 = top_hs[0]
        # 3a) Audit EV charging / swap infrastructure around top carbon hotspot
        yield {
            "type": "tool_call",
            "tool": "qianyu_mcp:poi_category_stats",
            "args": {"location": f"{h0['lng']},{h0['lat']}", "radius": 2000, "nameKeywords": "充电站,换电站"},
        }
        ev_audit = mcp.build_poi_ev_charger_audit(h0["lng"], h0["lat"], radius_m=2000)
        yield {"type": "tool_result", "tool": "qianyu_mcp:poi_category_stats", "result": ev_audit}
        mcp_artifacts["ev_audit"] = ev_audit

        # 3b) Generate 15-min walking/transit low-carbon replacement isochrone around top hotspot
        yield {
            "type": "tool_call",
            "tool": "qianyu_mcp:isochrone",
            "args": {"location": f"{h0['lng']},{h0['lat']}", "originName": f"{summary['name']}-{h0['block_id']}", "transportModeCode": 6, "travelTimeMinutes": 15},
        }
        iso_res = mcp.build_isochrone_call(h0["lng"], h0["lat"], f"{summary['name']}热点{h0['block_id']}", minutes=15, transport_mode=6)
        yield {"type": "tool_result", "tool": "qianyu_mcp:isochrone", "result": iso_res}
        mcp_artifacts["isochrone"] = iso_res

        # 3c) Generate Amap Personal Map field-inspection route & QR code across Top 6 hotspots
        pts = [
            {
                "name": f"热点{idx+1}:{h['district']}-{h['aoi_name'] or h['aoi_cat'] or h['block_id']}(EWHEI={h['ewhei']})",
                "lon": h["lng"],
                "lat": h["lat"],
            }
            for idx, h in enumerate(top_hs[:5])
        ]
        yield {
            "type": "tool_call",
            "tool": "qianyu_mcp:personal_map",
            "args": {"orgName": f"碳脉·千舆 | {summary['name']}零碳治理踏勘路线", "points_count": len(pts)},
        }
        pmap_res = mcp.build_personal_map_call(
            org_name=f"碳脉·千舆·{summary['name']}优先治理踏勘图",
            route_title=f"{summary['name']}高暴露热点与重卡廊道踏勘路线",
            points=pts,
            city_hint=summary["name"],
        )
        yield {"type": "tool_result", "tool": "qianyu_mcp:personal_map", "result": pmap_res}
        mcp_artifacts["personal_map"] = pmap_res

    # Step 4: Synthesize grounded, decision-grade Markdown brief
    m = sim_res["metrics"]
    ben = sim_res["top_beneficiaries"][:5]
    pmap_obj = mcp_artifacts.get("personal_map") or {}
    pmap_mode = pmap_obj.get("mode", "dry_run")
    pmap_link_block = ""
    if pmap_mode == "live_mcp":
        rpc_res = (pmap_obj.get("response") or {}).get("result") or {}
        sc = rpc_res.get("structuredContent") or {}
        if not sc:
            for item in rpc_res.get("content") or []:
                try:
                    sc = json.loads(item.get("text", "{}"))
                    break
                except Exception:
                    pass
        schema_url = sc.get("schemaUrl") or (sc.get("data") or {}).get("schemaUrl")
        qr_url = sc.get("qrCodeUrl") or (sc.get("data") or {}).get("qrCodeUrl")
        if schema_url or qr_url:
            if schema_url:
                pmap_link_block += f"- **高德个人地图踏勘链接（MCP 实时生成）**：{schema_url}\n"
            if qr_url:
                pmap_link_block += f"- **高德手机扫码踏勘二维码**：![高德踏勘二维码]({qr_url})\n"
        else:
            pmap_link_block = f"- **高德个人地图 MCP 返回**：`{json.dumps(sc, ensure_ascii=False)[:220]}`\n"
    else:
        pmap_link_block = "- **高德千舆 MCP 实时踏勘与充换电审计**：已生成完整 JSON-RPC 2.0 工具编排报文（在右上角填入 `QIANYU_API_KEY` 即可一键生成高德地图扫码踏勘链接与实时等时圈）。\n"

    answer_lines = [
        f"### {summary['name']} 交通碳排诊断与零碳治理决策方案（{sim_res['scope']}）\n",
        f"#### 1. 现状诊断（高德千舆 {k['n_days']} 天全量路网 × {k['n_blocks']:,} 自然街区实证）",
        f"- **碳排总量与结构**：年道路交通碳排 **{k['annual_co2_ttw_kt']} kt CO₂/年**（WTW 全生命周期 **{k['annual_co2_wtw_kt']} kt/年**），其中货车/重卡仅占 **{k['truck_vkt_share']*100:.1f}%** 走行量，却贡献了 **{k['truck_co2_share']*100:.1f}%** 的总碳排（年排 **{k['annual_truck_co2_kt']} kt**）。",
        f"- **电动化与暴露不平等**：当前新能源渗透率 **{k['ev_vkt_share']*100:.1f}%**（已年减碳 **{k['annual_ev_saved_kt']} kt**），但人群尾气暴露基尼系数高达 **{k['exposure_gini']}**，共识别出 **{k['high_risk_blocks']}** 个「高碳排 × 高人群密度」红警街区。",
        f"- **头号高排廊道**：" + "、".join(
            f"**{c['name']}**（日排 {c['daily_co2_ttw_t']}t，重卡占比 {c['truck_co2_share']*100:.0f}%）" for c in top_cor[:3]
        ) + "。",
        f"\n#### 2. 反事实政策推演结果（重卡电动化 {trk_pct:.0f}% + 乘用车电动化 {pc_pct:.0f}% + {lez_km:.1f}km LEZ 限排 {lez_cut:.0f}% + 干道分流 {div_pct:.0f}%）",
        f"- **年净减碳量**：**-{m['co2_saved_kt_yr']} kt CO₂/年**（降幅 **-{m['co2_saved_pct']}%**），按全国碳市场 ¥95/吨 估值约 **¥{m['ets_value_wan_cny']:,.1f} 万元/年**，等效植树 **{m['equiv_trees_wan']:,.1f} 万棵**。",
        f"- **人群健康暴露压降**：人口加权暴露指数（EWHEI）由 **{m['base_pw_exposure']}** 降至 **{m['new_pw_exposure']}**（净降 **-{m['exposure_drop_pct']}%**），直接消除 **{m['cleared_hotspots']}** 个高危红警街区，暴露基尼系数由 **{m['base_exposure_gini']}** 优化至 **{m['new_exposure_gini']}**。",
        "\n#### 3. 优先治理受益街区清单（Top 5）",
        "| 街区编号 | 行政区 | 核心功能/地标 | 距离中心 | 治理前 EWHEI | 治理后 EWHEI | 年减碳 (t) |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: |",
    ]
    for b in ben:
        answer_lines.append(
            f"| `{b['block_id']}` | {b['district']} | {b['aoi']} | {b['dist_km']} km | {b['base_ewhei']} | **{b['new_ewhei']}** (-{b['ewhei_drop']}) | -{b['co2_saved_t_yr']} |"
        )
    answer_lines.append("\n#### 4. 高德千舆 MCP 落地工具闭环")
    answer_lines.append(pmap_link_block)
    answer_lines.append(f"> 生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} · 数据底座：高德千舆 `road_traffic_count` + `grid_traffic_stats` + 自然街区 VKT 守恒模型")

    yield {"type": "answer", "content": "\n".join(answer_lines)}
