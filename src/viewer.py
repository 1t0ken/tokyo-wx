"""Builds a clean, minimal 4-section interactive HTML dashboard in output/index.html."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def build_dashboard_html(report: dict[str, Any], out_html: str | Path) -> Path:
    """
    Generate a concise, low-text dashboard focused on 4 elements with a compact location switcher:
      1. 48h estimated snow depth (shown only when >= 1.0 cm)
      2. MSM 48h weather map (850T / 925T toggle)
      3. Hourly (1h) precipitation (rain=dark blue, sleet=light blue, snow=purple) & snow depth graph
      4. GFS 7-day weekly forecast (weather, precip, snow, high/low temp)
    """
    out_html = Path(out_html)
    out_html.parent.mkdir(parents=True, exist_ok=True)

    msm_model = (report.get("models") or {}).get("msm") or {}
    gfs_model = (report.get("models") or {}).get("gfs") or {}

    locations = report.get("locations") or {}
    if not locations:
        locations = {
            "tokyo": {
                "id": "tokyo",
                "label": "東京・大手町",
                "hourly_48h": report.get("hourly_48h"),
                "weekly_gfs": report.get("weekly_gfs") or [],
            }
        }

    slim_payload = {
        "generated_at_utc": report.get("generated_at_utc"),
        "msm_cycle_id": msm_model.get("cycle_id"),
        "gfs_cycle_id": gfs_model.get("cycle_id"),
        "msm_steps": [
            {
                "valid_utc": s["valid_utc"],
                "lead_hours": s["lead_hours"],
                "map_images": {
                    k: v for k, v in (s.get("map_images") or {}).items()
                    if k in ("t850", "t925")
                },
                "snow_depth_cm": (s.get("tokyo_point") or {}).get("snow_depth_cm", 0.0),
                "new_snow_cm": (s.get("tokyo_point") or {}).get("new_snow_cm", 0.0),
            }
            for s in (msm_model.get("steps") or [])
        ],
        "location_order": list(locations.keys()),
        "locations": locations,
    }
    data_json = json.dumps(slim_payload, ensure_ascii=False).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>❄️</text></svg>" />
  <title>tokyo-wx</title>
  <style>
    :root {{
      --bg: #0b1120;
      --surface: #111827;
      --card: #172033;
      --border: #263449;
      --fg: #f1f5f9;
      --muted: #94a3b8;
      --rain: #1d4ed8;
      --sleet: #38bdf8;
      --snow: #a855f7;
      --depth: #f472b6;
      --warm: #fb923c;
      --cold: #60a5fa;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif;
      background: var(--bg);
      color: var(--fg);
      line-height: 1.4;
    }}
    .wrap {{ max-width: 980px; margin: 0 auto; padding: 16px 14px 36px; }}
    .topbar {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
      margin-bottom: 14px;
    }}
    .topbar h1 {{ margin: 0; font-size: 18px; font-weight: 700; letter-spacing: 0.01em; }}
    .topbar-right {{ display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }}
    .updated {{ font-size: 11.5px; color: var(--muted); font-variant-numeric: tabular-nums; }}

    .section {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
      margin-bottom: 14px;
    }}
    .sec-head {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 8px; margin-bottom: 10px;
    }}
    .sec-title {{ font-size: 13px; font-weight: 700; color: #cbd5e1; letter-spacing: 0.02em; }}

    /* Compact segmented buttons (location & 850T/925T) */
    .seg {{
      display: inline-flex; gap: 3px;
      background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 3px;
    }}
    .seg-btn {{
      border: none; background: transparent; color: var(--muted);
      padding: 5px 11px; border-radius: 6px; cursor: pointer;
      font-size: 12px; font-weight: 700; transition: all 0.12s;
    }}
    .seg-btn.active[data-layer="t850"] {{ background: #1d4ed8; color: #fff; }}
    .seg-btn.active[data-layer="t925"] {{ background: #0d9488; color: #fff; }}
    .seg-btn.active[data-loc] {{ background: #6d28d9; color: #fff; }}

    /* ① 48h Snow Banner (shown only when >= 1cm) */
    .snow-hero {{
      display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 10px;
      background: linear-gradient(135deg, rgba(49,24,78,0.88), rgba(23,32,51,0.96));
      border: 1px solid #7c3aed;
      border-radius: 12px;
      padding: 14px 18px;
      margin-bottom: 14px;
    }}
    .snow-hero-label {{ font-size: 12.5px; color: #ddd6fe; font-weight: 600; }}
    .snow-hero-val {{
      font-size: 28px; font-weight: 800; color: #ffffff;
      font-variant-numeric: tabular-nums; letter-spacing: -0.01em;
    }}
    .snow-hero-max {{ font-size: 15px; font-weight: 600; color: #c4b5fd; margin-left: 6px; }}

    /* ② MSM 48h Map */
    .map-frame {{
      background: #fff; border-radius: 8px; overflow: hidden;
    }}
    .map-frame img {{ width: 100%; height: auto; display: block; }}
    .map-ctrl {{
      display: flex; align-items: center; gap: 8px; margin-top: 10px;
    }}
    .icon-btn {{
      background: var(--surface); color: var(--fg); border: 1px solid var(--border);
      padding: 5px 10px; border-radius: 6px; cursor: pointer; font-size: 12.5px; font-weight: 600;
    }}
    .icon-btn:hover {{ background: #1e293b; }}
    .map-ctrl input[type=range] {{ flex: 1; accent-color: #38bdf8; }}
    .time-readout {{
      font-size: 13px; font-weight: 700; color: #e2e8f0;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-variant-numeric: tabular-nums; min-width: 108px; text-align: right;
    }}

    /* ③ Hourly 1h Chart */
    .legend {{
      display: flex; flex-wrap: wrap; align-items: center; gap: 12px; font-size: 11.5px; color: var(--muted);
    }}
    .legend-item {{ display: inline-flex; align-items: center; gap: 5px; }}
    .dot {{ width: 9px; height: 9px; border-radius: 2px; display: inline-block; }}
    .line-swatch {{ width: 14px; height: 2.5px; border-radius: 2px; display: inline-block; background: var(--depth); }}
    .chart-wrap {{ position: relative; width: 100%; height: 272px; }}
    .chart-wrap canvas {{ width: 100%; height: 100%; display: block; cursor: crosshair; }}
    .tooltip {{
      position: absolute; pointer-events: none; display: none;
      background: rgba(15, 23, 42, 0.94); border: 1px solid #475569;
      color: #f8fafc; padding: 6px 10px; border-radius: 8px;
      font-size: 12px; white-space: nowrap; z-index: 10;
      box-shadow: 0 6px 18px rgba(0,0,0,0.45);
      font-variant-numeric: tabular-nums;
    }}

    /* ④ Weekly GFS Forecast */
    .week-grid {{
      display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 8px;
    }}
    @media (max-width: 680px) {{
      .week-grid {{ grid-template-columns: repeat(7, minmax(96px, 1fr)); overflow-x: auto; padding-bottom: 4px; }}
    }}
    .day-card {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
      padding: 10px 6px; text-align: center;
      display: flex; flex-direction: column; align-items: center; gap: 6px;
    }}
    .day-card.has-snow {{ border-color: #7c3aed; background: rgba(49, 24, 78, 0.35); }}
    .day-date {{ font-size: 12px; font-weight: 700; color: #e2e8f0; }}
    .wd-sat {{ color: #60a5fa; }}
    .wd-sun {{ color: #f87171; }}
    .day-icon {{ font-size: 24px; line-height: 1.1; }}
    .day-w {{ font-size: 11px; color: var(--muted); }}
    .day-temp {{ font-size: 12.5px; font-weight: 700; font-variant-numeric: tabular-nums; }}
    .t-hi {{ color: var(--warm); }}
    .t-lo {{ color: var(--cold); }}
    .day-metrics {{
      width: 100%; border-top: 1px solid var(--border); padding-top: 6px;
      display: flex; flex-direction: column; gap: 2px;
      font-size: 11.5px; font-variant-numeric: tabular-nums;
    }}
    .m-precip {{ color: #93c5fd; }}
    .m-snow {{ color: #d8b4fe; font-weight: 700; }}
    .m-zero {{ color: #475569; }}

    footer {{
      margin-top: 16px; font-size: 10.5px; color: #64748b; text-align: center;
    }}
    footer a {{ color: #64748b; }}
  </style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <h1>tokyo-wx</h1>
    <div class="topbar-right">
      <div class="seg" id="loc-seg"></div>
      <div class="updated" id="updated-at"></div>
    </div>
  </div>

  <!-- ① 48時間推定積雪（≧1cmの時だけ表示） -->
  <div id="snow-hero" class="snow-hero" style="display:none;">
    <div class="snow-hero-label" id="hero-label">48時間 推定積雪</div>
    <div>
      <span class="snow-hero-val" id="hero-peak"></span>
      <span class="snow-hero-max" id="hero-max"></span>
    </div>
  </div>

  <!-- ② 天気図（MSM 48時間のみ・850T / 925T 切替） -->
  <section class="section">
    <div class="sec-head">
      <div class="sec-title">天気図（MSM 48h）</div>
      <div class="seg" id="layer-seg" title="キー 1 / 2 で切替">
        <button class="seg-btn active" data-layer="t850">850T</button>
        <button class="seg-btn" data-layer="t925">925T</button>
      </div>
    </div>
    <div class="map-frame">
      <img id="msm-img" alt="MSM 48h Weather Map" />
    </div>
    <div class="map-ctrl">
      <button class="icon-btn" id="play-btn">▶</button>
      <button class="icon-btn" id="prev-btn">◀</button>
      <input type="range" id="time-slider" min="0" max="0" value="0" />
      <button class="icon-btn" id="next-btn">▶</button>
      <span class="time-readout" id="time-label">--/-- --:--</span>
    </div>
  </section>

  <!-- ③ 降水推移 / 1h（横軸: 時間h / 左縦軸: 降水量mm / 右縦軸: 総積雪量cm） -->
  <section class="section">
    <div class="sec-head">
      <div class="sec-title" id="chart-title">降水推移 / 1h（48h）</div>
      <div class="legend">
        <span class="legend-item"><span class="dot" style="background:var(--rain);"></span>雨</span>
        <span class="legend-item"><span class="dot" style="background:var(--sleet);"></span>みぞれ</span>
        <span class="legend-item"><span class="dot" style="background:var(--snow);"></span>雪</span>
        <span class="legend-item"><span class="line-swatch"></span>総積雪 (cm)</span>
      </div>
    </div>
    <div class="chart-wrap" id="chart-wrap">
      <canvas id="hourly-canvas"></canvas>
      <div class="tooltip" id="chart-tip"></div>
    </div>
  </section>

  <!-- ④ 週間予報（GFS） -->
  <section class="section">
    <div class="sec-head">
      <div class="sec-title" id="week-title">週間予報（GFS）</div>
    </div>
    <div class="week-grid" id="week-grid"></div>
  </section>

  <footer>
    気象庁 MSM: <a href="http://database.rish.kyoto-u.ac.jp" target="_blank" rel="noopener">京都大学生存圏研究所 RISH</a> / NOAA GFS 0.25° (AWS Open Data)
  </footer>
</div>

<script>
const DATA = {data_json};

function toJST(iso) {{
  const d = new Date(iso);
  return new Date(d.getTime() + 9 * 3600 * 1000);
}}

function fmtMDHM(iso) {{
  if (!iso) return '-';
  const j = toJST(iso);
  const mm = String(j.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(j.getUTCDate()).padStart(2, '0');
  const hh = String(j.getUTCHours()).padStart(2, '0');
  const mi = String(j.getUTCMinutes()).padStart(2, '0');
  return `${{mm}}/${{dd}} ${{hh}}:${{mi}}`;
}}

function fmtCycle(cid) {{
  // "YYYYMMDD_HHMMZ" -> "MM/DD HH時" (JST)
  const m = /^(\\d{{4}})(\\d{{2}})(\\d{{2}})_(\\d{{2}})(\\d{{2}})Z$/.exec(cid || '');
  if (!m) return '-';
  const j = toJST(`${{m[1]}}-${{m[2]}}-${{m[3]}}T${{m[4]}}:${{m[5]}}:00Z`);
  return `${{String(j.getUTCMonth() + 1).padStart(2, '0')}}/${{String(j.getUTCDate()).padStart(2, '0')}} ${{String(j.getUTCHours()).padStart(2, '0')}}時`;
}}
document.getElementById('updated-at').textContent =
  `更新 ${{fmtMDHM(DATA.generated_at_utc)}} JST ・ 初期値 MSM ${{fmtCycle(DATA.msm_cycle_id)}} / GFS ${{fmtCycle(DATA.gfs_cycle_id)}}`;

// Location switcher setup
const locOrder = DATA.location_order || Object.keys(DATA.locations || {{}});
const locations = DATA.locations || {{}};
let savedLoc = null;
try {{ savedLoc = localStorage.getItem('tsw_loc'); }} catch (e) {{}}
let currentLocId = (savedLoc && locations[savedLoc]) ? savedLoc : (locOrder[0] || 'tokyo');

const locSegEl = document.getElementById('loc-seg');
if (locOrder.length > 1) {{
  locSegEl.innerHTML = locOrder.map(id => {{
    const loc = locations[id];
    return `<button class="seg-btn ${{id === currentLocId ? 'active' : ''}}" data-loc="${{id}}">${{loc.label}}</button>`;
  }}).join('');
  locSegEl.querySelectorAll('.seg-btn').forEach(btn => {{
    btn.addEventListener('click', () => setLocation(btn.dataset.loc));
  }});
}} else {{
  locSegEl.style.display = 'none';
}}

// ② MSM 48h 天気図
const msmSteps = DATA.msm_steps || [];
let currentLayer = 't850';
let currentIdx = 0;
let playTimer = null;

if (msmSteps.length) {{
  let bestScore = 0;
  msmSteps.forEach((s, i) => {{
    const sc = (s.new_snow_cm || 0) * 4 + (s.snow_depth_cm || 0) * 0.5;
    if (sc > bestScore) {{
      bestScore = sc;
      currentIdx = i;
    }}
  }});
}}

const slider = document.getElementById('time-slider');
slider.max = Math.max(0, msmSteps.length - 1);

function renderMap() {{
  if (!msmSteps.length) return;
  const s = msmSteps[currentIdx];
  slider.value = currentIdx;
  const src = (s.map_images && s.map_images[currentLayer]) || (s.map_images && s.map_images.t850) || '';
  if (src) document.getElementById('msm-img').src = src;
  document.getElementById('time-label').textContent = fmtMDHM(s.valid_utc);
}}

function setLayer(layer) {{
  currentLayer = layer;
  document.querySelectorAll('#layer-seg .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.layer === layer));
  renderMap();
}}

document.querySelectorAll('#layer-seg .seg-btn').forEach(btn => {{
  btn.addEventListener('click', () => setLayer(btn.dataset.layer));
}});
slider.addEventListener('input', e => {{
  currentIdx = parseInt(e.target.value, 10);
  renderMap();
}});
document.getElementById('prev-btn').addEventListener('click', () => {{
  if (!msmSteps.length) return;
  currentIdx = (currentIdx - 1 + msmSteps.length) % msmSteps.length;
  renderMap();
}});
document.getElementById('next-btn').addEventListener('click', () => {{
  if (!msmSteps.length) return;
  currentIdx = (currentIdx + 1) % msmSteps.length;
  renderMap();
}});
document.getElementById('play-btn').addEventListener('click', () => {{
  const btn = document.getElementById('play-btn');
  if (playTimer) {{
    clearInterval(playTimer);
    playTimer = null;
    btn.textContent = '▶';
  }} else {{
    btn.textContent = '⏸';
    playTimer = setInterval(() => {{
      if (!msmSteps.length) return;
      currentIdx = (currentIdx + 1) % msmSteps.length;
      renderMap();
    }}, 650);
  }}
}});
document.addEventListener('keydown', e => {{
  if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;
  if (e.key === '1') setLayer('t850');
  else if (e.key === '2') setLayer('t925');
  else if (e.key === 'ArrowLeft' && msmSteps.length) {{
    currentIdx = (currentIdx - 1 + msmSteps.length) % msmSteps.length;
    renderMap();
  }} else if (e.key === 'ArrowRight' && msmSteps.length) {{
    currentIdx = (currentIdx + 1) % msmSteps.length;
    renderMap();
  }}
}});

renderMap();

// ③ 降水推移 / 1h グラフ（Canvas）
const canvas = document.getElementById('hourly-canvas');
const tip = document.getElementById('chart-tip');
let activeHours = [];
let hoverIdx = -1;
let chartGeom = null;

const PHASE_COLOR = {{
  rain: '#1d4ed8',
  sleet: '#38bdf8',
  snow: '#a855f7',
  none: '#334155',
}};
const PHASE_JA = {{
  rain: '雨',
  sleet: 'みぞれ',
  snow: '雪',
  none: '降水なし',
}};

function drawHourlyChart() {{
  const wrap = document.getElementById('chart-wrap');
  const dpr = Math.max(1, window.devicePixelRatio || 1);
  const W = wrap.clientWidth || 700;
  const H = wrap.clientHeight || 250;
  canvas.width = Math.round(W * dpr);
  canvas.height = Math.round(H * dpr);
  const ctx = canvas.getContext('2d');
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, W, H);

  const hours = activeHours;
  if (!hours.length) {{
    ctx.fillStyle = '#64748b';
    ctx.font = '13px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('データなし', W / 2, H / 2);
    return;
  }}

  const pad = {{ top: 22, right: 46, bottom: 52, left: 42 }};
  const cw = W - pad.left - pad.right;
  const ch = H - pad.top - pad.bottom;
  const n = hours.length;
  const slotW = cw / n;
  const barW = Math.max(3, slotW * 0.72);

  const rawMaxP = Math.max(...hours.map(h => h.precip_mm), 0);
  const rawMaxD = Math.max(...hours.map(h => h.snow_depth_cm), 0);
  const maxP = Math.max(2, Math.ceil((rawMaxP * 1.2) / 2) * 2);
  const maxD = Math.max(4, Math.ceil((rawMaxD * 1.25) / 4) * 4);

  chartGeom = {{ pad, cw, ch, n, slotW, W, H }};

  ctx.strokeStyle = 'rgba(148, 163, 184, 0.16)';
  ctx.lineWidth = 1;
  ctx.font = '11px ui-monospace, SFMono-Regular, Menlo, monospace';
  for (let i = 0; i <= 4; i++) {{
    const y = pad.top + ch * (1 - i / 4);
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(pad.left + cw, y);
    ctx.stroke();

    const pVal = (maxP * i / 4);
    ctx.fillStyle = '#93c5fd';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    ctx.fillText(pVal.toFixed(maxP <= 4 ? 1 : 0), pad.left - 6, y);

    const dVal = (maxD * i / 4);
    ctx.fillStyle = '#f472b6';
    ctx.textAlign = 'left';
    ctx.fillText(dVal.toFixed(0), pad.left + cw + 6, y);
  }}

  ctx.font = '10.5px sans-serif';
  ctx.textBaseline = 'bottom';
  ctx.fillStyle = '#93c5fd';
  ctx.textAlign = 'right';
  ctx.fillText('mm', pad.left - 4, pad.top - 6);
  ctx.fillStyle = '#f472b6';
  ctx.textAlign = 'left';
  ctx.fillText('cm', pad.left + cw + 4, pad.top - 6);

  for (let i = 0; i < n; i++) {{
    const h = hours[i];
    const x = pad.left + i * slotW + (slotW - barW) / 2;
    const bh = (h.precip_mm / maxP) * ch;
    if (h.precip_mm >= 0.05) {{
      ctx.fillStyle = PHASE_COLOR[h.phase] || PHASE_COLOR.rain;
      ctx.globalAlpha = hoverIdx === i ? 1.0 : 0.88;
      ctx.fillRect(x, pad.top + ch - bh, barW, bh);
      ctx.globalAlpha = 1.0;
    }}
  }}

  const hasAnyDepth = hours.some(h => h.snow_depth_cm > 0);
  if (hasAnyDepth) {{
    ctx.beginPath();
    for (let i = 0; i < n; i++) {{
      const cx = pad.left + (i + 0.5) * slotW;
      const cy = pad.top + ch - (hours[i].snow_depth_cm / maxD) * ch;
      if (i === 0) ctx.moveTo(cx, cy);
      else ctx.lineTo(cx, cy);
    }}
    ctx.strokeStyle = '#f472b6';
    ctx.lineWidth = 2.4;
    ctx.lineJoin = 'round';
    ctx.stroke();

    ctx.lineTo(pad.left + (n - 0.5) * slotW, pad.top + ch);
    ctx.lineTo(pad.left + 0.5 * slotW, pad.top + ch);
    ctx.closePath();
    ctx.fillStyle = 'rgba(244, 114, 182, 0.12)';
    ctx.fill();

    let pkI = 0;
    for (let i = 1; i < n; i++) {{
      if (hours[i].snow_depth_cm > hours[pkI].snow_depth_cm) pkI = i;
    }}
    if (hours[pkI].snow_depth_cm >= 0.5) {{
      const px = pad.left + (pkI + 0.5) * slotW;
      const py = pad.top + ch - (hours[pkI].snow_depth_cm / maxD) * ch;
      ctx.beginPath();
      ctx.arc(px, py, 3.8, 0, Math.PI * 2);
      ctx.fillStyle = '#f472b6';
      ctx.fill();
      ctx.strokeStyle = '#0b1120';
      ctx.lineWidth = 1.5;
      ctx.stroke();

      ctx.font = 'bold 11px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillStyle = '#fbcfe8';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText(`${{hours[pkI].snow_depth_cm.toFixed(1)}}cm`, px, Math.max(pad.top + 10, py - 6));
    }}
  }}

  // Row label for MSM bias-corrected surface temperature on far left
  ctx.font = '9.5px sans-serif';
  ctx.fillStyle = '#64748b';
  ctx.textAlign = 'right';
  ctx.textBaseline = 'top';
  ctx.fillText('補正', pad.left - 6, pad.top + ch + 20);

  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  let lastDate = '';
  for (let i = 0; i < n; i++) {{
    const j = toJST(hours[i].valid_utc);
    const hr = j.getUTCHours();
    if (hr % 6 === 0) {{
      const cx = pad.left + (i + 0.5) * slotW;
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.25)';
      ctx.beginPath();
      ctx.moveTo(cx, pad.top + ch);
      ctx.lineTo(cx, pad.top + ch + 4);
      ctx.stroke();

      ctx.font = '10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillStyle = '#94a3b8';
      ctx.fillText(`${{String(hr).padStart(2, '0')}}h`, cx, pad.top + ch + 5);

      const dispT = hours[i].t2m_est_c != null ? hours[i].t2m_est_c : hours[i].t_sfc_c;
      if (dispT != null) {{
        const ts = Number(dispT);
        ctx.font = '600 10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillStyle = ts <= 0.5 ? '#d8b4fe' : (ts <= 2.2 ? '#38bdf8' : '#cbd5e1');
        ctx.fillText(`${{ts.toFixed(1)}}℃`, cx, pad.top + ch + 19);
      }}

      const dKey = `${{j.getUTCMonth() + 1}}/${{j.getUTCDate()}}`;
      if (hr === 0 || lastDate === '') {{
        ctx.font = '10px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillStyle = '#94a3b8';
        ctx.fillText(dKey, cx, pad.top + ch + 35);
        lastDate = dKey;
      }}
    }}
  }}

  if (hoverIdx >= 0 && hoverIdx < n) {{
    const cx = pad.left + (hoverIdx + 0.5) * slotW;
    ctx.strokeStyle = 'rgba(226, 232, 240, 0.55)';
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(cx, pad.top);
    ctx.lineTo(cx, pad.top + ch);
    ctx.stroke();
    ctx.setLineDash([]);
  }}
}}

function snapMapToUtc(iso) {{
  if (!msmSteps.length) return;
  const targetMs = new Date(iso).getTime();
  let bestI = 0;
  let bestDiff = Infinity;
  msmSteps.forEach((s, i) => {{
    const diff = Math.abs(new Date(s.valid_utc).getTime() - targetMs);
    if (diff < bestDiff) {{
      bestDiff = diff;
      bestI = i;
    }}
  }});
  currentIdx = bestI;
  renderMap();
}}

canvas.addEventListener('mousemove', e => {{
  if (!chartGeom || !activeHours.length) return;
  const rect = canvas.getBoundingClientRect();
  const x = e.clientX - rect.left;
  const idx = Math.floor((x - chartGeom.pad.left) / chartGeom.slotW);
  if (idx < 0 || idx >= activeHours.length) {{
    hoverIdx = -1;
    tip.style.display = 'none';
    drawHourlyChart();
    return;
  }}
  hoverIdx = idx;
  const h = activeHours[idx];
  const ph = PHASE_JA[h.phase] || '';
  const pCol = PHASE_COLOR[h.phase] || '#94a3b8';
  let tStr = '';
  if (h.t2m_est_c != null) {{
    const rangeStr = (h.t2m_low_c != null && h.t2m_high_c != null)
      ? ` <span style="color:#94a3b8;">(${{Number(h.t2m_low_c).toFixed(1)}}〜${{Number(h.t2m_high_c).toFixed(1)}}℃)</span>`
      : '';
    const phyStr = h.t_sfc_c != null
      ? ` &nbsp;<span style="color:#64748b;">物理 ${{Number(h.t_sfc_c).toFixed(1)}}℃</span>`
      : '';
    tStr = ` &nbsp;<span style="color:#e2e8f0;">補正 ${{Number(h.t2m_est_c).toFixed(1)}}℃</span>${{rangeStr}}${{phyStr}}`;
  }} else if (h.t_sfc_c != null) {{
    tStr = ` &nbsp;<span style="color:#cbd5e1;">推定 ${{Number(h.t_sfc_c).toFixed(1)}}℃</span>`;
  }}
  tip.innerHTML =
    `<strong>${{fmtMDHM(h.valid_utc)}}</strong> &nbsp;` +
    `<span style="color:${{pCol}}; font-weight:700;">${{h.precip_mm.toFixed(1)}}mm (${{ph}})</span> &nbsp;` +
    `<span style="color:#f472b6;">積雪 ${{h.snow_depth_cm.toFixed(1)}}cm</span>` + tStr;
  tip.style.display = 'block';
  const tipX = Math.min(rect.width - tip.offsetWidth - 6, Math.max(6, x + 10));
  tip.style.left = `${{tipX}}px`;
  tip.style.top = '6px';
  drawHourlyChart();
}});

canvas.addEventListener('mouseleave', () => {{
  hoverIdx = -1;
  tip.style.display = 'none';
  drawHourlyChart();
}});

canvas.addEventListener('click', () => {{
  if (hoverIdx >= 0 && hoverIdx < activeHours.length) {{
    snapMapToUtc(activeHours[hoverIdx].valid_utc);
  }}
}});

function renderLocationViews() {{
  const loc = locations[currentLocId] || locations[locOrder[0]] || {{}};
  const hourly = loc.hourly_48h || null;
  const weekly = loc.weekly_gfs || [];
  const label = loc.label || '';

  // ① 48時間推定積雪（≧1cmの時だけ表示）
  const heroEl = document.getElementById('snow-hero');
  if (hourly && hourly.peak_depth_cm >= 1.0) {{
    heroEl.style.display = 'flex';
    document.getElementById('hero-label').textContent = `48時間 推定積雪（${{label}}）`;
    document.getElementById('hero-peak').textContent = `${{hourly.peak_depth_cm.toFixed(1)}}cm`;
    document.getElementById('hero-max').textContent = `（最大${{hourly.cold_potential_cm.toFixed(1)}}cm）`;
  }} else {{
    heroEl.style.display = 'none';
  }}

  // ③ 降水推移 / 1h
  document.getElementById('chart-title').textContent = `降水推移 / 1h（48h・${{label}}）`;
  activeHours = (hourly && hourly.hours) ? hourly.hours : [];
  hoverIdx = -1;
  tip.style.display = 'none';
  drawHourlyChart();

  // ④ 週間予報（GFS）
  document.getElementById('week-title').textContent = `週間予報（GFS・${{label}}）`;
  const weekEl = document.getElementById('week-grid');
  weekEl.innerHTML = weekly.map(d => {{
    const wdCls = d.weekday_ja === '土' ? 'wd-sat' : (d.weekday_ja === '日' ? 'wd-sun' : '');
    const hi = d.tmax_c != null ? `${{Math.round(d.tmax_c)}}℃` : '-';
    const lo = d.tmin_c != null ? `${{Math.round(d.tmin_c)}}℃` : '-';
    const pStr = d.precip_mm >= 0.5 ? `${{d.precip_mm.toFixed(0)}}mm` : '0mm';
    const hasSnow = d.snow_cm >= 0.5;
    const sStr = hasSnow ? `❄ ${{d.snow_cm.toFixed(1)}}cm` : '-';
    return `
      <div class="day-card ${{hasSnow ? 'has-snow' : ''}}">
        <div class="day-date">${{d.date_label}} <span class="${{wdCls}}">(${{d.weekday_ja}})</span></div>
        <div class="day-icon">${{d.weather_icon}}</div>
        <div class="day-w">${{d.weather_ja}}</div>
        <div class="day-temp"><span class="t-hi">${{hi}}</span> / <span class="t-lo">${{lo}}</span></div>
        <div class="day-metrics">
          <div class="${{d.precip_mm >= 0.5 ? 'm-precip' : 'm-zero'}}">☔ ${{pStr}}</div>
          <div class="${{hasSnow ? 'm-snow' : 'm-zero'}}">${{sStr}}</div>
        </div>
      </div>
    `;
  }}).join('');
}}

function setLocation(id) {{
  if (!locations[id]) return;
  currentLocId = id;
  try {{ localStorage.setItem('tsw_loc', id); }} catch (e) {{}}
  locSegEl.querySelectorAll('.seg-btn').forEach(b => b.classList.toggle('active', b.dataset.loc === id));
  renderLocationViews();
}}

window.addEventListener('resize', drawHourlyChart);
renderLocationViews();
</script>
</body>
</html>
"""
    out_html.write_text(html, encoding="utf-8")
    return out_html
