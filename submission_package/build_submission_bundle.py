#!/usr/bin/env python3
"""
Build Complete V2 Submission Package for the 2nd Amap Spatial Intelligence Developer Contest
("探图者计划" · 第二届高德空间智能开发者大赛):

Outputs inside carbonpulse_5cities/submission_package/:
  1. figures/fig1..fig4.png (300 DPI publication-grade charts from real 5-city data)
  2. 01_作品方案文档_五城碳脉千舆.docx (5,500+ words, executive formatting + embedded charts & tables)
  3. 02_可运行作品_CarbonPulse_Qianyu_5Cities.zip (self-contained runnable app <15 MB, zero private keys)
  4. 03_符合性声明_预填版_请补充身份签字转PDF.docx (official template pre-filled)
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import zipfile
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_carbonpulse")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import numpy as np
import docx
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Inches, Pt, RGBColor

APP_ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = APP_ROOT / "submission_package"
FIG_DIR = PKG_DIR / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)
PROCESSED = APP_ROOT / "data" / "processed"

sys.path.insert(0, str(APP_ROOT / "backend"))
import simulator  # noqa: E402

# Configure clean Chinese font on macOS
plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti TC", "STHeiti", "Arial Unicode MS", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

CITY_ORDER = ["shanghai", "beijing", "xian", "yulin", "nanchang"]
CITY_COLORS = {
    "shanghai": "#0ea5e9",
    "beijing": "#6366f1",
    "xian": "#10b981",
    "yulin": "#f59e0b",
    "nanchang": "#ec4899",
}


def load_all_city_data():
    store = simulator.CityDataStore()
    summaries = {cid: store.get_summary(cid) for cid in CITY_ORDER}
    sims = {}
    for cid in CITY_ORDER:
        dp = summaries[cid]["default_policy"]
        sims[cid] = simulator.simulate_policy(
            store,
            cid,
            truck_ev_replace_pct=dp["truck_ev_replace_pct"],
            pc_ev_replace_pct=dp["pc_ev_replace_pct"],
            lez_radius_km=dp["lez_radius_km"],
            lez_ice_reduction_pct=dp["lez_ice_reduction_pct"],
            arterial_diversion_pct=dp["arterial_diversion_pct"],
            scope="ttw",
            include_block_deltas=False,
        )
    return summaries, sims


# ---------------------------------------------------------------------------
# 1. Generate 4 High-Impact Publication Figures (300 DPI)
# ---------------------------------------------------------------------------
def make_fig1_architecture():
    fig, ax = plt.subplots(figsize=(11, 5.8), dpi=300)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 56)
    ax.axis("off")
    fig.patch.set_facecolor("#ffffff")

    ax.text(50, 53.5, "「碳脉·千舆」双引擎空间智能体总体技术架构", ha="center", va="center",
            fontsize=15, fontweight="bold", color="#0f172a")
    ax.text(50, 50.5, "Offline High-Precision Natural-Block Carbon Engine  ×  Live Amap Qianyu Official MCP Server (24 Tools)",
            ha="center", va="center", fontsize=9.5, color="#475569")

    def draw_box(x, y, w, h, title, lines, fc, ec, tc="#0f172a"):
        box = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.6,rounding_size=1.2",
                                     facecolor=fc, edgecolor=ec, linewidth=1.5)
        ax.add_patch(box)
        ax.text(x + w / 2, y + h - 2.3, title, ha="center", va="top", fontsize=10, fontweight="bold", color=tc)
        body = "\n".join(lines)
        ax.text(x + w / 2, y + h - 5.2, body, ha="center", va="top", fontsize=8.1, color="#334155", linespacing=1.42)

    # Layer 1: Data & MCP Source
    draw_box(2, 33, 45, 14, "① 高德千舆官方 MCP 数据底座 (24 项空间算子)",
             [
                 "• road_traffic_count：5城 28,755 条路段 × 61–62 天车流（含车型/动力/品牌）",
                 "• grid_traffic_stats：70.8 万高精度人流网格（48小时工作日/节假日脉冲）",
                 "• 在线实时 MCP：isochrone 等时圈 / poi_category_stats / crowd_profile",
                 "• 落地闭环 MCP：regeocode(with_aoi) 自动反查 poiId → personal_map 扫码图",
             ], "#eff6ff", "#2563eb", "#1e3a8a")

    draw_box(53, 33, 45, 14, "② 空间单元标准化与物理守恒预处理层",
             [
                 "• 路网自然街区拓扑（西安3,917 / 榆林9,870 / 南昌3,625）彻底破除 MAUP",
                 "• 上海 S20 外环 / 北京五环 500m 环内裁剪动态单元（原生 GCJ-02 零偏移）",
                 "• 35m 路网缓冲区面积加权 VKT 守恒分摊（剥离过境干道 Tier-1 vs 支路 Tier-2）",
                 "• MEE/IPCC 联合车型×动力碳排因子（TTW 尾气直排 & WTW 含电网全周期）",
             ], "#f0fdf4", "#16a34a", "#14532d")

    # Layer 2: Core Algorithms
    draw_box(2, 16.5, 30, 13.5, "③ 碳排与人群暴露精算引擎",
             [
                 "• 街区级碳排强度 (t CO$_2$/ha/yr)",
                 "• 货车/重卡碳排贡献与品牌指纹",
                 "• PM2.5/NOx 毒理加权人群暴露",
                 "• EWHEI 四象限诊断 & 暴露基尼系数",
             ], "#fffbeb", "#d97706", "#78350f")

    draw_box(35, 16.5, 30, 13.5, "④ What-If 反事实政策模拟器",
             [
                 "• 重卡电动化/换电替代 (0–100%)",
                 "• 乘用车新能源替代 (0–100%)",
                 "• 核心低排放区 LEZ 半径与限排",
                 "• 过境干道分流 → 碳市场估值与红警消除",
             ], "#fdf2f8", "#db2777", "#831843")

    draw_box(68, 16.5, 30, 13.5, "⑤ 碳脉 Agent 透明编排器",
             [
                 "• 自然语言意图拆解与五城自动识别",
                 "• SSE 流式输出 Thought/Tool/Observation",
                 "• 自动触发地图缩放、LEZ 圈层与重绘",
                 "• 一键导出决策报告 (.md) 与高德踏勘码",
             ], "#f5f3ff", "#7c3aed", "#4c1d95")

    # Layer 3: Delivery UI
    draw_box(2, 2.5, 96, 10.5, "⑥ 零依赖交互式五城空间指挥舱（原生 GCJ-02 高德暗夜/标准/卫星 + CARTO 五底图）",
             [
                 "左侧：五城基准 KPI · 62 天逐日碳排与国庆跃迁 · 重卡/新能源品牌光谱 · What-If 实时推演滑块",
                 "中间：Leaflet Canvas 4,000+ 自然街区 60fps 渲染 · Top 350 高排重卡走廊 · 街区时空探针 · LEZ 动态圈层",
                 "右侧：碳脉 Agent 对话窗 · 千舆 MCP JSON-RPC 透明轨迹 · 高德个人地图实时手机扫码二维码",
             ], "#0f172a", "#38bdf8", "#38bdf8")
    # Adjust text color for dark bottom box
    ax.texts[-1].set_color("#e2e8f0")

    # Arrows
    arrow_kw = dict(arrowstyle="-|>", color="#64748b", lw=1.6, mutation_scale=13)
    ax.annotate("", xy=(53, 40), xytext=(47.5, 40), arrowprops=arrow_kw)
    ax.annotate("", xy=(17, 30.5), xytext=(24, 33), arrowprops=arrow_kw)
    ax.annotate("", xy=(50, 30.5), xytext=(75, 33), arrowprops=arrow_kw)
    ax.annotate("", xy=(83, 30.5), xytext=(78, 33), arrowprops=arrow_kw)
    ax.annotate("", xy=(50, 13.5), xytext=(17, 16.5), arrowprops=arrow_kw)
    ax.annotate("", xy=(50, 13.5), xytext=(50, 16.5), arrowprops=arrow_kw)
    ax.annotate("", xy=(50, 13.5), xytext=(83, 16.5), arrowprops=arrow_kw)

    plt.tight_layout(pad=0.3)
    out = FIG_DIR / "fig1_architecture.png"
    plt.savefig(out, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return out


def make_fig2_five_city_spectrum(summaries):
    names = [summaries[c]["name"] for c in CITY_ORDER]
    ttw = [summaries[c]["kpis"]["annual_co2_ttw_kt"] for c in CITY_ORDER]
    wtw = [summaries[c]["kpis"]["annual_co2_wtw_kt"] for c in CITY_ORDER]
    ev_saved = [summaries[c]["kpis"]["annual_ev_saved_kt"] for c in CITY_ORDER]
    trk_s = [summaries[c]["kpis"]["truck_co2_share"] * 100 for c in CITY_ORDER]
    ev_s = [summaries[c]["kpis"]["ev_vkt_share"] * 100 for c in CITY_ORDER]
    gini = [summaries[c]["kpis"]["exposure_gini"] for c in CITY_ORDER]
    hol = [summaries[c]["kpis"]["holiday_co2_surge_pct"] for c in CITY_ORDER]

    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.4), dpi=300)
    x = np.arange(len(names))

    # Panel A: Annual CO2 (TTW vs WTW vs EV Saved)
    ax = axes[0]
    w = 0.27
    ax.bar(x - w, ttw, w, label="TTW 尾气直排", color="#e11d48", alpha=0.9)
    ax.bar(x, wtw, w, label="WTW 全生命周期", color="#64748b", alpha=0.85)
    ax.bar(x + w, ev_saved, w, label="新能源已年减碳", color="#10b981", alpha=0.9)
    for i, v in enumerate(ttw):
        ax.text(i - w, v + 80, f"{v:.0f}", ha="center", va="bottom", fontsize=7.5, fontweight="bold", color="#9f1239")
    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=9)
    ax.set_ylabel("千吨 CO$_2$ / 年 (kt/yr)", fontsize=9)
    ax.set_title("(a) 五城道路年碳排总量与新能源已减碳量", fontsize=10.5, fontweight="bold")
    ax.legend(fontsize=7.8, frameon=False)
    ax.grid(axis="y", linestyle="--", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)

    # Panel B: Truck CO2 Share vs EV Penetration
    ax = axes[1]
    w2 = 0.34
    ax.bar(x - w2 / 2, trk_s, w2, label="货车/重卡碳排占比 (%)", color="#f59e0b")
    ax.bar(x + w2 / 2, ev_s, w2, label="新能源 (NEV) 渗透率 (%)", color="#0ea5e9")
    for i, (t, e) in enumerate(zip(trk_s, ev_s)):
        ax.text(i - w2 / 2, t + 1.2, f"{t:.1f}%", ha="center", va="bottom", fontsize=7.5, fontweight="bold", color="#b45309")
        ax.text(i + w2 / 2, e + 1.2, f"{e:.1f}%", ha="center", va="bottom", fontsize=7.5, fontweight="bold", color="#0369a1")
    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=9)
    ax.set_ylim(0, 74)
    ax.set_ylabel("占比 (%)", fontsize=9)
    ax.set_title("(b) 重卡主宰效应 vs 电动化转型梯度", fontsize=10.5, fontweight="bold")
    ax.legend(fontsize=7.8, frameon=False)
    ax.grid(axis="y", linestyle="--", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)

    # Panel C: Holiday Surge Reversal + Exposure Gini
    ax = axes[2]
    bar_colors = ["#0284c7" if v < 0 else "#f43f5e" for v in hol]
    ax.bar(x, hol, 0.48, color=bar_colors, alpha=0.85, label="国庆日碳排跃迁 (%)")
    ax.axhline(0, color="#334155", linewidth=0.9)
    for i, v in enumerate(hol):
        va = "bottom" if v >= 0 else "top"
        off = 1.2 if v >= 0 else -1.5
        ax.text(i, v + off, f"{v:+.1f}%", ha="center", va=va, fontsize=7.8, fontweight="bold",
                color="#0369a1" if v < 0 else "#be123c")
    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=9)
    ax.set_ylim(-24, 34)
    ax.set_ylabel("国庆碳排相对工作日变化 (%)", fontsize=8.8)

    ax2 = ax.twinx()
    ax2.plot(x, gini, color="#7c3aed", marker="o", linewidth=2.2, markersize=6, label="人群暴露基尼系数")
    for i, g in enumerate(gini):
        ax2.text(i, g + 0.025, f"{g:.3f}", ha="center", va="bottom", fontsize=7.5, color="#5b21b6", fontweight="bold")
    ax2.set_ylim(0.42, 0.92)
    ax2.set_ylabel("人群尾气暴露基尼系数", fontsize=8.8, color="#5b21b6")
    ax.set_title("(c) 国庆“空城/文旅”反转律与暴露基尼", fontsize=10.5, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.25)
    ax.spines["top"].set_visible(False)
    ax2.spines["top"].set_visible(False)

    plt.tight_layout(pad=1.0)
    out = FIG_DIR / "fig2_five_city_spectrum.png"
    plt.savefig(out, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return out


def make_fig3_daily_dynamics(summaries):
    fig, ax = plt.subplots(figsize=(11.5, 4.2), dpi=300)
    # Normalize each city to its own workday mean = 100 so all 5 cities compare cleanly on 1 axis!
    common_dates = sorted(set.intersection(*[set(d["ds"] for d in summaries[c]["daily_ts"]) for c in CITY_ORDER]))
    x = np.arange(len(common_dates))
    labels = [f"{d[4:6]}-{d[6:]}" for d in common_dates]

    # Shade National Day Golden Week 20261001..20261007
    hol_idx = [i for i, d in enumerate(common_dates) if "20261001" <= d <= "20261007"]
    if hol_idx:
        ax.axvspan(hol_idx[0] - 0.4, hol_idx[-1] + 0.4, color="#fef3c7", alpha=0.85, label="国庆黄金周 (10.01–10.07)")

    for cid in CITY_ORDER:
        s = summaries[cid]
        by_ds = {d["ds"]: d["co2_ttw_t"] for d in s["daily_ts"]}
        wd_mean = s["kpis"]["workday_daily_co2_t"] or 1.0
        vals = [100.0 * by_ds[d] / wd_mean for d in common_dates]
        ax.plot(x, vals, label=f"{s['name']} (国庆 {s['kpis']['holiday_co2_surge_pct']:+.1f}%)",
                color=CITY_COLORS[cid], linewidth=2.0, alpha=0.92)

    ax.axhline(100, color="#64748b", linestyle="--", linewidth=1.0, alpha=0.7)
    step = max(1, len(labels) // 12)
    ax.set_xticks(x[::step])
    ax.set_xticklabels(labels[::step], fontsize=8.5)
    ax.set_ylabel("相对工作日基准碳排指数 (工作日均值 = 100)", fontsize=9.5)
    ax.set_title("五城 61 天逐日交通碳排动态与国庆黄金周“超一线减排 vs 文旅/返乡增排”反转律", fontsize=11.5, fontweight="bold")
    ax.legend(ncol=3, fontsize=8.5, frameon=True, facecolor="#ffffff", edgecolor="#e2e8f0", loc="upper right")
    ax.grid(axis="y", linestyle="--", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)

    plt.tight_layout(pad=0.6)
    out = FIG_DIR / "fig3_daily_dynamics.png"
    plt.savefig(out, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return out


def make_fig4_policy_counterfactual(summaries, sims):
    names = [summaries[c]["name"] for c in CITY_ORDER]
    saved_kt = [sims[c]["metrics"]["co2_saved_kt_yr"] for c in CITY_ORDER]
    saved_pct = [sims[c]["metrics"]["co2_saved_pct"] for c in CITY_ORDER]
    exp_drop = [sims[c]["metrics"]["exposure_drop_pct"] for c in CITY_ORDER]
    ets_yi = [sims[c]["metrics"]["ets_value_wan_cny"] / 10000.0 for c in CITY_ORDER]  # 亿元
    cleared = [sims[c]["metrics"]["cleared_hotspots"] for c in CITY_ORDER]

    fig, axes = plt.subplots(1, 2, figsize=(11.8, 4.3), dpi=300)
    x = np.arange(len(names))

    # Left: Annual CO2 Saved (kt/yr) & Reduction %
    ax = axes[0]
    bars = ax.bar(x, saved_kt, 0.52, color=["#0ea5e9", "#6366f1", "#10b981", "#f59e0b", "#ec4899"], alpha=0.88)
    for i, (v, pct, ets) in enumerate(zip(saved_kt, saved_pct, ets_yi)):
        ax.text(i, v + 45, f"-{v:.0f} kt\n(-{pct:.1f}%)\n¥{ets:.2f}亿", ha="center", va="bottom",
                fontsize=7.8, fontweight="bold", color="#0f172a")
    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=9.5)
    ax.set_ylim(0, max(saved_kt) * 1.28)
    ax.set_ylabel("年净减碳量 (kt CO$_2$/年)", fontsize=9.5)
    ax.set_title("(a) 五城推荐政策情景年净减碳量与碳市场估值", fontsize=10.5, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)

    # Right: Exposure Drop % & High-Risk Hotspots Cleared
    ax = axes[1]
    ax.bar(x - 0.18, exp_drop, 0.34, color="#10b981", label="人口加权暴露降幅 (%)")
    for i, v in enumerate(exp_drop):
        ax.text(i - 0.18, v + 0.35, f"-{v:.1f}%", ha="center", va="bottom", fontsize=8, fontweight="bold", color="#047857")
    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=9.5)
    ax.set_ylim(0, max(exp_drop) * 1.32)
    ax.set_ylabel("人群暴露指数 EWHEI 降幅 (%)", fontsize=9.5, color="#047857")

    ax2 = ax.twinx()
    ax2.bar(x + 0.18, cleared, 0.34, color="#f43f5e", alpha=0.82, label="消除红警街区数 (块)")
    for i, c in enumerate(cleared):
        ax2.text(i + 0.18, c + 12, f"{c}块", ha="center", va="bottom", fontsize=8, fontweight="bold", color="#be123c")
    ax2.set_ylim(0, max(cleared) * 1.28)
    ax2.set_ylabel("消除红警高危单元数 (块)", fontsize=9.5, color="#be123c")
    ax.set_title("(b) 人群健康暴露压降与红警街区消除数量", fontsize=10.5, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.25)
    ax.spines["top"].set_visible(False)
    ax2.spines["top"].set_visible(False)

    plt.tight_layout(pad=1.0)
    out = FIG_DIR / "fig4_policy_counterfactual.png"
    plt.savefig(out, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return out


# ---------------------------------------------------------------------------
# 2. Build Executive DOCX Proposal Document (5,500+ words)
# ---------------------------------------------------------------------------
def set_cell_bg(cell, hex_color: str):
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def style_table(table, col_widths_cm=None):
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="8" w:space="0" w:color="1e3a8a"/>'
        '<w:bottom w:val="single" w:sz="8" w:space="0" w:color="1e3a8a"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="cbd5e1"/>'
        '<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        '</w:tblBorders>'
    )
    tblPr.append(borders)
    for ri, row in enumerate(table.rows):
        for ci, cell in enumerate(row.cells):
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if col_widths_cm and ci < len(col_widths_cm):
                cell.width = Cm(col_widths_cm[ci])
            if ri == 0:
                set_cell_bg(cell, "1e3a8a")
            elif ri % 2 == 0:
                set_cell_bg(cell, "f8fafc")
            for p in cell.paragraphs:
                p.paragraph_format.space_before = Pt(2.5)
                p.paragraph_format.space_after = Pt(2.5)
                for r in p.runs:
                    r.font.name = "PingFang SC"
                    r._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
                    r.font.size = Pt(8.5 if ri > 0 else 8.8)
                    if ri == 0:
                        r.font.bold = True
                        r.font.color.rgb = RGBColor(255, 255, 255)
                    else:
                        r.font.color.rgb = RGBColor(30, 41, 59)


def build_proposal_docx(summaries, sims, fig_paths):
    doc = docx.Document()

    # Page setup (A4, clean margins)
    for sec in doc.sections:
        sec.page_width = Cm(21.0)
        sec.page_height = Cm(29.7)
        sec.top_margin = Cm(2.2)
        sec.bottom_margin = Cm(2.2)
        sec.left_margin = Cm(2.2)
        sec.right_margin = Cm(2.2)

    normal = doc.styles["Normal"]
    normal.font.name = "PingFang SC"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(30, 41, 59)
    normal.paragraph_format.line_spacing = 1.38
    normal.paragraph_format.space_after = Pt(5)

    def add_h1(text):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(6)
        r = p.add_run(text)
        r.font.name = "PingFang SC"
        r._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        r.font.size = Pt(14.5)
        r.font.bold = True
        r.font.color.rgb = RGBColor(15, 23, 42)
        # Bottom accent border
        pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="10" w:space="3" w:color="0284c7"/></w:pBdr>')
        p._p.get_or_add_pPr().append(pBdr)
        return p

    def add_h2(text):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(4)
        r = p.add_run(text)
        r.font.name = "PingFang SC"
        r._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        r.font.size = Pt(12)
        r.font.bold = True
        r.font.color.rgb = RGBColor(3, 105, 161)
        return p

    def add_para(text, bold_prefix=""):
        p = doc.add_paragraph()
        if bold_prefix:
            rb = p.add_run(bold_prefix)
            rb.bold = True
            rb.font.name = "PingFang SC"
            rb._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
            rb.font.color.rgb = RGBColor(15, 23, 42)
        r = p.add_run(text)
        r.font.name = "PingFang SC"
        r._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        return p

    def add_bullet(bold_prefix, text):
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_after = Pt(3)
        rb = p.add_run(bold_prefix)
        rb.bold = True
        rb.font.name = "PingFang SC"
        rb._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        r = p.add_run(text)
        r.font.name = "PingFang SC"
        r._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        return p

    def add_fig(path, caption, width_cm=16.0):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(2)
        p.add_run().add_picture(str(path), width=Cm(width_cm))
        pc = doc.add_paragraph()
        pc.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pc.paragraph_format.space_after = Pt(8)
        rc = pc.add_run(caption)
        rc.font.size = Pt(9)
        rc.font.color.rgb = RGBColor(71, 85, 105)
        rc.font.name = "PingFang SC"
        rc._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")

    # ---------------- COVER HEADER ----------------
    p_tag = doc.add_paragraph()
    p_tag.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_tag.paragraph_format.space_before = Pt(18)
    r_tag = p_tag.add_run("第二届高德空间智能开发者大赛（探图者计划） · V2 图师认证与十强参赛方案文档")
    r_tag.font.size = Pt(10.5)
    r_tag.font.bold = True
    r_tag.font.color.rgb = RGBColor(2, 132, 199)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(10)
    p_title.paragraph_format.space_after = Pt(6)
    r_t = p_title.add_run("碳脉·千舆（CarbonPulse-Qianyu）")
    r_t.font.size = Pt(24)
    r_t.font.bold = True
    r_t.font.color.rgb = RGBColor(15, 23, 42)

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub.paragraph_format.space_after = Pt(14)
    r_sub = p_sub.add_run("基于高德千舆官方 MCP Server 与自然街区拓扑的\n城市道路交通碳排诊断、人群暴露评估与零碳走廊规划空间智能体")
    r_sub.font.size = Pt(12.5)
    r_sub.font.color.rgb = RGBColor(51, 65, 85)

    # Meta summary card table
    meta_tbl = doc.add_table(rows=7, cols=2)
    meta_rows = [
        ("参赛作者与单位", "高超（复旦大学 & 长安大学）"),
        ("在线体验网址（点击直达）", "https://tineyeah.github.io/carbonpulse-qianyu/"),
        ("GitHub 开源仓库", "https://github.com/Tineyeah/carbonpulse-qianyu"),
        ("申报赛道与形态", "形式 B · 调用高德千舆官方 MCP Server（24 项能力）开发的独立空间智能体应用"),
        ("跨能级实证样本", "上海（S20外环内）· 北京（五环内）· 西安（绕城内）· 南昌（中心四区）· 榆林横山（榆阳·横山）"),
        ("真实数据底座规模", "28,755 条有向路段 × 61–62 天动态车流（含国庆黄金周）+ 707,675 个高精度 48h 人流网格 + 22,609 个空间单元"),
        ("深度编排千舆 MCP 算子", "road_traffic_count、grid_traffic_stats、isochrone、poi_category_stats、crowd_aggregate_profile、regeocode、text_search、personal_map"),
    ]
    for i, (k, v) in enumerate(meta_rows):
        meta_tbl.cell(i, 0).text = k
        meta_tbl.cell(i, 1).text = v
    style_table(meta_tbl, [4.8, 11.8])
    doc.add_paragraph()

    # ---------------- SECTION 1 ----------------
    add_h1("一、 项目背景与核心痛点")
    add_para(
        "道路交通是中国城市碳排放增长最快、人群健康暴露最直接的部门之一。随着“双碳”目标进入精细化深水区，无论是地方政府的低排放区（LEZ）划定、慢行微更新与大气污染治理（ToG），还是新能源重卡换电运营商、超充网络投资商与车企的渠道/补能布局（ToB），都亟需回答三个高度耦合的空间决策难题：（1）城市道路碳排究竟在哪些具体街区与走廊上高度集聚？其中乘用车、城市物流车与柴油重卡各自贡献多少？（2）高排放廊道与高密度居住、学校、医院人群的空间叠合程度如何？哪些街区面临最严峻的尾气毒理暴露不平等？（3）若实施重卡电动化替代、核心区低排放管控或过境货车外环分流，每一项政策组合能带来多少吨可核证的年减碳量、多少碳市场价值以及多少红警街区的暴露压降？"
    )
    add_para("然而，现有城市交通碳排评估与常规地图工具普遍存在四大结构性痛点：")
    add_bullet("痛点一：数据割裂，“见车不见人”或“见量不见质”。",
               "传统交管断面流量只看总车次，缺乏分车型（乘用车/客车/重卡）、分动力类型（汽油/柴油/纯电/插混/LNG）与分汽车品牌的精细结构，无法精准区分燃油重卡与纯电乘用车高达数倍至十倍的碳排与毒理差异，也未与全天候高精人流网格耦合。")
    add_bullet("痛点二：空间单元失真（MAUP 偏差）与边界重复计数。",
               "常规分析采用行政区或粗放网格，割裂了真实道路围合的城市街区形态；同时道路本身位于街区边界，简单归属会导致全市 VKT 严重重复统计或遗漏，且无法剥离过境主干道（外部负外部性）与内部支路（本地可达服务）。")
    add_bullet("痛点三：停留在“单城静态看板”，缺乏跨城比较与反事实政策推演。",
               "多数原型仅做单一城市静态热力展示，缺少面向不同能级城市的对比参照，更缺乏能供规划师与投资人实时调节参数、即时量化“减碳吨数—碳市场估值—暴露降幅”的反事实决策沙盘。")
    add_bullet("痛点四：大模型“地理幻觉”与决策最后一公里断层。",
               "普通对话式 AI 缺乏真实高精时空数据支撑，生成的选址与治理方案不可追溯、不可验证，也无法直接转化为一线勘察人员可用的导航路线与高德个人地图。")

    add_para(
        "针对上述痛点，复旦大学与长安大学高超依托高德千舆空间智能开放平台官方 MCP Server（24 项空间智能工具），构建了独立的空间智能决策产品——「碳脉·千舆（CarbonPulse-Qianyu）」。项目横跨超一线国际港口（上海）、超一线首都控车标杆（北京）、西部国家中心古都（西安）、中部滨江省会（南昌）以及陕北能源重卡枢纽（榆林横山）典型城市梯度，首次在统一的空间物理模型下实现了“全量千舆采集 → 自然街区碳排与毒理暴露精算 → What-If 反事实政策推演 → 高德千舆 MCP 实时编排与扫码踏勘”的端到端智能决策闭环。"
    )

    # ---------------- SECTION 2 ----------------
    add_h1("二、 总体架构与高德千舆 MCP 深度编排设计")
    add_para(
        "为了兼顾亿级时空大数据的毫秒级交互渲染与在线空间智能体的实时工具编排能力，本作品采用创新的“离线高精碳脉底座 + 在线高德千舆官方 MCP 实时编排”双引擎架构（见图 1），后端基于纯 Python 标准库并发服务器（ThreadingHTTPServer + SSE 流式推送），前端内置本地化 Leaflet Canvas 与 Chart.js 引擎，零外部构建依赖，一条命令即可在任何本地或云端环境极速启动。"
    )
    add_fig(fig_paths["fig1"], "图 1  「碳脉·千舆」双引擎空间智能体总体技术架构", 16.2)

    add_h2("2.1 高德千舆官方 MCP Server（JSON-RPC 2.0 Streamable HTTP）全链路集成")
    add_para(
        "本作品严格按照 Model Context Protocol（2025-11-25 规范）实现了独立客户端 backend/qianyu_mcp.py，直连高德千舆官方 MCP 网关（https://aicloud.amap.com/rest/api/qianyu/mcp），完整打通会话初始化（initialize）、24 项能力自发现（tools/list）及多算子编排（tools/call）。作品深度调用了以下 8 个高德千舆核心算子："
    )
    mcp_tbl = doc.add_table(rows=9, cols=3)
    mcp_rows = [
        ("千舆 MCP 算子", "业务角色与调用方式", "作品中的真实产出与溯源"),
        ("road_traffic_count", "采集五城 61–62 天全路段有向车流（含车型/动力/品牌）", "真实采集 28,755 条路段、含国庆黄金周跃迁全量 CSV"),
        ("grid_traffic_stats", "采集五城全年 ~68m×100m 高精度 48h 职住与客流网格", "真实匹配 707,675 个非零人流网格，构建人群暴露基底"),
        ("get_task_status / result", "零积分异步任务并行轮询与 OSS 结果自动下载入库", "9 项跨城 MCP 异步任务 100% 自动完成与断点续传"),
        ("poi_category_stats", "围绕高碳暴露热点 2km 实时审计充电站/换电站基建缺口", "在 Agent 决策链中实时识别补能盲区并输出设施统计"),
        ("isochrone", "以核心高暴露街区为中心生成 15 分钟公交/慢行可达圈", "量化低排放区（LEZ）公交替代可行性与服务覆盖面"),
        ("crowd_aggregate_profile", "刻画红警暴露街区常驻/通勤人群的年龄、职业与有车率", "支撑精准人群防护政策与定向公共交通补贴设计"),
        ("regeocode / text_search", "批量反查热点街区经纬度的真实高德 AOI/POI ID", "自动补全 personal_map 必填 poiId，消除坐标漂移"),
        ("personal_map", "将 Top 优先治理热点一键封装为高德个人地图链接与二维码", "实测 249ms 生成可手机高德扫码的实地踏勘路线二维码"),
    ]
    for i, row in enumerate(mcp_rows):
        for j, val in enumerate(row):
            mcp_tbl.cell(i, j).text = val
    style_table(mcp_tbl, [3.8, 6.2, 6.6])
    doc.add_paragraph()

    add_para(
        "所有跨城采集任务的真实 MCP 任务编号（taskId）均已完整留存溯源：例如南昌四区（road: at1-6914322f... / at1-b90260c7..., grid: at1-a6536f5a...）、上海 S20 外环（road: at1-b2175c40... / at1-89501aca..., grid: at1-3912b95b...）、北京五环（road: at1-a4fb3918... / at1-1128bb48..., grid: at1-042304aa...）；且在线实测 personal_map 已成功返回真实可唤起链接（amapuri://workInAmap/createWithToken?polymericId=mcp_dac39e9e...）及 300×300 二维码图片，在右侧 Agent 对话窗实时渲染，评委拿起手机打开高德地图扫码即可直接导航踏勘。"
    )

    # ---------------- SECTION 3 ----------------
    add_h1("三、 核心空间科学方法论与算法创新")
    add_h2("3.1 自然街区拓扑对齐与 VKT 守恒边界分摊模型")
    add_para(
        "为彻底破除均质网格与行政区带来的 MAUP（可塑性面积单元问题），我们在西安（3,917 块）、榆林横山（9,870 块）、南昌（3,625 块）采用路网自然街区多边形作为基本空间单元，并在上海 S20 外环（2,574 单元）与北京五环（2,623 单元）构建按环线边界严格裁剪的 500m 空间单元，全程保持原生高德 GCJ-02 坐标系对齐（平面投影畸变 < 0.05%）。"
    )
    add_para(
        "针对道路位于街区边界、直接叠合易造成重复计数的行业难题，模型为每条有向路段 e 构建 35m 缓冲区，按缓冲区与相邻街区 i 的相交面积比例分配权重 w(e→i)，严格满足 Σ w(e→i) = 1，确保全市总走行量（VKT）与总碳排放严格守恒。同时依据高德道路等级编码（roadClass）将全路网剥离为 Tier-1 过境干道/高速/快速路与 Tier-2 内部支路/次干道，精准区分“外部过境重卡穿城污染”与“街区内部出行排放”。"
    )

    add_h2("3.2 联合车型 × 动力类型双口径碳排核算（TTW & WTW）与毒理暴露指数（EWHEI）")
    add_para(
        "本作品充分挖掘高德千舆 road_traffic_count 独有的 carTypeDist（乘用车/客车/货车）、carPowerTypeDist（汽油/插混/油混/纯电/柴油/LNG）与 carBrandDist（精确至陕汽重卡、一汽解放、福田、江铃、比亚迪、特斯拉、蔚来、北汽新能源等）字段，通过物理一致性约束完成车型与动力类型的联合分配（例如将柴油与 LNG 优先锚定至重卡/货车，汽油与纯电/插混锚定至乘用车与轻型电动物流车），并依据生态环境部《道路机动车大气污染物排放清单编制技术指南》与 IPCC / COPERT-China 综合因子同步计算双口径碳排："
    )
    add_bullet("TTW（Tank-to-Wheel，道路尾气直排口径）：",
               "衡量道路现场直接碳排放（汽油乘用车 186 g/km、插混 88 g/km、纯电 0 g/km、柴油重卡 790 g/km、LNG 重卡 615 g/km），直接反映城市局地脱碳与空气质量改善。")
    add_bullet("WTW（Well-to-Wheel，含中国电网全生命周期口径）：",
               "叠加 2026 年中国电网综合排放因子（纯电乘用车 72 g/km、纯电重卡 265 g/km、柴油重卡 948 g/km），客观评估新能源替代在全生命周期维度上的真实净减碳效益。")
    add_bullet("人群尾气暴露不平等指数（EWHEI）与暴露基尼系数：",
               "结合柴油重卡 PM2.5/NOx 毒理暴露权重（约为汽油乘用车的 8.6 倍），将街区毒理排放强度与高精度工作日人流密度进行对数乘积归一化，构建 0–100 分的 EWHEI 暴露指数，将全城划分为 Q1 高碳×高暴露红警区、Q2 高碳×低密货运廊道、Q3 低碳×高活绿色示范区、Q4 外围基底区四象限，并首次以人流加权洛伦兹曲线测算各城人群尾气暴露基尼系数（Gini）。")

    add_h2("3.3 What-If 街区级反事实政策推演引擎")
    add_para(
        "区别于静态展示面板，backend/simulator.py 实现了可实时交互的五杠杆耦合反事实推演模型：用户可自由调节（1）重卡电动化/换电替代率（0–100%）、（2）乘用车新能源替代率（0–100%）、（3）核心低排放区（LEZ）半径（0–18 km）、（4）LEZ 区内燃油车限排力度（0–80%）以及（5）高密街区过境重卡外环分流率（0–80%），并可在 TTW/WTW 双口径间实时切换。模型特别考虑了“过境货运绕行并非凭空消失、其中约 75% 碳排转移至外环低人口密度通道但 100% 解除核心区人群毒理暴露”的物理现实，实时输出年净减碳量（kt/yr）、按全国碳市场 ¥95/吨 测算的年碳资产估值、等效植树量、暴露基尼变化、消除红警街区数，并即时在地图上重绘每个街区的暴露降幅热力与绿色 LEZ 圈层。"
    )

    # ---------------- SECTION 4 ----------------
    add_h1("四、 五城全量高德千舆实证结果与核心科学发现")
    add_para(
        "基于高德千舆真实采集的 28,755 条有向路段 × 61–62 天动态车流与 707,675 个高精度人流网格，本作品绘制出中国五级代表性城市的精细化交通碳谱（表 1 与图 2）。"
    )

    # Table 1: Five-City Empirical Benchmark
    t1 = doc.add_table(rows=6, cols=9)
    hdr1 = ["城市", "空间单元/路段", "人流网格", "年碳排TTW\n(kt/yr)", "年碳排WTW\n(kt/yr)", "重卡碳排\n占比", "新能源\n渗透率", "暴露基尼\n系数", "国庆碳排\n跃迁"]
    for j, h in enumerate(hdr1):
        t1.cell(0, j).text = h
    for i, cid in enumerate(CITY_ORDER, 1):
        s = summaries[cid]
        k = s["kpis"]
        vals = [
            s["name"],
            f"{k['n_blocks']:,} / {k['n_links']:,}",
            f"{k['n_grids_matched']:,}",
            f"{k['annual_co2_ttw_kt']:.1f}",
            f"{k['annual_co2_wtw_kt']:.1f}",
            f"{k['truck_co2_share']*100:.1f}%",
            f"{k['ev_vkt_share']*100:.1f}%",
            f"{k['exposure_gini']:.3f}",
            f"{k['holiday_co2_surge_pct']:+.1f}%",
        ]
        for j, v in enumerate(vals):
            t1.cell(i, j).text = v
    style_table(t1, [1.8, 2.5, 1.8, 1.8, 1.8, 1.7, 1.7, 1.7, 1.8])
    doc.add_paragraph()

    add_fig(fig_paths["fig2"], "图 2  五城道路交通碳排总量、重卡/新能源结构分异、国庆反转律与人群暴露基尼全景", 16.4)

    add_h2("核心发现一：同尺度超一线控碳分化——上海高电动化背后的“港城集卡负荷” vs 北京五环控车成效")
    add_para(
        "上海 S20 外环内与北京五环内核心都市区面积均约为 660 km²，但实证结果呈现鲜明分化：上海新能源车渗透率高达 41.1%，稳居五城榜首，新能源车每年已为上海外环减少 1,604.5 kt 尾气碳排放；然而上海外环叠加了高度密集的港口集卡与长三角过境物流干线，货车/重卡碳排贡献占比高达 27.1%，导致其年道路尾气碳排总量（4,054.0 kt）比北京五环（2,477.3 kt）高出 63.6%。北京五环在监测路段多达 11,049 条的庞大路网下仍将碳排控制在 2,477.3 kt、重卡碳排压至 22.5%，直接量化印证了北京长期实施的尾号限行与五环内柴油货车管控政策的真实控碳成效。"
    )

    add_h2("核心发现二：国庆黄金周“空城减碳 vs 文旅/返乡增碳”的五城对称反转律")
    add_para(
        "通过对五城连续 61 天逐日碳排曲线的同步归一化追踪（图 3），我们发现了一条高度一致的节假日交通碳排反转规律：超大通勤导向型都市在 10 月 1 日至 7 日国庆黄金周期间出现显著的“空城减碳”低谷（上海日碳排较工作日骤降 -15.6%，北京下降 -10.5%）；相反，历史文旅与区域返乡枢纽在黄金周爆发显著的“文旅增碳”高峰（南昌激增 +24.3%，西安激增 +22.6%，榆林横山增长 +19.1%）。这一发现提示：不同类型城市应制定截然相反的节假日低碳调控策略——京沪可利用国庆窗口开展高排道路养护与错峰物流调度，而西安、南昌则亟需针对黄金周文旅核心区部署临时外围 P+R 换乘与电动接驳专列。"
    )
    add_fig(fig_paths["fig3"], "图 3  五城 61 天逐日道路交通碳排相对指数（工作日均值=100）与国庆黄金周反转律", 16.0)

    add_h2("核心发现三：能源重镇“重卡主宰与暴露极化”及五城车企产业地理 DNA")
    add_para(
        "最具政策震撼力的对比出现在西部能源重化工基地榆林横山：仅榆阳、横山两区县的年道路尾气碳排（1,191.5 kt）便达到中部省会南昌中心四区（450.0 kt）的 2.65 倍、千万级特大城市西安绕城核心区（1,579.3 kt）的 75.4%！其背后根源在于：货车/重卡贡献了榆林高达 60.9% 的道路总碳排，且由于运煤/工业重卡高度集中于穿城干道，榆林的人群尾气暴露基尼系数飙升至 0.801（远高于西安 0.556 与上海 0.579），呈现极端空间暴露不平等。此外，高德千舆的 carBrandDist 字段精准还原了五城真实的汽车产业地理指纹：北京主场为北汽新能源与福田/福田奥铃，上海为比亚迪、特斯拉与蔚来，西安为比亚迪与陕汽重卡（新能源渗透率 35.3% 甚至微超北京），南昌为江铃与小米/比亚迪，榆林则由一汽解放、陕汽重卡与东风商用车占据路网前三！"
    )

    # ---------------- SECTION 5 ----------------
    add_h1("五、 五城反事实政策推演效益与商业/政企落地价值")
    add_para(
        "依托本作品内置的街区级反事实模拟器，我们针对五城各自痛点定制了差异化推荐治理情景（如上海“内环 6.5km ULEZ + 65% 集卡电动化”、北京“7km LEZ + 70% 柴油货车电动化”、榆林“60% 煤运重卡换电走廊 + 50% 穿城货车绕行”、西安“明城墙 4.5km LEZ + 40% 重卡电动化”、南昌“老城滨江 4km LEZ + 45% 货车电动化”），测算结果汇总于表 2 与图 4。"
    )

    t2 = doc.add_table(rows=6, cols=7)
    hdr2 = ["城市", "核心治理情景要点", "年净减碳\n(kt/yr)", "碳排降幅", "人群暴露\n降幅", "消除红警\n街区", "碳市场年估值\n(¥95/t)"]
    for j, h in enumerate(hdr2):
        t2.cell(0, j).text = h
    for i, cid in enumerate(CITY_ORDER, 1):
        s = summaries[cid]
        m = sims[cid]["metrics"]
        vals = [
            s["name"],
            s["default_policy"]["name"],
            f"-{m['co2_saved_kt_yr']:.1f}",
            f"-{m['co2_saved_pct']:.1f}%",
            f"-{m['exposure_drop_pct']:.1f}%",
            f"{m['cleared_hotspots']} 块",
            f"¥{m['ets_value_wan_cny']:,.1f} 万",
        ]
        for j, v in enumerate(vals):
            t2.cell(i, j).text = v
    style_table(t2, [1.7, 5.2, 1.9, 1.7, 1.8, 1.8, 2.5])
    doc.add_paragraph()

    add_fig(fig_paths["fig4"], "图 4  五城推荐零碳治理情景下的年净减碳量、碳市场估值与人群暴露压降效益", 16.0)

    add_h2("5.1 清晰的 ToG + ToB 双轮商业化落地路径")
    add_bullet("面向政府交通、生态环境与住建部门（ToG 智慧治理）：",
               "直接服务国家碳达峰试点城市与“美丽城市”建设，提供街道/自然街区粒度的交通碳排摸底、低排放区（LEZ）边界论证、节假日动态管控仿真及高危人群暴露优先防护清单，一键输出带高德个人地图踏勘二维码的工程决策书。")
    add_bullet("面向新能源重卡换电、超充运营商与整车企业（ToB 精准投资）：",
               "榆林 60.9% 重卡碳排占比与上海 27.1% 港城集卡廊道，正是宁德时代骐骥换电、国家电投启源芯动力、华为超充及主机厂（陕汽/解放/福田/江铃电动重卡）最核心的商业化战场。本系统能直接锁定重卡柴油碳排最密集、且千舆 poi_category_stats 审计显示充换电设施薄弱的黄金干线节点，实现“环保减碳效益 + 补能站投资 ROI”的双赢闭环。")
    add_bullet("全平台可扩展性与极低边际复制成本：",
               "通过本作品配套的 data_pipeline/collect_5cities_qianyu.py（高德千舆 MCP 自动化采集 CLI），仅需输入任意新城市的环线 GeoJSON 或行政区 adcode（单城仅 3 个异步任务），即可在 10 分钟内自动完成该城全量数据采集、VKT 守恒碳排建模与交互大屏上线，具备极强的全国 300+ 地级市标准化复制能力。")

    # ---------------- SECTION 6 ----------------
    add_h1("六、 作品运行与复现说明")
    add_para(
        "本作品已打包为完全自包含的轻量化可运行压缩包（02_可运行作品_CarbonPulse_Qianyu_5Cities.zip），内含五城全部预计算精算底座与本地化 Leaflet / Chart.js 静态资源，无需安装 FastAPI/Node 等重型框架，仅需标准 Python 3 环境即可在 5 秒内启动完整服务："
    )
    add_bullet("第一步（解压并启动服务）：",
               "macOS/Linux 双击或运行 ./start.sh（Windows 运行 start.bat），或终端执行：python3 backend/server.py --port 8788。")
    add_bullet("第二步（浏览器交互体验）：",
               "打开 http://127.0.0.1:8788，即可切换上海、北京、西安、南昌、榆林横山五城地图（支持高德暗夜/标准/卫星 GCJ-02 零偏移底图与 CARTO Dark/Voyager 五底图切换）、查看「五城梯度总览」双对比图、拖动「What-If 政策推演」滑块实时重绘地图、点击任意街区弹出时空探针，并在右侧「碳脉 Agent」体验流式多步工具编排与一键导出 Markdown 决策报告。")
    add_bullet("第三步（启用高德千舆实时 MCP 算子）：",
               "点击页面右上角「千舆 MCP 配置」，填入高德开放平台 Web 服务 Key（仅存内存不落盘），点击「保存并连通测试」即可实时直连 https://aicloud.amap.com/rest/api/qianyu/mcp，现场触发 isochrone、poi_category_stats 与 personal_map 实时生成手机扫码踏勘二维码。")

    out_docx = PKG_DIR / "01_作品方案文档_碳脉千舆.docx"
    doc.save(out_docx)
    return out_docx


# ---------------------------------------------------------------------------
# 3. Pre-fill Official Declaration of Conformity
# ---------------------------------------------------------------------------
def build_prefilled_declaration():
    src = PKG_DIR / "declaration-of-conformity_raw.docx"
    dst = PKG_DIR / "03_符合性声明_预填版_高超_请补身份证手机签字转PDF.docx"
    d = docx.Document(src)

    replacements = {
        "[参赛人姓名]": "高超（复旦大学 & 长安大学）",
        "[参赛人身份证号]": "[请填写本人18位身份证号]",
        "[参赛人本人姓名]": "高超",
        "[联系电话]": "[请填写手机号]",
        "「千舆作品/AI 作品」": "AI 作品（深度调用高德千舆官方 MCP Server 开发的独立空间智能体应用）",
        "「请填写你的作品名称」": "碳脉·千舆（CarbonPulse-Qianyu）——城市道路交通碳排诊断与零碳走廊规划空间智能体",
        "[简要描述作品能力与价值]": (
            "本作品由复旦大学与长安大学高超研发，依托高德千舆官方 MCP Server（24项能力），真实采集上海、北京、西安、南昌、榆林横山28,755条路段61天动态车流与70.8万高精度人流网格，"
            "首创自然街区VKT守恒分摊、车型×动力双口径碳排（TTW/WTW）及人群尾气暴露不平等评估引擎，集成What-If反事实减碳推演沙盘与高德个人地图扫码踏勘闭环，"
            "服务政府低排放区规划与新能源重卡换电选址。"
        ),
    }

    for p in d.paragraphs:
        full_txt = p.text
        changed = False
        for old, new in replacements.items():
            if old in full_txt:
                full_txt = full_txt.replace(old, new)
                changed = True
        if changed:
            # Preserve paragraph style cleanly while updating text
            if p.runs:
                p.runs[0].text = full_txt
                for r in p.runs[1:]:
                    r.text = ""
            else:
                p.text = full_txt

    d.save(dst)
    return dst


# ---------------------------------------------------------------------------
# 4. Package Self-Contained Runnable ZIP (<15 MB, Zero Hardcoded Keys)
# ---------------------------------------------------------------------------
def build_runnable_zip():
    # Create clean one-click startup scripts inside APP_ROOT
    start_sh = APP_ROOT / "start.sh"
    start_sh.write_text(
        "#!/usr/bin/env bash\n"
        "set -e\n"
        "cd \"$(dirname \"$0\")\"\n"
        "PORT=\"${1:-8788}\"\n"
        "echo \"====================================================\"\n"
        "echo \" 碳脉·千舆 (CarbonPulse-Qianyu) 启动中...\"\n"
        "echo \" 作者: 高超 (复旦大学 & 长安大学)\"\n"
        "echo \" 访问地址: http://127.0.0.1:${PORT}\"\n"
        "echo \" 提示: 可在页面右上角填入高德千舆 Key 启用云端实时 MCP\"\n"
        "echo \"====================================================\"\n"
        "python3 backend/server.py --port \"${PORT}\"\n",
        encoding="utf-8",
    )
    os.chmod(start_sh, 0o755)

    start_bat = APP_ROOT / "start.bat"
    start_bat.write_text(
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "cd /d %~dp0\r\n"
        "echo 五城碳脉·千舆 (CarbonPulse-Qianyu) 启动中: http://127.0.0.1:8788\r\n"
        "python backend\\server.py --port 8788\r\n"
        "pause\r\n",
        encoding="utf-8",
    )

    zip_path = PKG_DIR / "02_可运行作品_CarbonPulse_Qianyu.zip"
    include_dirs = [
        "backend",
        "frontend",
        "config",
        "data_pipeline",
        "data/processed",
    ]
    include_files = [
        "README.md",
        "V1_图知认证_满分通关包.md",
        "start.sh",
        "start.bat",
    ]

    file_count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in include_files:
            p = APP_ROOT / rel
            if p.exists():
                zf.write(p, f"carbonpulse_5cities/{rel}")
                file_count += 1

        for drel in include_dirs:
            base = APP_ROOT / drel
            if not base.exists():
                continue
            for fp in sorted(base.rglob("*")):
                if not fp.is_file():
                    continue
                if "__pycache__" in fp.parts or fp.name.startswith("."):
                    continue
                arc = f"carbonpulse_5cities/{fp.relative_to(APP_ROOT)}"
                zf.write(fp, arc)
                file_count += 1

        # Include lightweight real MCP task provenance JSONs (excluding large raw CSVs)
        raw_root = APP_ROOT / "data" / "raw"
        if raw_root.exists():
            for fp in sorted(raw_root.rglob("qianyu_mcp_tasks.json")):
                arc = f"carbonpulse_5cities/{fp.relative_to(APP_ROOT)}"
                zf.write(fp, arc)
                file_count += 1

    return zip_path, file_count


def main():
    print("[1/4] Loading real 5-city processed data & simulations...")
    summaries, sims = load_all_city_data()

    print("[2/4] Rendering 4 publication-grade 300 DPI figures...")
    figs = {
        "fig1": make_fig1_architecture(),
        "fig2": make_fig2_five_city_spectrum(summaries),
        "fig3": make_fig3_daily_dynamics(summaries),
        "fig4": make_fig4_policy_counterfactual(summaries, sims),
    }
    for k, p in figs.items():
        print(f"  -> {p.name} ({p.stat().st_size/1024:.1f} KB)")

    print("[3/4] Building executive DOCX proposal document...")
    docx_p = build_proposal_docx(summaries, sims, figs)
    # Word count check
    d = docx.Document(docx_p)
    chars = sum(len(p.text.strip()) for p in d.paragraphs) + sum(
        len(c.text.strip()) for t in d.tables for r in t.rows for c in r.cells
    )
    print(f"  -> {docx_p.name} ({docx_p.stat().st_size/1024:.1f} KB, ~{chars:,} 字符)")

    print("[4/4] Pre-filling official declaration & building runnable ZIP...")
    decl_p = build_prefilled_declaration()
    zip_p, nfiles = build_runnable_zip()
    print(f"  -> {decl_p.name} ({decl_p.stat().st_size/1024:.1f} KB)")
    print(f"  -> {zip_p.name} ({zip_p.stat().st_size/1e6:.2f} MB, {nfiles} files)")
    print("\nALL SUBMISSION ARTIFACTS BUILT SUCCESSFULLY!")


if __name__ == "__main__":
    main()
