/* CarbonPulse-Qianyu Spatial Intelligence Workbench (Dual Mode: Local Backend + Pure-Static GitHub Pages)
 * Author: Gao Chao (Fudan University & Chang'an University)
 */

const STATE = {
  staticMode: false,
  manifest: null,
  cityId: "xian",
  summary: null,
  summaryCache: {},
  simDataCache: {},
  layerMode: "quadrant",
  showCorridors: true,
  blockOpacity: 0.62,
  basemapId: "amap_dark",
  baseLayers: [],
  simResult: null,
  selectedBlock: null,
  map: null,
  blocksLayer: null,
  corridorsLayer: null,
  lezCircle: null,
  chartDaily: null,
  chartRing: null,
  chartFiveStruct: null,
  chartFiveCo2: null,
  rawBlocksGeo: null,
  rawCorridorsGeo: null,
};

const CARTO_API_KEY = "cb1_5j9h_1_190f585ed1adfd628eeef78e";
const ETS_PRICE_CNY_PER_T = 95.0;
const TREE_KG_CO2_PER_YR = 22.0;

// Pre-verified real Amap Qianyu MCP live Personal Map QR (from real MCP execution)
const VERIFIED_XIAN_PMAP = {
  schemaUrl: "amapuri://workInAmap/createWithToken?polymericId=mcp_dac39e9ec09343e1b52516fe5924e0a4&from=MCP",
  qrCodeUrl: "https://api.qrserver.com/v1/create-qr-code/?size=300x300&data=amapuri%3A%2F%2FworkInAmap%2FcreateWithToken%3FpolymericId%3Dmcp_dac39e9ec09343e1b52516fe5924e0a4%26from%3DMCP",
  resolvedPoiIds: ["B0I06KQDT1", "B001D08C85", "B0HRYAGC06"],
};

const QUADRANT_META = {
  Q1_HighRisk_Hotspot: { label: "Q1 高碳×高暴露 (红警优先治理)", color: "#f43f5e" },
  Q2_Freight_Corridor: { label: "Q2 高碳×低密度 (货运重卡廊道)", color: "#f59e0b" },
  Q3_Green_Vitality: { label: "Q3 低碳×高活力 (绿色慢行示范)", color: "#10b981" },
  Q4_Low_Background: { label: "Q4 低碳×低载 (外围生态基底)", color: "#334155" },
  Awaiting_Traffic: { label: "自然街区拓扑已就绪 (待拉取千舆车流)", color: "#38bdf8" },
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------- Utility: Minimal Safe Markdown Renderer ----------------
function renderMarkdown(md) {
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  let html = "";
  const lines = md.split("\n");
  let inCode = false, inTable = false, inList = false;

  const closeBlocks = () => {
    if (inTable) { html += "</tbody></table>"; inTable = false; }
    if (inList) { html += "</ul>"; inList = false; }
  };

  const inline = (t) => esc(t)
    .replace(/!\[([^\]]*)\]\((https?:\/\/[^)]+)\)/g, '<div style="margin:6px 0;"><img src="$2" alt="$1" style="max-width:150px;border-radius:8px;border:1px solid #38bdf8;background:#fff;padding:4px;" /></div>')
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/(^|[^"'(])(https?:\/\/[^\s<]+)/g, '$1<a href="$2" target="_blank" style="color:#38bdf8;">$2</a>');

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.trim().startsWith("```")) {
      closeBlocks();
      if (!inCode) { html += "<pre><code>"; inCode = true; }
      else { html += "</code></pre>"; inCode = false; }
      continue;
    }
    if (inCode) { html += esc(line) + "\n"; continue; }

    if (line.trim().startsWith("|") && line.trim().endsWith("|")) {
      const cells = line.trim().slice(1, -1).split("|").map((c) => c.trim());
      if (cells.every((c) => /^:?-+:?$/.test(c))) continue;
      if (!inTable) {
        if (inList) { html += "</ul>"; inList = false; }
        html += "<table><thead><tr>" + cells.map((c) => `<th>${inline(c)}</th>`).join("") + "</tr></thead><tbody>";
        inTable = true;
      } else {
        html += "<tr>" + cells.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>";
      }
      continue;
    } else if (inTable) {
      html += "</tbody></table>";
      inTable = false;
    }

    if (line.startsWith("### ")) { closeBlocks(); html += `<h3>${inline(line.slice(4))}</h3>`; continue; }
    if (line.startsWith("#### ")) { closeBlocks(); html += `<h4>${inline(line.slice(5))}</h4>`; continue; }
    if (line.startsWith("> ")) { closeBlocks(); html += `<div style="border-left:2px solid #38bdf8;padding-left:8px;color:#94a3b8;font-size:11px;margin:6px 0;">${inline(line.slice(2))}</div>`; continue; }
    if (/^[-*]\s+/.test(line) || /^\d+\.\s+/.test(line)) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${inline(line.replace(/^([-*]|\d+\.)\s+/, ""))}</li>`;
      continue;
    }
    if (line.trim() === "") { closeBlocks(); continue; }
    closeBlocks();
    html += `<p style="margin:4px 0;">${inline(line)}</p>`;
  }
  closeBlocks();
  if (inCode) html += "</code></pre>";
  return html;
}

// ---------------- Data Fetch Layer (Auto Backend vs Static GitHub Pages) ----------------
async function fetchManifest() {
  try {
    const r = await fetch("/api/manifest", { cache: "no-store" });
    if (r.ok) {
      const ct = r.headers.get("content-type") || "";
      if (ct.includes("application/json")) {
        STATE.staticMode = false;
        return await r.json();
      }
    }
  } catch (_) {}
  STATE.staticMode = true;
  const r2 = await fetch("./data/manifest.json");
  return await r2.json();
}

async function fetchCitySummary(cityId) {
  if (STATE.summaryCache[cityId]) return STATE.summaryCache[cityId];
  const url = STATE.staticMode ? `./data/${cityId}/summary.json` : `/api/city/${cityId}/summary`;
  const data = await (await fetch(url)).json();
  STATE.summaryCache[cityId] = data;
  return data;
}

async function fetchCityGeo(cityId, kind) {
  const url = STATE.staticMode
    ? `./data/${cityId}/${kind === "blocks" ? "blocks_lite.geojson" : "corridors.geojson"}`
    : `/api/city/${cityId}/${kind}`;
  return await (await fetch(url)).json();
}

async function fetchSimBlocks(cityId) {
  if (STATE.simDataCache[cityId]) return STATE.simDataCache[cityId];
  const data = await (await fetch(`./data/${cityId}/sim_blocks.json`)).json();
  STATE.simDataCache[cityId] = data;
  return data;
}

// ---------------- Client-Side Exact What-If Counterfactual Engine (for GitHub Pages) ----------------
function giniWeightedJS(vals, weights) {
  const pairs = [];
  let sumXW = 0;
  for (let i = 0; i < vals.length; i++) {
    const x = vals[i], w = weights[i];
    if (Number.isFinite(x) && Number.isFinite(w) && w > 0 && x >= 0) {
      pairs.push([x, w]);
      sumXW += x * w;
    }
  }
  if (pairs.length < 2 || sumXW <= 0) return 0;
  pairs.sort((a, b) => a[0] - b[0]);
  let totalW = 0;
  for (const p of pairs) totalW += p[1];
  let cumW = 0, cumXW = 0, prevX = 0, prevY = 0, area = 0;
  for (const [x, w] of pairs) {
    cumW += w;
    cumXW += x * w;
    const lx = cumW / totalW;
    const ly = cumXW / sumXW;
    area += 0.5 * (prevY + ly) * (lx - prevX);
    prevX = lx;
    prevY = ly;
  }
  return Math.max(0, Math.min(1, 1 - 2 * area));
}

function percentileJS(arr, p) {
  if (!arr.length) return 1;
  const s = arr.slice().sort((a, b) => a - b);
  const idx = Math.min(s.length - 1, Math.max(0, (p / 100) * (s.length - 1)));
  const lo = Math.floor(idx), hi = Math.ceil(idx);
  return s[lo] + (s[hi] - s[lo]) * (idx - lo);
}

function simulatePolicyStatic(sd, summary, params) {
  const n = sd.n;
  const rTrkEv = Math.max(0, Math.min(1, (+params.truck_ev_replace_pct || 0) / 100));
  const rPcEv = Math.max(0, Math.min(1, (+params.pc_ev_replace_pct || 0) / 100));
  const rLezRad = Math.max(0, Math.min(40, +params.lez_radius_km || 0));
  const rLezCut = Math.max(0, Math.min(0.85, (+params.lez_ice_reduction_pct || 0) / 100));
  const rDivert = Math.max(0, Math.min(0.85, (+params.arterial_diversion_pct || 0) / 100));
  const isWtw = (params.scope || "ttw").toLowerCase() === "wtw";

  const evCo2EffPc = isWtw ? 0.678 : 1.0;
  const evCo2EffTrk = isWtw ? 0.72 : 1.0;
  const evToxEffTrk = 0.955;
  const evToxEffPc = 0.88;

  const posHum = [];
  for (let i = 0; i < n; i++) if (sd.hum[i] > 0) posHum.push(sd.hum[i]);
  const humMed = posHum.length ? percentileJS(posHum, 50) : 100;

  const baseRawArr = new Float64Array(n);
  const baseCo2Arr = new Float64Array(n);
  const newCo2Arr = new Float64Array(n);
  const newToxArr = new Float64Array(n);
  let relocatedTrk = 0, baseCo2Sum = 0, newCo2Sum = 0, lezCovered = 0;

  for (let i = 0; i < n; i++) {
    const baseTtw = sd.co2_ttw[i];
    const baseWtw = sd.co2_wtw[i];
    const wtwRatio = baseTtw > 1e-6 ? baseWtw / baseTtw : 1.2;
    const baseCo2 = isWtw ? baseWtw : baseTtw;
    const baseTrk = sd.trk_co2[i] * (isWtw ? wtwRatio : 1.0);
    const basePc = Math.max(0, baseCo2 - baseTrk);

    const inLez = sd.dkm[i] <= rLezRad ? 1 : 0;
    if (inLez) lezCovered++;
    const dense = sd.hum[i] >= humMed * 0.75 ? 1 : 0;
    const divertBlk = rDivert * sd.art[i] * dense;

    const trkMult = Math.max(0, Math.min(1, (1 - rTrkEv * evCo2EffTrk) * (1 - inLez * rLezCut * 0.85) * (1 - divertBlk * 0.7)));
    const pcMult = Math.max(0, Math.min(1, (1 - rPcEv * evCo2EffPc) * (1 - inLez * rLezCut * 0.55)));
    const newCo2 = baseTrk * trkMult + basePc * pcMult;

    baseCo2Arr[i] = baseCo2;
    newCo2Arr[i] = newCo2;
    baseCo2Sum += baseCo2;
    newCo2Sum += newCo2;
    relocatedTrk += baseTrk * (1 - rTrkEv * evCo2EffTrk) * divertBlk * 0.7 * 0.75;

    const trkS = sd.trk_s[i];
    const trkToxS = Math.max(0, Math.min(0.96, (trkS * 2.8) / Math.max(trkS * 2.8 + (1 - trkS), 1e-6)));
    const trkToxM = (1 - rTrkEv * evToxEffTrk) * (1 - inLez * rLezCut * 0.9) * (1 - divertBlk * 0.82);
    const pcToxM = (1 - rPcEv * evToxEffPc) * (1 - inLez * rLezCut * 0.6);
    newToxArr[i] = sd.tox[i] * (trkToxS * trkToxM + (1 - trkToxS) * pcToxM);

    baseRawArr[i] = Math.log1p(sd.tox[i]) * Math.log1p(sd.hum[i]);
  }

  const p99 = percentileJS(Array.from(baseRawArr), 99) || 1;
  const baseEwhei = new Float64Array(n);
  const newEwhei = new Float64Array(n);
  let popSum = 0, basePw = 0, newPw = 0, baseHR = 0, newHR = 0;
  const baseToxPos = [], newToxPos = [], visPos = [];
  const blockUpdates = {};
  const rankScores = [];

  for (let i = 0; i < n; i++) {
    const bE = Math.max(0, Math.min(100, (100 * baseRawArr[i]) / p99));
    const nE = Math.max(0, Math.min(100, (100 * (Math.log1p(newToxArr[i]) * Math.log1p(sd.hum[i]))) / p99));
    baseEwhei[i] = bE;
    newEwhei[i] = nE;
    const vis = Math.max(0, sd.vis[i]);
    popSum += vis;
    basePw += bE * vis;
    newPw += nE * vis;
    if (bE >= 55) baseHR++;
    if (nE >= 55) newHR++;
    if (vis > 0) {
      baseToxPos.push(sd.tox[i]);
      newToxPos.push(newToxArr[i]);
      visPos.push(vis);
    }
    const drop = bE - nE;
    const areaHa = Math.max(sd.area[i], 0.05);
    blockUpdates[sd.id[i]] = [+(newCo2Arr[i] / areaHa).toFixed(1), +nE.toFixed(1), +drop.toFixed(1)];
    rankScores.push([drop * Math.log1p(vis), i]);
  }

  const baseCo2Kt = baseCo2Sum / 1000;
  const newCo2Kt = (newCo2Sum + relocatedTrk) / 1000;
  const savedKt = Math.max(0, baseCo2Kt - newCo2Kt);
  const savedPct = (100 * savedKt) / Math.max(baseCo2Kt, 1e-6);
  const bPw = basePw / (popSum || 1);
  const nPw = newPw / (popSum || 1);
  const expDrop = (100 * (bPw - nPw)) / Math.max(bPw, 1e-6);
  const baseGini = giniWeightedJS(baseToxPos, visPos);
  const newGini = giniWeightedJS(newToxPos, visPos);

  rankScores.sort((a, b) => b[0] - a[0]);
  const topBeneficiaries = rankScores.slice(0, 12).map(([, i]) => ({
    block_id: sd.id[i],
    district: sd.dist_name[i],
    aoi: sd.aoi[i],
    lng: sd.lng[i],
    lat: sd.lat[i],
    dist_km: sd.dkm[i],
    base_ewhei: +baseEwhei[i].toFixed(1),
    new_ewhei: +newEwhei[i].toFixed(1),
    ewhei_drop: +(baseEwhei[i] - newEwhei[i]).toFixed(1),
    co2_saved_t_yr: +(baseCo2Arr[i] - newCo2Arr[i]).toFixed(1),
    wd_visits: Math.round(sd.vis[i]),
  }));

  return {
    city_id: summary.city_id,
    city_name: summary.name,
    scope: isWtw ? "WTW (含电网全生命周期)" : "TTW (道路尾气直排)",
    params,
    metrics: {
      base_co2_kt_yr: +baseCo2Kt.toFixed(1),
      new_co2_kt_yr: +newCo2Kt.toFixed(1),
      co2_saved_kt_yr: +savedKt.toFixed(1),
      co2_saved_pct: +savedPct.toFixed(2),
      ets_value_wan_cny: +((savedKt * 1000 * ETS_PRICE_CNY_PER_T) / 10000).toFixed(1),
      equiv_trees_wan: +((savedKt * 1e6) / TREE_KG_CO2_PER_YR / 10000).toFixed(1),
      base_pw_exposure: +bPw.toFixed(2),
      new_pw_exposure: +nPw.toFixed(2),
      exposure_drop_pct: +expDrop.toFixed(2),
      base_exposure_gini: +baseGini.toFixed(4),
      new_exposure_gini: +newGini.toFixed(4),
      base_high_risk_blocks: baseHR,
      new_high_risk_blocks: newHR,
      cleared_hotspots: Math.max(0, baseHR - newHR),
      lez_covered_blocks: lezCovered,
    },
    top_beneficiaries: topBeneficiaries,
    block_updates: blockUpdates,
  };
}

// ---------------- Color Scales ----------------
function rampHeat(v, maxV) {
  const t = Math.max(0, Math.min(1, v / (maxV || 1)));
  if (t < 0.25) return "#1e293b";
  if (t < 0.45) return "#0284c7";
  if (t < 0.65) return "#f59e0b";
  if (t < 0.82) return "#f97316";
  return "#f43f5e";
}

function rampGreen(v, maxV) {
  const t = Math.max(0, Math.min(1, v / (maxV || 1)));
  if (t < 0.2) return "#1e293b";
  if (t < 0.45) return "#065f46";
  if (t < 0.7) return "#059669";
  return "#34d399";
}

function getBlockColor(props) {
  const mode = STATE.layerMode;
  if (props.quadrant === "Awaiting_Traffic") {
    return props.is_aoi ? "#0ea5e9" : "#1e3a5f";
  }
  if (mode === "quadrant") {
    return (QUADRANT_META[props.q] || QUADRANT_META.Q4_Low_Background).color;
  }
  if (mode === "ewhei") {
    const val = STATE.simResult?.block_updates?.[props.id]?.[1] ?? props.ewhei ?? 0;
    return rampHeat(val, 85);
  }
  if (mode === "co2_int") {
    const val = STATE.simResult?.block_updates?.[props.id]?.[0] ?? props.co2_int ?? 0;
    return rampHeat(Math.log1p(val), Math.log1p(600));
  }
  if (mode === "trk_s") {
    return rampHeat(props.trk_s || 0, 0.75);
  }
  if (mode === "ev_s") {
    return rampGreen(props.ev_s || 0, 0.48);
  }
  if (mode === "sim_delta") {
    const drop = STATE.simResult?.block_updates?.[props.id]?.[2] ?? 0;
    return rampGreen(drop, 28);
  }
  return "#334155";
}

// ---------------- Map Initialization & Basemaps ----------------
function setBasemap(basemapId) {
  STATE.basemapId = basemapId;
  for (const lyr of STATE.baseLayers) {
    STATE.map.removeLayer(lyr);
  }
  STATE.baseLayers = [];

  if (basemapId === "amap_dark") {
    const lyr = L.tileLayer(
      "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=2&style=8&x={x}&y={y}&z={z}",
      {
        subdomains: ["1", "2", "3", "4"],
        maxZoom: 18,
        className: "amap-dark-tiles",
        attribution: "底图：高德地图 (GCJ-02 零偏移) | 空间数据：高德千舆",
      }
    ).addTo(STATE.map);
    STATE.baseLayers.push(lyr);
  } else if (basemapId === "amap_light") {
    const lyr = L.tileLayer(
      "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=2&style=8&x={x}&y={y}&z={z}",
      {
        subdomains: ["1", "2", "3", "4"],
        maxZoom: 18,
        attribution: "底图：高德标准图 (GCJ-02 零偏移) | 空间数据：高德千舆",
      }
    ).addTo(STATE.map);
    STATE.baseLayers.push(lyr);
  } else if (basemapId === "amap_sat") {
    const sat = L.tileLayer(
      "https://webst0{s}.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}",
      {
        subdomains: ["1", "2", "3", "4"],
        maxZoom: 18,
        attribution: "底图：高德卫星影像 (GCJ-02) | 空间数据：高德千舆",
      }
    ).addTo(STATE.map);
    const lbl = L.tileLayer(
      "https://webst0{s}.is.autonavi.com/appmaptile?style=8&x={x}&y={y}&z={z}",
      {
        subdomains: ["1", "2", "3", "4"],
        maxZoom: 18,
        opacity: 0.85,
      }
    ).addTo(STATE.map);
    STATE.baseLayers.push(sat, lbl);
  } else if (basemapId === "carto_dark") {
    const lyr = L.tileLayer(
      `https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png?key=${CARTO_API_KEY}`,
      {
        maxZoom: 18,
        attribution: "&copy; CARTO Dark Matter | 空间数据：高德千舆",
      }
    ).addTo(STATE.map);
    STATE.baseLayers.push(lyr);
  } else if (basemapId === "carto_voyager") {
    const lyr = L.tileLayer(
      `https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}@2x.png?key=${CARTO_API_KEY}`,
      {
        maxZoom: 18,
        attribution: "&copy; CARTO Voyager | 空间数据：高德千舆",
      }
    ).addTo(STATE.map);
    STATE.baseLayers.push(lyr);
  }
}

function initMap() {
  STATE.map = L.map("map", {
    center: [34.25943, 108.94703],
    zoom: 12,
    preferCanvas: true,
    zoomControl: false,
  });
  L.control.zoom({ position: "bottomright" }).addTo(STATE.map);
  setBasemap(STATE.basemapId);
  setTimeout(() => STATE.map.invalidateSize(), 150);
}

function renderLegend() {
  const el = document.getElementById("mapLegend");
  const mode = STATE.layerMode;
  if (STATE.summary?.status !== "live_real_data") {
    el.innerHTML = `
      <div style="font-weight:700;font-size:11.5px;margin-bottom:4px;">图例 · 自然街区拓扑</div>
      <div class="legend-row"><span class="legend-swatch" style="background:#0ea5e9;"></span>保护类 AOI 街区</div>
      <div class="legend-row"><span class="legend-swatch" style="background:#1e3a5f;"></span>路网一般自然街区</div>
    `;
    return;
  }
  if (mode === "quadrant") {
    el.innerHTML = `
      <div style="font-weight:700;font-size:11.5px;margin-bottom:4px;">图例 · 碳排 × 暴露四象限</div>
      ${["Q1_HighRisk_Hotspot", "Q2_Freight_Corridor", "Q3_Green_Vitality", "Q4_Low_Background"]
        .map((q) => `<div class="legend-row"><span class="legend-swatch" style="background:${QUADRANT_META[q].color};"></span>${QUADRANT_META[q].label}</div>`)
        .join("")}
    `;
    return;
  }
  const titles = {
    ewhei: ["人群尾气暴露 EWHEI (0-100)", ["#1e293b", "#0284c7", "#f59e0b", "#f97316", "#f43f5e"], "低暴露 → 极高暴露"],
    co2_int: ["街区碳排强度 (t CO₂/ha/yr)", ["#1e293b", "#0284c7", "#f59e0b", "#f97316", "#f43f5e"], "低碳 → 极高碳排"],
    trk_s: ["货车/重卡碳排占比 (%)", ["#1e293b", "#0284c7", "#f59e0b", "#f97316", "#f43f5e"], "0% → >75% 重卡主导"],
    ev_s: ["新能源车 (NEV) 渗透率", ["#1e293b", "#065f46", "#059669", "#34d399"], "低渗透 → >45% 高电动化"],
    sim_delta: ["政策推演 · 暴露指数净降幅", ["#1e293b", "#065f46", "#059669", "#34d399"], "微降 → 暴露锐减 (>25分)"],
  };
  const [title, colors, rangeTxt] = titles[mode] || titles.ewhei;
  el.innerHTML = `
    <div style="font-weight:700;font-size:11.5px;margin-bottom:6px;">图例 · ${title}</div>
    <div style="display:flex;height:9px;border-radius:4px;overflow:hidden;">
      ${colors.map((c) => `<div style="flex:1;background:${c};"></div>`).join("")}
    </div>
    <div style="font-size:10.5px;color:var(--text-2);margin-top:4px;">${rangeTxt}</div>
  `;
}

function drawBlocksLayer() {
  if (STATE.blocksLayer) { STATE.map.removeLayer(STATE.blocksLayer); STATE.blocksLayer = null; }
  if (!STATE.rawBlocksGeo || !STATE.rawBlocksGeo.features?.length) return;

  STATE.blocksLayer = L.geoJSON(STATE.rawBlocksGeo, {
    style: (feat) => {
      const p = feat.properties;
      const baseOp = STATE.blockOpacity;
      return {
        color: STATE.basemapId === "amap_light" || STATE.basemapId === "carto_voyager" ? "rgba(15,23,42,0.35)" : "rgba(15,23,42,0.65)",
        weight: 0.55,
        fillColor: getBlockColor(p),
        fillOpacity: p.q === "Q4_Low_Background" ? Math.max(0.14, baseOp * 0.35) : baseOp,
      };
    },
    onEachFeature: (feat, layer) => {
      layer.on("click", () => openBlockProbe(feat.properties));
    },
  }).addTo(STATE.map);
  renderLegend();
}

function drawCorridorsLayer() {
  if (STATE.corridorsLayer) { STATE.map.removeLayer(STATE.corridorsLayer); STATE.corridorsLayer = null; }
  if (!STATE.showCorridors || !STATE.rawCorridorsGeo || !STATE.rawCorridorsGeo.features?.length) return;

  STATE.corridorsLayer = L.geoJSON(STATE.rawCorridorsGeo, {
    style: (feat) => {
      const trk = feat.properties.truck_co2_share || 0;
      const co2 = feat.properties.daily_co2_ttw_t || 0;
      return {
        color: trk >= 0.45 ? "#fbbf24" : "#38bdf8",
        weight: Math.max(1.5, Math.min(4.5, 1.3 + Math.log1p(co2) * 0.9)),
        opacity: 0.85,
      };
    },
    onEachFeature: (feat, layer) => {
      const p = feat.properties;
      layer.bindTooltip(
        `<div style="font-size:11.5px;line-height:1.45;">
          <strong>${p.name} (${p.direction})</strong><br/>
          日碳排: <b>${p.daily_co2_ttw_t} t CO₂</b> | 长度: ${p.length_km} km<br/>
          重卡碳排占比: <b>${(p.truck_co2_share * 100).toFixed(1)}%</b> | 新能源: ${(p.ev_vkt_share * 100).toFixed(1)}%<br/>
          主力重卡: ${(p.top_truck_brands || []).join("、") || "普通混行"}
        </div>`,
        { sticky: true }
      );
    },
  }).addTo(STATE.map);
}

function drawLezCircle(radiusKm) {
  if (STATE.lezCircle) { STATE.map.removeLayer(STATE.lezCircle); STATE.lezCircle = null; }
  if (!STATE.summary || radiusKm <= 0) return;
  const [lng, lat] = STATE.summary.center;
  STATE.lezCircle = L.circle([lat, lng], {
    radius: radiusKm * 1000,
    color: "#10b981",
    weight: 2,
    dashArray: "6 5",
    fillColor: "#10b981",
    fillOpacity: 0.06,
    interactive: false,
  }).addTo(STATE.map);
}

function openBlockProbe(p) {
  STATE.selectedBlock = p;
  const card = document.getElementById("probeCard");
  const title = document.getElementById("probeTitle");
  const body = document.getElementById("probeBody");
  card.style.display = "block";

  const upd = STATE.simResult?.block_updates?.[p.id];
  const simLine = upd
    ? `<div style="margin-top:4px;padding:4px 6px;background:rgba(16,185,129,0.16);border-radius:5px;color:#6ee7b7;">
         政策后 EWHEI: <b>${upd[1]}</b> (净降 -${upd[2]}) | 碳排强度: <b>${upd[0]} t/ha</b>
       </div>`
    : "";

  title.textContent = `街区 ${p.id} · ${p.dist || ""}`;
  body.innerHTML = `
    <div>核心功能：<b>${p.aoi || "混合一般街区"}</b> (${p.area} ha · 距中心 ${p.dkm} km)</div>
    <div>四象限：<span style="color:${(QUADRANT_META[p.q]||{}).color};font-weight:700;">${(QUADRANT_META[p.q]||{}).label || p.q}</span></div>
    <div>年尾气碳排：<b>${p.co2} t CO₂/年</b> (强度 ${p.co2_int} t/ha/yr)</div>
    <div>重卡碳排占比：<b>${((p.trk_s || 0) * 100).toFixed(1)}%</b> | 新能源渗透：<b>${((p.ev_s || 0) * 100).toFixed(1)}%</b></div>
    <div>人群密度：${Math.round(p.hum || 0)} 人次/ha/日 | 暴露指数 EWHEI：<b>${p.ewhei}</b></div>
    ${simLine}
  `;
}

// ---------------- City Loading & Charts ----------------
async function loadCity(cityId) {
  STATE.cityId = cityId;
  STATE.simResult = null;
  document.getElementById("probeCard").style.display = "none";

  document.querySelectorAll(".city-tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.city === cityId);
  });

  const s = await fetchCitySummary(cityId);
  STATE.summary = s;

  const [lng, lat] = s.center;
  STATE.map.setView([lat, lng], s.zoom || 11);

  document.getElementById("cityHeaderName").textContent = `${s.name} · 基准画像`;
  document.getElementById("cityArchetype").textContent = `${s.tier} | ${s.archetype}`;
  const badge = document.getElementById("cityStatusBadge");
  badge.textContent = s.status_label;
  badge.className = "badge " + (s.status === "live_real_data" ? "badge-green" : "badge-amber");

  if (s.default_policy) setSliders(s.default_policy);
  document.getElementById("onboardingCard").style.display = "none";

  const k = s.kpis;
  document.getElementById("kpiCo2").textContent = `${k.annual_co2_ttw_kt} kt`;
  document.getElementById("kpiCo2Wtw").textContent = `WTW 全周期: ${k.annual_co2_wtw_kt} kt/年`;
  document.getElementById("kpiTruckShare").textContent = `${(k.truck_co2_share * 100).toFixed(1)}%`;
  document.getElementById("kpiTruckVkt").textContent = `仅占 ${(k.truck_vkt_share * 100).toFixed(1)}% VKT`;
  document.getElementById("kpiEvShare").textContent = `${(k.ev_vkt_share * 100).toFixed(1)}%`;
  document.getElementById("kpiEvSaved").textContent = `已年减碳 -${k.annual_ev_saved_kt} kt`;
  document.getElementById("kpiGini").textContent = k.exposure_gini.toFixed(3);
  document.getElementById("kpiHotspots").textContent = `红警街区: ${k.high_risk_blocks} 块`;

  document.getElementById("holidaySurgeBadge").textContent = `国庆日碳排 ${k.holiday_co2_surge_pct >= 0 ? "+" : ""}${k.holiday_co2_surge_pct}%`;
  document.getElementById("mapTitle").textContent = `${s.name} · ${k.n_blocks.toLocaleString()} 空间单元 × ${k.n_links.toLocaleString()} 路段 (${k.n_days}天)`;
  document.getElementById("mapSub").textContent = `工作日走行 ${k.daily_vkt_million} 百万车公里 | 主干道占比 ${(k.arterial_vkt_share * 100).toFixed(1)}% | 暴露基尼 ${k.exposure_gini}`;

  renderPowerAndBrands(s);
  renderCharts(s);

  const [bGeo, cGeo] = await Promise.all([fetchCityGeo(cityId, "blocks"), fetchCityGeo(cityId, "corridors")]);
  STATE.rawBlocksGeo = bGeo;
  STATE.rawCorridorsGeo = cGeo;
  drawBlocksLayer();
  drawCorridorsLayer();

  await runSimulation(false);
}

function renderPowerAndBrands(s) {
  const pColors = { "0": "#64748b", "3": "#10b981", "1": "#34d399", "2": "#38bdf8", "4": "#f43f5e", "5": "#f59e0b" };
  document.getElementById("powerBars").innerHTML = (s.power_dist || [])
    .map((item) => {
      const pct = (item.share * 100).toFixed(1);
      const shortLabel = item.label.split(" ")[0];
      return `
        <div class="bar-row">
          <span style="color:var(--text-1);">${shortLabel}</span>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, item.share * 100)}%;background:${pColors[item.code] || "#38bdf8"};"></div></div>
          <span style="text-align:right;font-weight:600;">${pct}%</span>
        </div>
      `;
    })
    .join("");

  const tb = (s.top_truck_brands || []).slice(0, 5);
  const maxC = tb[0]?.count || 1;
  document.getElementById("truckBrandBars").innerHTML = tb
    .map(
      (b) => `
      <div class="bar-row">
        <span style="color:#fcd34d;">${b.brand}</span>
        <div class="bar-track"><div class="bar-fill" style="width:${(100 * b.count) / maxC}%;background:linear-gradient(90deg,#f59e0b,#f43f5e);"></div></div>
        <span style="text-align:right;color:var(--text-2);">${(b.count / 1000).toFixed(1)}k</span>
      </div>`
    )
    .join("");
}

function renderCharts(s) {
  const ts = s.daily_ts || [];
  if (STATE.chartDaily) STATE.chartDaily.destroy();
  STATE.chartDaily = new Chart(document.getElementById("chartDaily"), {
    type: "bar",
    data: {
      labels: ts.map((d) => d.date.slice(5)),
      datasets: [
        {
          label: "日总碳排 (t CO₂)",
          data: ts.map((d) => d.co2_ttw_t),
          backgroundColor: ts.map((d) => (d.regime === "holiday" ? "#f59e0b" : d.regime === "weekend" ? "#38bdf8" : "rgba(56,189,248,0.45)")),
          borderRadius: 2,
        },
        {
          label: "重卡碳排 (t)",
          type: "line",
          data: ts.map((d) => d.trk_co2_t),
          borderColor: "#f43f5e",
          borderWidth: 1.6,
          pointRadius: 0,
          tension: 0.25,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: true, labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } },
      scales: {
        x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 9.5 } }, grid: { display: false } },
        y: { ticks: { color: "#64748b", font: { size: 9.5 } }, grid: { color: "rgba(148,163,184,0.1)" } },
      },
    },
  });

  const rp = s.ring_profile || [];
  if (STATE.chartRing) STATE.chartRing.destroy();
  STATE.chartRing = new Chart(document.getElementById("chartRing"), {
    type: "line",
    data: {
      labels: rp.map((r) => r.ring),
      datasets: [
        {
          label: "平均暴露 EWHEI",
          data: rp.map((r) => r.mean_ewhei),
          borderColor: "#f43f5e",
          backgroundColor: "rgba(244,63,94,0.12)",
          fill: true,
          tension: 0.3,
          yAxisID: "y",
        },
        {
          label: "重卡碳排占比 %",
          data: rp.map((r) => +(r.trk_co2_share * 100).toFixed(1)),
          borderColor: "#f59e0b",
          borderDash: [4, 3],
          tension: 0.3,
          yAxisID: "y1",
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: true, labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } },
      scales: {
        x: { ticks: { color: "#64748b", font: { size: 9.5 } }, grid: { display: false } },
        y: { position: "left", ticks: { color: "#fb7185", font: { size: 9.5 } }, grid: { color: "rgba(148,163,184,0.1)" } },
        y1: { position: "right", ticks: { color: "#fbbf24", font: { size: 9.5 } }, grid: { display: false } },
      },
    },
  });
}

// ---------------- What-If Simulator ----------------
function getSimParams() {
  return {
    city_id: STATE.cityId,
    truck_ev_replace_pct: +document.getElementById("slTrkEv").value,
    pc_ev_replace_pct: +document.getElementById("slPcEv").value,
    lez_radius_km: +document.getElementById("slLezRad").value,
    lez_ice_reduction_pct: +document.getElementById("slLezCut").value,
    arterial_diversion_pct: +document.getElementById("slDivert").value,
    scope: document.getElementById("simScope").value,
  };
}

function setSliders(p) {
  const set = (id, valId, v, suffix) => {
    if (v === undefined) return;
    document.getElementById(id).value = v;
    document.getElementById(valId).textContent = `${v}${suffix}`;
  };
  set("slTrkEv", "valTrkEv", p.truck_ev_replace_pct, "%");
  set("slPcEv", "valPcEv", p.pc_ev_replace_pct, "%");
  set("slLezRad", "valLezRad", p.lez_radius_km, " km");
  set("slLezCut", "valLezCut", p.lez_ice_reduction_pct, "%");
  set("slDivert", "valDivert", p.arterial_diversion_pct, "%");
  if (p.scope) document.getElementById("simScope").value = p.scope;
}

async function runSimulation(switchMapToDelta = true) {
  if (STATE.summary?.status !== "live_real_data") return;
  const params = getSimParams();
  let res;
  if (STATE.staticMode) {
    const sd = await fetchSimBlocks(STATE.cityId);
    res = simulatePolicyStatic(sd, STATE.summary, params);
  } else {
    res = await (
      await fetch("/api/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(params),
      })
    ).json();
  }

  if (res.error) return;
  STATE.simResult = res;
  const m = res.metrics;

  document.getElementById("simScopeBadge").textContent = params.scope.toUpperCase();
  document.getElementById("simSavedCo2").textContent = `-${m.co2_saved_kt_yr} kt`;
  document.getElementById("simSavedPct").textContent = `降幅 -${m.co2_saved_pct}% (原 ${m.base_co2_kt_yr} kt)`;
  document.getElementById("simExpDrop").textContent = `-${m.exposure_drop_pct}%`;
  document.getElementById("simCleared").textContent = `消除红警: ${m.cleared_hotspots} / ${m.base_high_risk_blocks} 块`;
  document.getElementById("simEtsVal").textContent = `¥${m.ets_value_wan_cny.toLocaleString()}万`;
  document.getElementById("simTrees").textContent = `等效植树 ${m.equiv_trees_wan.toLocaleString()} 万棵`;
  document.getElementById("simGiniChange").textContent = `${m.base_exposure_gini} → ${m.new_exposure_gini}`;
  document.getElementById("simLezBlocks").textContent = `LEZ 覆盖: ${m.lez_covered_blocks} 街区`;

  document.getElementById("simBeneficiaries").innerHTML = (res.top_beneficiaries || [])
    .slice(0, 8)
    .map(
      (b) => `
      <div class="list-item" onclick="flyToBlock(${b.lat},${b.lng},'${b.block_id}')">
        <div>
          <div style="font-weight:600;color:#fff;">${b.block_id} · ${b.aoi}</div>
          <div style="font-size:10.5px;color:var(--text-2);">${b.district} · 距中心 ${b.dist_km}km · 年减碳 -${b.co2_saved_t_yr}t</div>
        </div>
        <div style="text-align:right;">
          <div style="color:#34d399;font-weight:700;">-${b.ewhei_drop}</div>
          <div style="font-size:10px;color:var(--text-2);">${b.base_ewhei}→${b.new_ewhei}</div>
        </div>
      </div>`
    )
    .join("");

  drawLezCircle(params.lez_radius_km);
  if (switchMapToDelta) setLayerMode("sim_delta");
}

window.flyToBlock = (lat, lng, blockId) => {
  STATE.map.flyTo([lat, lng], 14, { duration: 0.7 });
  const f = STATE.rawBlocksGeo?.features?.find((ft) => ft.properties.id === blockId);
  if (f) openBlockProbe(f.properties);
};

function setLayerMode(mode) {
  STATE.layerMode = mode;
  document.querySelectorAll(".layer-btn").forEach((b) => b.classList.toggle("active", b.dataset.layer === mode));
  drawBlocksLayer();
}

// ---------------- Agent UI Helpers & Dual-Mode Streaming ----------------
function appendAgentEvent(streamEl, evt) {
  if (evt.type === "thought") {
    const div = document.createElement("div");
    div.className = "trace-card trace-thought";
    div.innerHTML = `<div class="trace-head"><span style="color:#c4b5fd;">🧠 ${evt.title}</span></div><div style="color:var(--text-1);line-height:1.45;">${evt.content}</div>`;
    streamEl.appendChild(div);
  } else if (evt.type === "tool_call") {
    const isMcp = evt.tool.startsWith("qianyu_mcp:");
    const div = document.createElement("div");
    div.className = `trace-card ${isMcp ? "trace-mcp" : "trace-tool"}`;
    div.innerHTML = `
      <div class="trace-head">
        <span style="color:${isMcp ? "#34d399" : "#38bdf8"};">⚡ 调用 ${evt.tool}</span>
        <span class="badge ${isMcp ? "badge-green" : "badge-blue"}">${isMcp ? "千舆 MCP" : "空间精算"}</span>
      </div>
      <pre class="trace-pre">${JSON.stringify(evt.args, null, 2)}</pre>
    `;
    streamEl.appendChild(div);
  } else if (evt.type === "tool_result") {
    const isMcp = evt.tool.startsWith("qianyu_mcp:");
    const div = document.createElement("div");
    div.className = `trace-card ${isMcp ? "trace-mcp" : "trace-tool"}`;
    const modeTag = evt.result?.mode === "live_mcp" ? "云端实时返回" : evt.result?.mode === "verified_mcp_snapshot" ? "MCP 实测溯源" : evt.result?.mode === "dry_run" ? "MCP 报文就绪" : "精算完成";
    div.innerHTML = `
      <div class="trace-head">
        <span style="color:var(--text-1);">✓ 返回 ${evt.tool}</span>
        <span class="badge ${evt.result?.mode === "dry_run" ? "badge-amber" : "badge-green"}">${modeTag}</span>
      </div>
      <pre class="trace-pre">${JSON.stringify(evt.result, null, 2).slice(0, 900)}</pre>
    `;
    streamEl.appendChild(div);
  } else if (evt.type === "answer") {
    const div = document.createElement("div");
    div.className = "msg-answer";
    div.innerHTML = renderMarkdown(evt.content);
    streamEl.appendChild(div);
  }
  streamEl.scrollTop = streamEl.scrollHeight;
}

const CITY_ALIASES = {
  xian: ["西安", "xian", "城墙", "明城墙", "钟楼"],
  yulin: ["榆林", "横山", "yulin", "煤运"],
  nanchang: ["南昌", "nanchang", "赣江", "八一"],
  shanghai: ["上海", "shanghai", "浦东", "外环", "集卡"],
  beijing: ["北京", "beijing", "二环", "五环", "首都"],
};

function detectCitiesJS(prompt, activeCity) {
  const p = prompt.toLowerCase();
  const found = [];
  for (const [cid, kws] of Object.entries(CITY_ALIASES)) {
    if (kws.some((k) => p.includes(k))) found.push(cid);
  }
  return found.length ? found : [activeCity || "xian"];
}

function extractNumJS(prompt, patterns, defVal) {
  for (const pat of patterns) {
    const m = prompt.match(pat);
    if (m && m[1]) return parseFloat(m[1]);
  }
  return defVal;
}

async function runAgentStatic(q, streamEl) {
  const pLow = q.toLowerCase();
  const cities = detectCitiesJS(q, STATE.cityId);
  const primary = cities[0];
  const isCompare = ["对比", "比较", "多城", "五城", "双城", "差异", "梯度"].some((k) => pLow.includes(k));

  appendAgentEvent(streamEl, {
    type: "thought",
    title: "时空意图解析与工具链编排（在线静态引擎）",
    content: `识别目标城市：${cities.join(", ")}；任务模式：${isCompare ? "跨城碳谱梯度对比" : "单城反事实减碳推演 + 高德千舆 MCP 编排验证"}。当前为 GitHub Pages 在线纯前端高速版，全部指标直接基于真实高德千舆实证底座实时计算。`,
  });
  await sleep(180);

  if (isCompare) {
    const allIds = ["shanghai", "beijing", "xian", "yulin", "nanchang"];
    appendAgentEvent(streamEl, { type: "tool_call", tool: "local:cross_city_carbon_benchmark", args: { cities: allIds } });
    const summaries = await Promise.all(allIds.map((c) => fetchCitySummary(c)));
    const comp = summaries.map((s) => ({
      city: s.name,
      tier: s.tier,
      n_blocks: s.kpis.n_blocks,
      n_links: s.kpis.n_links,
      co2_ttw: s.kpis.annual_co2_ttw_kt,
      co2_wtw: s.kpis.annual_co2_wtw_kt,
      trk_pct: +(s.kpis.truck_co2_share * 100).toFixed(1),
      ev_pct: +(s.kpis.ev_vkt_share * 100).toFixed(1),
      saved: s.kpis.annual_ev_saved_kt,
      gini: s.kpis.exposure_gini,
      hol: s.kpis.holiday_co2_surge_pct,
      trucks: (s.top_truck_brands || []).slice(0, 3).map((b) => b.brand),
    }));
    await sleep(160);
    appendAgentEvent(streamEl, { type: "tool_result", tool: "local:cross_city_carbon_benchmark", result: comp });

    const lines = [
      "### 中国典型城市交通碳排结构与人群暴露不平等深度对比\n",
      "| 核心指标 | " + comp.map((d) => `**${d.city}**`).join(" | ") + " |",
      "| :--- | " + comp.map(() => "---:").join(" | ") + " |",
      "| 空间单元 / 路段 | " + comp.map((d) => `${d.n_blocks.toLocaleString()} / ${d.n_links.toLocaleString()}`).join(" | ") + " |",
      "| 年尾气碳排 (TTW) | " + comp.map((d) => `**${d.co2_ttw} kt**`).join(" | ") + " |",
      "| 年全周期 (WTW) | " + comp.map((d) => `${d.co2_wtw} kt`).join(" | ") + " |",
      "| **重卡碳排占比** | " + comp.map((d) => `**${d.trk_pct}%**`).join(" | ") + " |",
      "| 新能源 (NEV) 渗透率 | " + comp.map((d) => `**${d.ev_pct}%**`).join(" | ") + " |",
      "| 新能源已年减碳 | " + comp.map((d) => `-${d.saved} kt`).join(" | ") + " |",
      "| 暴露基尼系数 | " + comp.map((d) => `**${d.gini}**`).join(" | ") + " |",
      "| 国庆碳排跃迁 | " + comp.map((d) => `${d.hol >= 0 ? "+" : ""}${d.hol}%`).join(" | ") + " |",
      "| 主力重卡品牌 | " + comp.map((d) => d.trucks.join("、")).join(" | ") + " |",
      "\n#### 三大实证科学发现",
      "1. **同尺度超一线分化（上海 vs 北京）**：上海外环新能源渗透率达 **41.1%** 领跑全国，但叠加港城集卡负荷（货车碳排占比 **27.1%**），年尾气碳排（4,054 kt）高于严格限行的北京五环（2,477 kt）。",
      "2. **国庆黄金周“空城减碳 vs 文旅增碳”反转律**：上海（**-15.6%**）、北京（**-10.5%**）呈现空城减排低谷，而南昌（**+24.3%**）、西安（**+22.6%**）、榆林（**+19.1%**）爆发文旅返乡高峰。",
      "3. **能源重镇“重卡主宰与暴露极化”**：榆林横山两区碳排达西安核心 75%，**60.9%** 来自一汽解放/陕汽重卡/东风商用车等煤运重卡，暴露基尼高达 **0.801**。",
      "\n> 作者：高超（复旦大学 & 长安大学） · 数据来源：高德千舆官方 MCP Server 全量实证",
    ];
    appendAgentEvent(streamEl, { type: "answer", content: lines.join("\n") });
    return;
  }

  // Single-city diagnosis + counterfactual + MCP preview
  if (primary !== STATE.cityId) await loadCity(primary);
  const s = await fetchCitySummary(primary);
  const k = s.kpis;
  const topHs = (s.top_hotspots || []).slice(0, 5);
  const topCor = (s.top_corridors || []).slice(0, 3);

  appendAgentEvent(streamEl, { type: "tool_call", tool: "local:city_carbon_diagnostics", args: { city_id: primary, top_k: 5 } });
  await sleep(160);
  appendAgentEvent(streamEl, {
    type: "tool_result",
    tool: "local:city_carbon_diagnostics",
    result: {
      city: s.name,
      annual_co2_ttw_kt: k.annual_co2_ttw_kt,
      truck_co2_share: `${(k.truck_co2_share * 100).toFixed(1)}%`,
      ev_vkt_share: `${(k.ev_vkt_share * 100).toFixed(1)}%`,
      exposure_gini: k.exposure_gini,
      top3_corridors: topCor.map((c) => `${c.name}(${c.direction}): ${c.daily_co2_ttw_t}t/日`),
    },
  });

  const dp = Object.assign({}, s.default_policy || {});
  const simParams = {
    city_id: primary,
    truck_ev_replace_pct: extractNumJS(q, [/重卡.*?(\d+(?:\.\d+)?)\s*%/, /货车.*?(\d+(?:\.\d+)?)\s*%/, /集卡.*?(\d+(?:\.\d+)?)\s*%/, /电动化.*?(\d+(?:\.\d+)?)\s*%/], dp.truck_ev_replace_pct ?? 45),
    pc_ev_replace_pct: extractNumJS(q, [/乘用车.*?(\d+(?:\.\d+)?)\s*%/], dp.pc_ev_replace_pct ?? 25),
    lez_radius_km: extractNumJS(q, [/(\d+(?:\.\d+)?)\s*(?:km|公里)/], dp.lez_radius_km ?? 5.0),
    lez_ice_reduction_pct: extractNumJS(q, [/限行.*?(\d+(?:\.\d+)?)\s*%/, /低排放.*?(\d+(?:\.\d+)?)\s*%/], dp.lez_ice_reduction_pct ?? 35),
    arterial_diversion_pct: extractNumJS(q, [/分流.*?(\d+(?:\.\d+)?)\s*%/, /绕行.*?(\d+(?:\.\d+)?)\s*%/], dp.arterial_diversion_pct ?? 35),
    scope: pLow.includes("wtw") || pLow.includes("全生命周期") ? "wtw" : "ttw",
  };

  appendAgentEvent(streamEl, { type: "tool_call", tool: "local:counterfactual_policy_simulator", args: simParams });
  setSliders(simParams);
  const sd = await fetchSimBlocks(primary);
  const simRes = simulatePolicyStatic(sd, s, simParams);
  STATE.simResult = simRes;
  drawLezCircle(simParams.lez_radius_km);
  setLayerMode("sim_delta");
  await sleep(160);
  appendAgentEvent(streamEl, { type: "tool_result", tool: "local:counterfactual_policy_simulator", result: simRes.metrics });

  // Showcase real Qianyu MCP workflow + verified live QR code
  const h0 = topHs[0];
  if (h0) {
    appendAgentEvent(streamEl, {
      type: "tool_call",
      tool: "qianyu_mcp:personal_map",
      args: {
        endpoint: "https://aicloud.amap.com/rest/api/qianyu/mcp",
        orgName: `碳脉·千舆 | ${s.name}零碳治理踏勘路线`,
        resolved_hotspots: topHs.slice(0, 3).map((h) => `${h.block_id}(${h.lng},${h.lat})`),
      },
    });
    await sleep(180);
    appendAgentEvent(streamEl, {
      type: "tool_result",
      tool: "qianyu_mcp:personal_map",
      result: primary === "xian"
        ? { mode: "verified_mcp_snapshot", ...VERIFIED_XIAN_PMAP }
        : { mode: "dry_run", note: "本地运行 backend/server.py 并填入 QIANYU_API_KEY 可为任意城市实时生成专属高德扫码图", sample_xian_qr: VERIFIED_XIAN_PMAP.schemaUrl },
    });
  }

  const m = simRes.metrics;
  const ben = simRes.top_beneficiaries.slice(0, 5);
  const qrSection = primary === "xian"
    ? `- **高德个人地图踏勘链接（千舆 MCP 实测生成）**：${VERIFIED_XIAN_PMAP.schemaUrl}\n- **手机高德扫码踏勘二维码**：![高德踏勘二维码](${VERIFIED_XIAN_PMAP.qrCodeUrl})\n`
    : `- **高德千舆 MCP 实地踏勘**：本地运行仓库代码并填入高德 Web 服务 Key 即可实时调用 \`regeocode\` + \`personal_map\` 为 ${s.name} 生成手机高德扫码踏勘图（西安实测示范链接：${VERIFIED_XIAN_PMAP.schemaUrl}）。\n`;

  const ans = [
    `### ${s.name} 交通碳排诊断与零碳治理决策方案（${simRes.scope}）\n`,
    `#### 1. 高德千舆全量实证诊断（${k.n_days}天 × ${k.n_links.toLocaleString()}路段 × ${k.n_blocks.toLocaleString()}单元）`,
    `- **碳排与重卡结构**：年道路尾气碳排 **${k.annual_co2_ttw_kt} kt CO₂/年**（WTW **${k.annual_co2_wtw_kt} kt/年**），货车/重卡贡献 **${(k.truck_co2_share * 100).toFixed(1)}%** 碳排；新能源渗透率 **${(k.ev_vkt_share * 100).toFixed(1)}%**（已年减碳 **${k.annual_ev_saved_kt} kt**）。`,
    `- **人群暴露不平等**：暴露基尼系数 **${k.exposure_gini}**，识别红警高危单元 **${k.high_risk_blocks}** 块；头号高排走廊为 ` + topCor.map((c) => `**${c.name}**（日排 ${c.daily_co2_ttw_t}t）`).join("、") + "。",
    `\n#### 2. 反事实政策推演净效益`,
    `- **年净减碳量**：**-${m.co2_saved_kt_yr} kt CO₂/年**（降幅 **-${m.co2_saved_pct}%**），全国碳市场估值 **¥${m.ets_value_wan_cny.toLocaleString()} 万元/年**，等效植树 **${m.equiv_trees_wan.toLocaleString()} 万棵**。`,
    `- **人群暴露压降**：人口加权 EWHEI 净降 **-${m.exposure_drop_pct}%**，消除红警单元 **${m.cleared_hotspots}** 块，基尼系数优化至 **${m.new_exposure_gini}**。`,
    "\n#### 3. 优先治理受益街区 Top 5",
    "| 单元ID | 行政区 | 功能/地标 | 基准EWHEI | 治理后EWHEI | 年减碳(t) |",
    "| :--- | :--- | :--- | ---: | ---: | ---: |",
    ...ben.map((b) => `| \`${b.block_id}\` | ${b.district} | ${b.aoi} | ${b.base_ewhei} | **${b.new_ewhei}** (-${b.ewhei_drop}) | -${b.co2_saved_t_yr} |`),
    "\n#### 4. 高德千舆 MCP 落地闭环",
    qrSection,
    "> 作者：高超（复旦大学 & 长安大学） · 碳脉·千舆空间智能决策引擎",
  ];
  appendAgentEvent(streamEl, { type: "answer", content: ans.join("\n") });
}

async function askAgent(promptText) {
  const q = promptText.trim();
  if (!q) return;
  const streamEl = document.getElementById("agentStream");
  const badge = document.getElementById("agentStateBadge");
  badge.textContent = "推演中...";
  badge.className = "badge badge-amber";

  const userDiv = document.createElement("div");
  userDiv.className = "msg-user";
  userDiv.textContent = q;
  streamEl.appendChild(userDiv);
  streamEl.scrollTop = streamEl.scrollHeight;

  if (STATE.staticMode) {
    await runAgentStatic(q, streamEl);
    badge.textContent = "待命";
    badge.className = "badge badge-blue";
    return;
  }

  const resp = await fetch("/api/agent/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt: q, city_id: STATE.cityId, sim_params: getSimParams() }),
  });

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buf = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop() || "";

    for (const part of parts) {
      if (!part.startsWith("data:")) continue;
      let evt;
      try { evt = JSON.parse(part.slice(5).trim()); } catch { continue; }
      if (evt.type === "map_action") {
        if (evt.city_id && evt.city_id !== STATE.cityId) await loadCity(evt.city_id);
        if (evt.params) { setSliders(evt.params); await runSimulation(true); }
      } else {
        appendAgentEvent(streamEl, evt);
      }
    }
  }

  badge.textContent = "待命";
  badge.className = "badge badge-blue";
}

// ---------------- Modals & Report Export ----------------
window.closeModal = (id) => document.getElementById(id).classList.remove("open");

function openCompareModal() {
  const cities = STATE.manifest?.cities || [];
  let html = `
    <table style="width:100%;border-collapse:collapse;font-size:12px;">
      <thead>
        <tr style="background:rgba(56,189,248,0.12);">
          <th style="padding:7px;border:1px solid var(--border);text-align:left;">城市</th>
          <th style="padding:7px;border:1px solid var(--border);text-align:left;">城市梯度定位</th>
          <th style="padding:7px;border:1px solid var(--border);text-align:right;">空间单元</th>
          <th style="padding:7px;border:1px solid var(--border);text-align:right;">年碳排(TTW)</th>
          <th style="padding:7px;border:1px solid var(--border);text-align:right;">重卡碳排%</th>
          <th style="padding:7px;border:1px solid var(--border);text-align:right;">新能源%</th>
          <th style="padding:7px;border:1px solid var(--border);text-align:right;">暴露基尼</th>
          <th style="padding:7px;border:1px solid var(--border);text-align:left;">数据状态</th>
        </tr>
      </thead>
      <tbody>
  `;
  for (const c of cities) {
    const k = c.kpis || {};
    html += `
      <tr>
        <td style="padding:7px;border:1px solid var(--border);font-weight:700;color:#fff;">${c.name}</td>
        <td style="padding:7px;border:1px solid var(--border);color:var(--text-1);">${c.tier}</td>
        <td style="padding:7px;border:1px solid var(--border);text-align:right;">${k.n_blocks ? k.n_blocks.toLocaleString() : "-"}</td>
        <td style="padding:7px;border:1px solid var(--border);text-align:right;color:#fb7185;font-weight:700;">${k.annual_co2_ttw_kt ? k.annual_co2_ttw_kt + " kt" : "-"}</td>
        <td style="padding:7px;border:1px solid var(--border);text-align:right;color:#fbbf24;font-weight:700;">${k.truck_co2_share !== undefined ? (k.truck_co2_share * 100).toFixed(1) + "%" : "-"}</td>
        <td style="padding:7px;border:1px solid var(--border);text-align:right;color:#34d399;">${k.ev_vkt_share !== undefined ? (k.ev_vkt_share * 100).toFixed(1) + "%" : "-"}</td>
        <td style="padding:7px;border:1px solid var(--border);text-align:right;color:#38bdf8;">${k.exposure_gini !== undefined ? k.exposure_gini.toFixed(3) : "-"}</td>
        <td style="padding:7px;border:1px solid var(--border);"><span class="badge ${c.status === "live_real_data" ? "badge-green" : "badge-amber"}">${c.status_label}</span></td>
      </tr>`;
  }
  html += "</tbody></table>";
  document.getElementById("compareTableWrap").innerHTML = html;
  document.getElementById("modalCompare").classList.add("open");

  const live = cities.filter((c) => c.status === "live_real_data" && c.kpis);
  if (live.length > 0 && window.Chart) {
    if (STATE.chartFiveStruct) STATE.chartFiveStruct.destroy();
    if (STATE.chartFiveCo2) STATE.chartFiveCo2.destroy();
    STATE.chartFiveStruct = new Chart(document.getElementById("chartFiveStruct"), {
      type: "bar",
      data: {
        labels: live.map((c) => c.name),
        datasets: [
          { label: "货车/重卡碳排占比 (%)", data: live.map((c) => +(c.kpis.truck_co2_share * 100).toFixed(1)), backgroundColor: "#f59e0b", borderRadius: 4 },
          { label: "新能源 (NEV) 渗透率 (%)", data: live.map((c) => +(c.kpis.ev_vkt_share * 100).toFixed(1)), backgroundColor: "#10b981", borderRadius: 4 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#cbd5e1", font: { size: 10.5 } } } },
        scales: {
          x: { ticks: { color: "#e2e8f0" }, grid: { display: false } },
          y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.12)" }, max: 80 },
        },
      },
    });
    STATE.chartFiveCo2 = new Chart(document.getElementById("chartFiveCo2"), {
      type: "bar",
      data: {
        labels: live.map((c) => c.name),
        datasets: [
          { label: "年尾气碳排 TTW (kt)", data: live.map((c) => c.kpis.annual_co2_ttw_kt), backgroundColor: "rgba(244,63,94,0.75)", borderRadius: 4, yAxisID: "y" },
          { label: "暴露基尼系数", type: "line", data: live.map((c) => c.kpis.exposure_gini), borderColor: "#38bdf8", backgroundColor: "#38bdf8", borderWidth: 2, tension: 0.25, yAxisID: "y1" },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#cbd5e1", font: { size: 10.5 } } } },
        scales: {
          x: { ticks: { color: "#e2e8f0" }, grid: { display: false } },
          y: { position: "left", ticks: { color: "#fb7185" }, grid: { color: "rgba(148,163,184,0.12)" } },
          y1: { position: "right", min: 0, max: 1, ticks: { color: "#38bdf8" }, grid: { display: false } },
        },
      },
    });
  }
}

function buildStaticReportMarkdown() {
  const s = STATE.summary;
  const k = s.kpis;
  const sim = STATE.simResult;
  const m = sim.metrics;
  let md = `# 「碳脉·千舆」${s.name}交通碳排诊断与零碳走廊规划决策报告\n\n` +
    `> 作者：高超（复旦大学 & 长安大学） | 生成时间：${new Date().toLocaleString("zh-CN")}  \n` +
    `> 数据底座：高德千舆 \`road_traffic_count\`（${k.n_days}天 × ${k.n_links.toLocaleString()}条有向路段）+ \`grid_traffic_stats\`（${k.n_grids_matched.toLocaleString()}个高精度人流网格）  \n` +
    `> 核算口径：${sim.scope}\n\n` +
    `## 一、城市交通碳排与人群暴露基准诊断\n\n` +
    `- 年尾气碳排 (TTW)：**${k.annual_co2_ttw_kt} kt CO₂/年**（WTW 全生命周期：**${k.annual_co2_wtw_kt} kt/年**）\n` +
    `- 货车/重卡碳排贡献占比：**${(k.truck_co2_share * 100).toFixed(1)}%**（仅占 ${(k.truck_vkt_share * 100).toFixed(1)}% VKT）\n` +
    `- 新能源 (NEV) 渗透率：**${(k.ev_vkt_share * 100).toFixed(1)}%**（已年减碳 -${k.annual_ev_saved_kt} kt）\n` +
    `- 人群尾气暴露基尼系数：**${k.exposure_gini}** | 红警高危单元：**${k.high_risk_blocks}** 块\n\n` +
    `## 二、反事实政策推演效益\n\n` +
    `- 年净减碳量：**-${m.co2_saved_kt_yr} kt CO₂/年**（降幅 **-${m.co2_saved_pct}%**），全国碳市场估值 **¥${m.ets_value_wan_cny.toLocaleString()} 万元/年**\n` +
    `- 人群暴露降幅：**-${m.exposure_drop_pct}%**，消除红警单元 **${m.cleared_hotspots}** 块\n\n` +
    `## 三、Top 10 优先治理受益单元\n\n| 单元ID | 行政区 | 功能/地标 | 基准EWHEI | 治理后EWHEI | 年减碳(t) |\n| :--- | :--- | :--- | ---: | ---: | ---: |\n`;
  for (const b of (sim.top_beneficiaries || []).slice(0, 10)) {
    md += `| ${b.block_id} | ${b.district} | ${b.aoi} | ${b.base_ewhei} | ${b.new_ewhei} | -${b.co2_saved_t_yr} |\n`;
  }
  return { filename: `CarbonPulse_${s.city_id}_Report.md`, markdown: md };
}

function updateMcpButton(configured) {
  const btn = document.getElementById("btnMcpModal");
  if (STATE.staticMode) {
    btn.textContent = "在线体验版 · MCP溯源";
    btn.className = "btn btn-mcp-live";
    return;
  }
  btn.textContent = configured ? "千舆 MCP · 已直连" : "千舆 MCP 配置";
  btn.className = "btn " + (configured ? "btn-mcp-live" : "btn-mcp-dry");
}

// ---------------- Bootstrap ----------------
async function bootstrap() {
  initMap();
  STATE.manifest = await fetchManifest();
  updateMcpButton(STATE.manifest.mcp_configured);

  // Auto-detect GitHub Pages URL -> wire "GitHub 源码" link
  const ghBtn = document.getElementById("btnGithubRepo");
  if (ghBtn) {
    const h = window.location.hostname;
    if (h.endsWith(".github.io")) {
      const user = h.split(".")[0];
      const repo = window.location.pathname.split("/").filter(Boolean)[0] || "";
      ghBtn.href = repo ? `https://github.com/${user}/${repo}` : `https://github.com/${user}`;
      ghBtn.style.display = "inline-block";
    }
  }

  const tabsEl = document.getElementById("cityTabs");
  tabsEl.innerHTML = (STATE.manifest.cities || [])
    .map((c) => {
      const dot = c.status === "live_real_data" ? "dot-live" : "dot-topo";
      return `<button class="city-tab" data-city="${c.city_id}"><span class="status-dot ${dot}"></span>${c.name}</button>`;
    })
    .join("");

  tabsEl.addEventListener("click", (e) => {
    const btn = e.target.closest(".city-tab");
    if (btn) loadCity(btn.dataset.city);
  });

  document.querySelectorAll(".panel-tab").forEach((t) => {
    t.addEventListener("click", () => {
      document.querySelectorAll(".panel-tab").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      document.getElementById("tabDiag").classList.toggle("hidden", t.dataset.tab !== "diag");
      document.getElementById("tabSim").classList.toggle("hidden", t.dataset.tab !== "sim");
    });
  });

  document.getElementById("basemapSelect").addEventListener("change", (e) => {
    setBasemap(e.target.value);
    drawBlocksLayer();
  });
  document.getElementById("opacitySlider").addEventListener("input", (e) => {
    STATE.blockOpacity = (+e.target.value) / 100;
    if (STATE.blocksLayer) {
      STATE.blocksLayer.setStyle((feat) => {
        const p = feat.properties;
        return { fillOpacity: p.q === "Q4_Low_Background" ? Math.max(0.14, STATE.blockOpacity * 0.35) : STATE.blockOpacity };
      });
    }
  });

  document.getElementById("layerGrid").addEventListener("click", (e) => {
    const btn = e.target.closest(".layer-btn");
    if (btn) setLayerMode(btn.dataset.layer);
  });
  document.getElementById("toggleCorridors").addEventListener("change", (e) => {
    STATE.showCorridors = e.target.checked;
    drawCorridorsLayer();
  });

  [
    ["slTrkEv", "valTrkEv", "%"],
    ["slPcEv", "valPcEv", "%"],
    ["slLezRad", "valLezRad", " km"],
    ["slLezCut", "valLezCut", "%"],
    ["slDivert", "valDivert", "%"],
  ].forEach(([sid, vid, suf]) => {
    document.getElementById(sid).addEventListener("input", (e) => {
      document.getElementById(vid).textContent = `${e.target.value}${suf}`;
    });
  });

  document.getElementById("btnRunSim").addEventListener("click", () => runSimulation(true));
  document.getElementById("btnResetSim").addEventListener("click", () => {
    if (STATE.summary?.default_policy) setSliders(STATE.summary.default_policy);
    runSimulation(true);
  });

  document.getElementById("btnProbeAgent").addEventListener("click", () => {
    const p = STATE.selectedBlock;
    if (!p) return;
    askAgent(`针对${STATE.summary.name}街区 ${p.id || p.block_id}（${p.aoi || "核心街区"}）制定降暴露微更新与低排放区推演方案，并调用千舆 MCP 生成踏勘地图`);
  });

  document.getElementById("btnCompare").addEventListener("click", openCompareModal);
  document.getElementById("btnMcpModal").addEventListener("click", () => document.getElementById("modalMcp").classList.add("open"));

  document.getElementById("btnSaveMcpKey").addEventListener("click", async () => {
    const out = document.getElementById("mcpTestOut");
    out.style.display = "block";
    if (STATE.staticMode) {
      out.textContent = "当前运行在 GitHub Pages 纯静态在线体验模式（无需后端与 Key 即可畅游全部实证与政策推演）。\n若需云端实时调用高德千舆 MCP 24 项接口，请在本地克隆仓库运行：\n  python3 backend/server.py --port 8788 --api-key <你的Key>";
      return;
    }
    const key = document.getElementById("mcpKeyInput").value.trim();
    out.textContent = "正在保存并连接高德千舆 MCP Server (tools/list)...";
    const cfg = await (await fetch("/api/config/key", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ api_key: key }) })).json();
    updateMcpButton(cfg.mcp_configured);
    const tst = await (await fetch("/api/mcp/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).json();
    out.textContent = JSON.stringify(tst, null, 2).slice(0, 1800);
  });

  document.getElementById("btnClearMcpKey").addEventListener("click", async () => {
    if (STATE.staticMode) return;
    document.getElementById("mcpKeyInput").value = "";
    await fetch("/api/config/key", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ api_key: "" }) });
    updateMcpButton(false);
    document.getElementById("mcpTestOut").style.display = "none";
  });

  document.getElementById("btnPersonalMap").addEventListener("click", () => {
    askAgent(`请为${STATE.summary?.name || "西安"}调用高德千舆 MCP personal_map 生成 Top5 高暴露热点街区的实地踏勘路线与二维码`);
  });

  document.getElementById("btnExport").addEventListener("click", async () => {
    let res;
    if (STATE.staticMode) {
      res = buildStaticReportMarkdown();
    } else {
      res = await (
        await fetch("/api/report/export", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ city_id: STATE.cityId, params: getSimParams() }),
        })
      ).json();
    }
    if (res.error) { alert(res.error); return; }
    const blob = new Blob([res.markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = res.filename;
    a.click();
    URL.revokeObjectURL(url);
  });

  document.querySelectorAll(".chip").forEach((c) => {
    c.addEventListener("click", () => askAgent(c.dataset.q));
  });
  document.getElementById("agentForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const inp = document.getElementById("agentInput");
    const v = inp.value;
    inp.value = "";
    askAgent(v);
  });

  await loadCity("xian");
}

bootstrap();
