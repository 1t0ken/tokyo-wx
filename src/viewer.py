"""Builds a self-contained interactive HTML dashboard in output/index.html."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def build_dashboard_html(report: dict[str, Any], out_html: str | Path) -> Path:
    """Generate an interactive 1-week (168h) weather map & blended snow-depth watch dashboard HTML."""
    out_html = Path(out_html)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    report_json = json.dumps(report, ensure_ascii=False).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Tokyo Snow Watch — 1週間（168h）天気図・統合積雪推定</title>
  <style>
    :root {{
      --bg: #0b1120;
      --surface: #111827;
      --card: #1e293b;
      --border: #334155;
      --fg: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --teal: #14b8a6;
      --snow: #818cf8;
      --heavy: #f472b6;
      --ok: #34d399;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif;
      background: var(--bg);
      color: var(--fg);
      line-height: 1.5;
    }}
    .wrap {{ max-width: 1280px; margin: 0 auto; padding: 18px 16px 40px; }}
    header {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--border);
    }}
    h1 {{ margin: 0; font-size: 20px; display: flex; align-items: center; gap: 8px; }}
    .sub {{ font-size: 12px; color: var(--muted); }}
    .grid-cards {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
      gap: 12px; margin: 16px 0;
    }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px;
    }}
    .card-hero {{
      background: linear-gradient(135deg, rgba(30,41,59,0.96), rgba(49,24,78,0.88));
      border-color: #818cf8;
    }}
    .card-title {{ font-size: 12px; color: var(--muted); letter-spacing: 0.03em; }}
    .card-val {{ font-size: 24px; font-weight: 800; margin-top: 4px; font-variant-numeric: tabular-nums; }}
    .card-unit {{ font-size: 13px; font-weight: 600; color: var(--muted); margin-left: 3px; }}
    .badge {{
      display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700;
    }}
    .lvl-0 {{ background: #334155; color: #cbd5e1; }}
    .lvl-1 {{ background: #0369a1; color: #e0f2fe; }}
    .lvl-2 {{ background: #4f46e5; color: #eef2ff; }}
    .lvl-3 {{ background: #be185d; color: #fdf2f8; }}
    .regime-blend {{
      display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700;
      background: rgba(244,114,182,0.18); border: 1px solid #f472b6; color: #fbcfe8;
    }}
    .regime-gfs {{
      display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700;
      background: rgba(56,189,248,0.18); border: 1px solid #38bdf8; color: #bae6fd;
    }}
    .peak-pill {{
      display: inline-block; padding: 4px 12px; border-radius: 999px;
      background: rgba(99,102,241,0.2); border: 1px solid #818cf8; color: #e0e7ff;
      font-size: 12.5px; font-weight: 700;
    }}
    .toolbar-row {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 10px; margin-bottom: 10px;
    }}
    .tabs {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .tab-btn, .layer-btn, .range-btn, .tbl-btn {{
      background: var(--surface); color: var(--fg); border: 1px solid var(--border);
      padding: 6px 12px; border-radius: 8px; cursor: pointer; font-size: 12.5px; font-weight: 600;
      transition: background 0.12s, border-color 0.12s;
    }}
    .tab-btn.active {{ background: #0284c7; border-color: #38bdf8; color: #fff; }}
    .range-btn.active {{ background: #4f46e5; border-color: #818cf8; color: #fff; }}
    .tbl-btn.active {{ background: #0f766e; border-color: #14b8a6; color: #fff; }}
    .layer-group {{
      display: inline-flex; align-items: center; gap: 4px;
      background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 3px;
    }}
    .layer-label {{ font-size: 12px; color: var(--muted); padding: 0 6px; }}
    .layer-btn {{ border: none; padding: 5px 10px; border-radius: 7px; font-size: 12px; }}
    .layer-btn.active[data-layer="t850"] {{ background: #1d4ed8; color: #fff; }}
    .layer-btn.active[data-layer="t925"] {{ background: #0d9488; color: #fff; }}
    .layer-btn.active[data-layer="both"] {{ background: #6d28d9; color: #fff; }}
    .controls {{
      display: flex; flex-wrap: wrap; align-items: center; gap: 9px;
      background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
      padding: 10px 14px; margin-bottom: 12px;
    }}
    .controls input[type=range] {{ flex: 1; min-width: 180px; accent-color: var(--accent); }}
    .btn {{
      background: #1e293b; color: #f8fafc; border: 1px solid #475569;
      padding: 6px 11px; border-radius: 6px; cursor: pointer; font-size: 12.5px;
    }}
    .btn:hover {{ background: #334155; }}
    .blend-strip {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 10px; background: rgba(30,41,59,0.85); border: 1px solid var(--border);
      border-radius: 10px; padding: 9px 14px; margin-bottom: 12px; font-size: 12.5px;
    }}
    .map-grid {{ display: grid; grid-template-columns: 1fr; gap: 14px; }}
    .map-grid.split {{ grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); }}
    .map-box {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 10px;
    }}
    .map-box img {{ width: 100%; height: auto; border-radius: 6px; display: block; background: #fff; }}
    .map-meta {{
      display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px;
      font-size: 12px; color: var(--muted); margin-top: 8px;
    }}
    .msm-cutoff-box {{
      display: flex; flex-direction: column; justify-content: center; align-items: center;
      min-height: 280px; text-align: center; background: rgba(15,23,42,0.55);
      border: 1px dashed var(--border); border-radius: 8px; padding: 24px; color: var(--muted);
    }}
    .table-header-row {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
      margin-bottom: 8px;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 6px; }}
    th, td {{ padding: 7px 8px; border-bottom: 1px solid var(--border); text-align: left; }}
    th {{ color: var(--muted); font-weight: 600; background: rgba(15,23,42,0.6); }}
    tr.active-row {{ background: rgba(56,189,248,0.14); }}
    tr.cutoff-divider td {{ border-top: 2px dashed #38bdf8; }}
    .table-wrap {{ overflow-x: auto; }}
    .num {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }}
  </style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>❄️ Tokyo Snow Watch — 1週間（168時間）天気図・統合積雪推定</h1>
      <div class="sub" id="gen-time"></div>
    </div>
    <div id="header-peak-pill"></div>
  </header>

  <div class="grid-cards" id="summary-cards"></div>

  <div class="toolbar-row">
    <div class="tabs" id="view-tabs">
      <button class="tab-btn active" data-mode="split">GFS / MSM 並列比較</button>
      <button class="tab-btn" data-mode="msm">気象庁 MSM (〜48h)</button>
      <button class="tab-btn" data-mode="gfs">NOAA GFS (1週間)</button>
      <button class="tab-btn" data-mode="meteogram">1週間メテオグラム</button>
    </div>

    <div class="tabs" id="range-tabs">
      <button class="range-btn active" data-range="all">1週間全体 (〜168h)</button>
      <button class="range-btn" data-range="48h">〜48h (MSM70:GFS30)</button>
      <button class="range-btn" data-range="after48h">48h以降 (GFS100%)</button>
    </div>

    <div class="layer-group" id="layer-bar" title="キーボード 1 / 2 / 3 でも切替可能">
      <span class="layer-label">気温線:</span>
      <button class="layer-btn active" data-layer="t850">850hPa (850T)</button>
      <button class="layer-btn" data-layer="t925">925hPa (925T)</button>
      <button class="layer-btn" data-layer="both">両方重ね</button>
    </div>
  </div>

  <div class="controls" id="slider-bar">
    <button class="btn" id="play-btn">▶ 再生</button>
    <button class="btn" id="prev-btn">◀ 前</button>
    <input type="range" id="time-slider" min="0" max="0" value="0" />
    <button class="btn" id="next-btn">次 ▶</button>
    <button class="btn" id="peak-btn" style="display:none;">❄️ 積雪ピーク</button>
    <span id="regime-badge"></span>
    <span id="time-label" class="num" style="font-weight:700; min-width:165px; text-align:right;"></span>
  </div>

  <div id="blend-strip" class="blend-strip" style="display:none;"></div>
  <div id="main-stage"></div>

  <div class="card" style="margin-top:18px;">
    <div class="table-header-row">
      <div class="card-title" id="table-caption">1週間ステップ別 統合推移テーブル（行クリックで対象時刻へ移動）</div>
      <div class="tabs" id="table-mode-tabs">
        <button class="tbl-btn active" data-tbl="blended">統合推移 (MSM70:GFS30 → GFS100%)</button>
        <button class="tbl-btn" data-tbl="models">モデル別比較 (MSM / GFS)</button>
      </div>
    </div>
    <div class="table-wrap">
      <table>
        <thead id="step-thead"></thead>
        <tbody id="step-tbody"></tbody>
      </table>
    </div>
  </div>

  <footer style="margin-top:20px; padding-top:12px; border-top:1px solid var(--border); font-size:11.5px; color:var(--muted);">
    <div>※推定積雪深は数値予報メッシュの降水量・降雪継続時間・850T/925Tから雪比（SLR）・圧密・融解を近似した独自試算値です（気象庁公式の予想降雪量ではありません）。〜48時間は MSM 70% : GFS 30%、48時間以降は GFS 100% で推移を統合しています。</div>
    <div style="margin-top:4px;">・気象庁 MSM データ: これらのデータは京都大学生存圏研究所が運営する生存圏データベースによって収集・配布されたものです（<a href="http://database.rish.kyoto-u.ac.jp" target="_blank" rel="noopener" style="color:var(--accent);">http://database.rish.kyoto-u.ac.jp</a>）。</div>
    <div>・NOAA GFS (0.25°): NOAA Global Forecast System (NCEP) via AWS Registry of Open Data.</div>
  </footer>
</div>

<script>
const REPORT = {report_json};

function fmtJST(iso) {{
  if (!iso) return '-';
  const d = new Date(iso);
  const jst = new Date(d.getTime() + 9 * 3600 * 1000);
  const mm = String(jst.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(jst.getUTCDate()).padStart(2, '0');
  const hh = String(jst.getUTCHours()).padStart(2, '0');
  return `${{mm}}/${{dd}} ${{hh}}:00 JST`;
}}

function badgeHTML(lvl, label) {{
  return `<span class="badge lvl-${{lvl}}">${{label}}</span>`;
}}

function regimeBadgeHTML(step) {{
  if (!step) return '';
  if (step.is_within_48h && step.w_msm > 0) {{
    return `<span class="regime-blend">${{step.regime}}</span>`;
  }}
  return `<span class="regime-gfs">${{step.regime}}</span>`;
}}

document.getElementById('gen-time').textContent =
  `最終生成: ${{fmtJST(REPORT.generated_at_utc)}} (UTC: ${{REPORT.generated_at_utc}})`;

const models = REPORT.models || {{}};
const blended = REPORT.blended || null;
const cutoffIso = blended ? blended.cutoff_utc : null;

const bSum48 = blended && blended.summary ? blended.summary.within_48h : null;
const bSum7d = blended && blended.summary ? blended.summary.week_168h : null;
const bSumAfter = blended && blended.summary ? blended.summary.after_48h : null;

if (bSum48 && bSum7d) {{
  const p48 = bSum48.tokyo_point;
  const p7d = bSum7d.tokyo_point;
  const afterTxt = (bSumAfter && bSumAfter.tokyo_point.has_new_snow)
    ? `48h以降追加降雪あり (+${{bSumAfter.tokyo_point.cumulative_snowfall_cm.toFixed(1)}}cm)`
    : '48h以降追加降雪なし';
  document.getElementById('header-peak-pill').innerHTML =
    `<span class="peak-pill">統合48hピーク(MSM70:GFS30): ${{p48.peak_depth_cm.toFixed(1)}} cm（低温ブレ ${{p48.cold_potential_cm.toFixed(1)}} cm） | 1週間ピーク: ${{p7d.peak_depth_cm.toFixed(1)}} cm（${{afterTxt}}）</span>`;
}}

const cardsEl = document.getElementById('summary-cards');
const cardParts = [];

if (bSum48 && bSum7d) {{
  const p48 = bSum48.tokyo_point;
  const w48 = bSum48.central_23wards;
  const a48 = bSum48.tokyo_all;
  const p7d = bSum7d.tokyo_point;
  const pAfter = bSumAfter ? bSumAfter.tokyo_point : null;
  const peakTime48 = p48.peak_valid_utc ? fmtJST(p48.peak_valid_utc).replace(' JST', '') : '積雪なし';
  const afterLine = (pAfter && pAfter.has_new_snow)
    ? `<strong style="color:#38bdf8;">あり (+${{pAfter.cumulative_snowfall_cm.toFixed(1)}}cm / ピーク ${{pAfter.peak_depth_cm.toFixed(1)}}cm)</strong>`
    : 'なし (GFS 100%)';

  cardParts.push(`
    <div class="card card-hero">
      <div class="card-title">統合推定（〜48h: MSM 70% : GFS 30% → 48h〜: GFS 100%）</div>
      <div class="card-val">${{p48.peak_depth_cm.toFixed(1)}}<span class="card-unit">cm（48h都心 / 低温ブレ ${{p48.cold_potential_cm.toFixed(1)}}cm）</span></div>
      <div class="sub" style="margin-top:6px; color:#cbd5e1;">
        ピーク時刻: <strong>${{peakTime48}}</strong> / 降雪約<strong>${{p48.snow_duration_hours}}時間</strong><br/>
        1週間(168h)ピーク: <strong>${{p7d.peak_depth_cm.toFixed(1)}}cm</strong> / 48h以降追加降雪: ${{afterLine}}<br/>
        23区最大(48h): <strong>${{w48.peak_depth_cm.toFixed(1)}}cm</strong> / 多摩含む全域: <strong>${{a48.peak_depth_cm.toFixed(1)}}cm</strong>
      </div>
    </div>
  `);
}}

for (const m of ['msm', 'gfs']) {{
  const md = models[m];
  if (!md) continue;
  const sd = (md.snow_depth_summary && md.snow_depth_summary.tokyo_point) || {{ peak_depth_cm: 0, cold_potential_cm: 0, snow_duration_hours: 0, peak_valid_utc: null }};
  const sdW = (md.snow_depth_summary && md.snow_depth_summary.central_23wards) || {{ peak_depth_cm: 0 }};
  const coldCm = sd.cold_potential_cm != null ? sd.cold_potential_cm : (sd.peak_range_high_cm || 0);
  const maxLead = (md.steps && md.steps.length) ? md.steps[md.steps.length - 1].lead_hours : 48;
  const label = m === 'msm'
    ? `気象庁 MSM 単独（0〜${{maxLead}}h・重み70%）`
    : `NOAA GFS 単独（0〜${{maxLead}}h・〜48h 30% / 以降100%）`;
  const peakTimeStr = sd.peak_valid_utc ? fmtJST(sd.peak_valid_utc).replace(' JST', '') : '積雪なし';
  let extra48 = '';
  if (m === 'gfs' && md.steps) {{
    const d48 = Math.max(0, ...md.steps.filter(s => s.lead_hours <= 48).map(s => s.tokyo_point.snow_depth_cm || 0));
    extra48 = `48h内ピーク: <strong>${{d48.toFixed(1)}}cm</strong> / `;
  }}
  cardParts.push(`
    <div class="card">
      <div class="card-title">${{label}}</div>
      <div class="card-val">${{sd.peak_depth_cm.toFixed(1)}}<span class="card-unit">cm（低温ブレ ${{coldCm.toFixed(1)}}cm）</span></div>
      <div class="sub" style="margin-top:6px;">
        ${{extra48}}ピーク: <strong>${{peakTimeStr}}</strong> / 降雪約<strong>${{sd.snow_duration_hours}}時間</strong><br/>
        23区最大: ${{sdW.peak_depth_cm.toFixed(1)}}cm / 初期値: ${{md.cycle_id}}
      </div>
    </div>
  `);
}}

cardParts.push(`
  <div class="card">
    <div class="card-title">1週間統合・積雪推定ロジック（T2m不使用）</div>
    <div class="sub" style="margin-top:6px; color:var(--fg);">
      ・<strong>〜48h (3時間毎)</strong>: 高解像度MSM 70% + GFS 30% の重み付き平均で降水・850T・925Tを統合<br/>
      ・<strong>48h〜168h (6時間毎)</strong>: MSM範囲外のため GFS 100% へシームレス接続<br/>
      ・925T高度差補正(+3.15℃)＋850T安定度＋降水冷却＋圧密で積算
    </div>
  </div>
`);
cardsEl.innerHTML = cardParts.join('');

// Build master timeline from blended steps (or union of model steps as fallback)
const blendedByIso = {{}};
const allTimeline = [];
if (blended && blended.steps && blended.steps.length) {{
  for (const s of blended.steps) {{
    blendedByIso[s.valid_utc] = s;
    allTimeline.push(s.valid_utc);
  }}
}} else {{
  const timeSet = new Set();
  for (const m of Object.keys(models)) {{
    for (const s of models[m].steps || []) timeSet.add(s.valid_utc);
  }}
  allTimeline.push(...Array.from(timeSet).sort());
}}

function findStep(modelName, validIso) {{
  const md = models[modelName];
  if (!md) return null;
  return (md.steps || []).find(s => s.valid_utc === validIso) || null;
}}

let currentMode = 'split';
let currentRange = 'all';
let currentLayer = 't850';
let currentTableMode = 'blended';
let playTimer = null;

function getFilteredTimeline() {{
  if (currentRange === '48h' && cutoffIso) {{
    return allTimeline.filter(iso => iso <= cutoffIso);
  }}
  if (currentRange === 'after48h' && cutoffIso) {{
    return allTimeline.filter(iso => iso > cutoffIso);
  }}
  return allTimeline;
}}

function findPeakIso(list) {{
  let bestIso = list[0] || '';
  let bestScore = -1;
  for (const iso of list) {{
    let score = 0;
    const bs = blendedByIso[iso];
    if (bs) {{
      score = (bs.tokyo_point.new_snow_cm || 0) * 5 + (bs.tokyo_point.snow_depth_cm || 0) * 0.8 + bs.central_23wards.max_level * 4;
    }} else {{
      for (const m of ['msm', 'gfs']) {{
        const s = findStep(m, iso);
        if (s) score += (s.tokyo_point.new_snow_cm || 0) * 5 + (s.tokyo_point.snow_depth_cm || 0) * 0.5;
      }}
    }}
    if (score > bestScore && score >= 0.5) {{
      bestScore = score;
      bestIso = iso;
    }}
  }}
  return {{ iso: bestIso, hasPeak: bestScore >= 0.5 }};
}}

let activeTimeline = getFilteredTimeline();
const initPeak = findPeakIso(activeTimeline);
let currentIdx = initPeak.hasPeak ? Math.max(0, activeTimeline.indexOf(initPeak.iso)) : 0;

const slider = document.getElementById('time-slider');
const peakBtn = document.getElementById('peak-btn');

function syncSliderBounds() {{
  activeTimeline = getFilteredTimeline();
  slider.max = Math.max(0, activeTimeline.length - 1);
  if (currentIdx >= activeTimeline.length) currentIdx = Math.max(0, activeTimeline.length - 1);
  const pk = findPeakIso(activeTimeline);
  if (pk.hasPeak) {{
    const pIdx = activeTimeline.indexOf(pk.iso);
    peakBtn.style.display = 'inline-block';
    peakBtn.textContent = `❄️ 降雪ピーク (${{fmtJST(pk.iso).replace(' JST', '')}})`;
    peakBtn.onclick = () => window.jumpToIso(pk.iso);
  }} else {{
    peakBtn.style.display = 'none';
  }}
}}

function resolveStepImage(step, layer) {{
  if (!step) return null;
  if (step.map_images && step.map_images[layer]) return step.map_images[layer];
  return step.map_image || null;
}}

function renderStage() {{
  syncSliderBounds();
  const stage = document.getElementById('main-stage');
  const sliderBar = document.getElementById('slider-bar');
  const layerBar = document.getElementById('layer-bar');
  const rangeTabs = document.getElementById('range-tabs');
  const blendStrip = document.getElementById('blend-strip');

  if (currentMode === 'meteogram') {{
    sliderBar.style.display = 'none';
    layerBar.style.display = 'none';
    rangeTabs.style.display = 'none';
    blendStrip.style.display = 'none';
    const blocks = [];
    if (REPORT.comparison_meteogram) {{
      blocks.push(`<div class="map-box"><img src="${{REPORT.comparison_meteogram}}" alt="1-Week Blended Meteogram" /></div>`);
    }}
    for (const m of ['msm', 'gfs']) {{
      if (models[m] && models[m].meteogram_path) {{
        blocks.push(`<div class="map-box"><img src="${{models[m].meteogram_path}}" alt="${{m}} meteogram" /></div>`);
      }}
    }}
    stage.innerHTML = `<div class="map-grid">${{blocks.join('')}}</div>`;
    renderTable('');
    return;
  }}

  sliderBar.style.display = 'flex';
  layerBar.style.display = 'inline-flex';
  rangeTabs.style.display = 'flex';

  const validIso = activeTimeline[currentIdx] || '';
  const bStep = blendedByIso[validIso] || null;
  const leadStr = bStep ? ` (+${{bStep.lead_hours}}h)` : '';
  document.getElementById('time-label').textContent = validIso ? `${{fmtJST(validIso)}}${{leadStr}}` : '-';
  document.getElementById('regime-badge').innerHTML = regimeBadgeHTML(bStep);
  slider.value = currentIdx;

  if (bStep) {{
    const pt = bStep.tokyo_point;
    const wd = bStep.central_23wards;
    const stepSpan = bStep.dt_hours > 0 ? `${{bStep.dt_hours}}h` : '0h';
    blendStrip.style.display = 'flex';
    blendStrip.innerHTML = `
      <div>
        ${{regimeBadgeHTML(bStep)}}
        <strong style="margin-left:8px;">統合値（都心・大手町）:</strong>
        推定積雪 <strong style="color:#f472b6;" class="num">${{pt.snow_depth_cm.toFixed(1)}} cm</strong>
        <span class="num" style="color:var(--muted);">(+${{pt.new_snow_cm.toFixed(1)}}cm/${{stepSpan}})</span>
        | 23区最大 <strong class="num">${{wd.snow_depth_cm.toFixed(1)}} cm</strong>
      </div>
      <div class="num" style="color:#cbd5e1;">
        降水 ${{pt.precip_mmh.toFixed(1)}} mm/h | 850T ${{pt.t850_c.toFixed(1)}} ℃ | 925T ${{pt.t925_c.toFixed(1)}} ℃
        &nbsp;${{badgeHTML(wd.max_level, wd.max_level_ja)}}
      </div>
    `;
  }} else {{
    blendStrip.style.display = 'none';
  }}

  const showModels = currentMode === 'split' ? ['msm', 'gfs'] : [currentMode];
  const isBeyondCutoff = cutoffIso && validIso > cutoffIso;
  const boxes = showModels.map(m => {{
    const s = findStep(m, validIso);
    const md = models[m];
    const title = m === 'msm' ? '気象庁 MSM' : 'NOAA GFS 0.25°';
    const imgSrc = resolveStepImage(s, currentLayer);
    if (!s || !imgSrc) {{
      if (m === 'msm' && isBeyondCutoff) {{
        return `
          <div class="map-box">
            <div class="msm-cutoff-box">
              <div style="font-size:15px; font-weight:700; color:#e2e8f0; margin-bottom:6px;">気象庁 MSM（〜48時間対象）</div>
              <div style="margin-bottom:8px;">対象時刻 (${{fmtJST(validIso)}}) は +48時間以降のレンジです。</div>
              <div><span class="regime-gfs">48h以降: GFS 100%</span> で推移を監視しています。</div>
            </div>
          </div>
        `;
      }}
      const interpNote = (m === 'gfs' && bStep && bStep.gfs_interpolated)
        ? '（3h境界時刻のため統合計算では前後6hステップから線形補間）'
        : '';
      return `<div class="card"><div class="card-title">${{title}}</div><p class="sub">対象時刻 (${{fmtJST(validIso)}}) の個別天気図なし ${{interpNote}}</p></div>`;
    }}
    const layerTag = currentLayer === 't850' ? '850T' : (currentLayer === 't925' ? '925T' : '850T+925T');
    const depth = (s.tokyo_point.snow_depth_cm || 0).toFixed(1);
    const addCm = (s.tokyo_point.new_snow_cm || 0).toFixed(1);
    const wTag = m === 'msm'
      ? (isBeyondCutoff ? '' : ' / 重み70%')
      : (isBeyondCutoff ? ' / 重み100%' : ' / 重み30%');
    return `
      <div class="map-box">
        <img src="${{imgSrc}}" alt="${{title}} ${{layerTag}} ${{validIso}}" />
        <div class="map-meta">
          <span><strong>${{title}}</strong> (${{md.cycle_id}}, +${{s.lead_hours}}h / ${{layerTag}}${{wTag}})</span>
          <span class="num">推定積雪: <strong style="color:#f472b6;">${{depth}}cm</strong> (+${{addCm}}cm) | 降水 ${{s.tokyo_point.precip_mmh}}mm/h / 850T ${{s.tokyo_point.t850_c}}℃ / 925T ${{s.tokyo_point.t925_c}}℃</span>
        </div>
      </div>
    `;
  }});

  stage.innerHTML = `<div class="map-grid ${{currentMode === 'split' ? 'split' : ''}}">${{boxes.join('')}}</div>`;
  renderTable(validIso);
}}

function renderTable(activeIso) {{
  const thead = document.getElementById('step-thead');
  const tbody = document.getElementById('step-tbody');
  const caption = document.getElementById('table-caption');

  if (currentTableMode === 'blended' && blended && blended.steps) {{
    caption.textContent = '1週間ステップ別 統合推移テーブル（〜48h: MSM70%+GFS30% / 48h〜: GFS100% ・行クリックで移動）';
    thead.innerHTML = `
      <tr>
        <th>予報時刻 (JST)</th>
        <th>リード</th>
        <th>統合重み</th>
        <th>統合 降水</th>
        <th>850T</th>
        <th>925T</th>
        <th>新規降雪(都心)</th>
        <th>推定積雪深(都心)</th>
        <th>23区最大積雪</th>
        <th>シグナル</th>
      </tr>
    `;
    const peak7d = bSum7d ? bSum7d.tokyo_point.peak_depth_cm : -1;
    let prevWithin = true;
    const rows = [];
    for (const iso of activeTimeline) {{
      const s = blendedByIso[iso];
      if (!s) continue;
      const isDivider = prevWithin && !s.is_within_48h;
      prevWithin = s.is_within_48h;
      const cls = [iso === activeIso ? 'active-row' : '', isDivider ? 'cutoff-divider' : ''].filter(Boolean).join(' ');
      const pt = s.tokyo_point;
      const wd = s.central_23wards;
      const isPeak = pt.snow_depth_cm > 0 && pt.snow_depth_cm === peak7d;
      const dtLbl = s.dt_hours > 0 ? `/${{s.dt_hours}}h` : '';
      rows.push(`
        <tr class="${{cls}}" style="cursor:pointer" onclick="jumpToIso('${{iso}}')">
          <td class="num">${{fmtJST(iso)}}</td>
          <td class="num">+${{s.lead_hours}}h</td>
          <td>${{regimeBadgeHTML(s)}}</td>
          <td class="num">${{pt.precip_mmh.toFixed(1)}} mm/h</td>
          <td class="num">${{pt.t850_c.toFixed(1)}} ℃</td>
          <td class="num">${{pt.t925_c.toFixed(1)}} ℃</td>
          <td class="num">${{pt.new_snow_cm > 0 ? '+' + pt.new_snow_cm.toFixed(1) + ' cm' + dtLbl : '-'}}</td>
          <td class="num" style="${{isPeak ? 'color:#f472b6; font-weight:800;' : ''}}">${{pt.snow_depth_cm.toFixed(1)}} cm${{isPeak ? ' ★ピーク' : ''}}</td>
          <td class="num">${{wd.snow_depth_cm.toFixed(1)}} cm</td>
          <td>${{badgeHTML(wd.max_level, wd.max_level_ja)}}</td>
        </tr>
      `);
    }}
    tbody.innerHTML = rows.join('');
    return;
  }}

  caption.textContent = 'モデル別 ステップ比較テーブル（MSM 0〜48h / GFS 0〜168h・行クリックで移動）';
  thead.innerHTML = `
    <tr>
      <th>予報時刻 (JST)</th>
      <th>モデル</th>
      <th>リード</th>
      <th>東京 降水</th>
      <th>850T</th>
      <th>925T</th>
      <th>新規降雪(都心)</th>
      <th>推定積雪深(都心)</th>
      <th>23区最大積雪</th>
      <th>シグナル</th>
    </tr>
  `;
  const peakDepthByModel = {{}};
  for (const m of ['msm', 'gfs']) {{
    const sd = models[m] && models[m].snow_depth_summary && models[m].snow_depth_summary.tokyo_point;
    peakDepthByModel[m] = sd ? sd.peak_depth_cm : -1;
  }}

  const rows = [];
  for (const iso of activeTimeline) {{
    for (const m of ['msm', 'gfs']) {{
      const s = findStep(m, iso);
      if (!s) continue;
      const cls = iso === activeIso ? 'active-row' : '';
      const dPt = s.tokyo_point.snow_depth_cm || 0;
      const addPt = s.tokyo_point.new_snow_cm || 0;
      const dW = s.central_23wards.snow_depth_cm || 0;
      const isPeak = dPt > 0 && dPt === peakDepthByModel[m];
      rows.push(`
        <tr class="${{cls}}" style="cursor:pointer" onclick="jumpToIso('${{iso}}')">
          <td class="num">${{fmtJST(iso)}}</td>
          <td><strong>${{m.toUpperCase()}}</strong></td>
          <td class="num">+${{s.lead_hours}}h</td>
          <td class="num">${{s.tokyo_point.precip_mmh.toFixed(1)}} mm/h</td>
          <td class="num">${{s.tokyo_point.t850_c.toFixed(1)}} ℃</td>
          <td class="num">${{s.tokyo_point.t925_c.toFixed(1)}} ℃</td>
          <td class="num">${{addPt > 0 ? '+' + addPt.toFixed(1) + ' cm' : '-'}}</td>
          <td class="num" style="${{isPeak ? 'color:#f472b6; font-weight:800;' : ''}}">${{dPt.toFixed(1)}} cm${{isPeak ? ' ★ピーク' : ''}}</td>
          <td class="num">${{dW.toFixed(1)}} cm</td>
          <td>${{badgeHTML(s.central_23wards.max_level, s.central_23wards.max_level_ja)}}</td>
        </tr>
      `);
    }}
  }}
  tbody.innerHTML = rows.join('');
}}

function setLayer(layer) {{
  currentLayer = layer;
  document.querySelectorAll('.layer-btn').forEach(b => b.classList.toggle('active', b.dataset.layer === layer));
  renderStage();
}}

window.jumpToIso = function(iso) {{
  let idx = activeTimeline.indexOf(iso);
  if (idx < 0) {{
    currentRange = 'all';
    document.querySelectorAll('.range-btn').forEach(b => b.classList.toggle('active', b.dataset.range === 'all'));
    activeTimeline = getFilteredTimeline();
    idx = Math.max(0, activeTimeline.indexOf(iso));
  }}
  currentIdx = idx;
  if (currentMode === 'meteogram') {{
    currentMode = 'split';
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.mode === 'split'));
  }}
  renderStage();
}};

document.querySelectorAll('.tab-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    currentMode = btn.dataset.mode;
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b === btn));
    if (currentMode === 'msm' && currentRange === 'after48h') {{
      currentRange = '48h';
      document.querySelectorAll('.range-btn').forEach(b => b.classList.toggle('active', b.dataset.range === '48h'));
      currentIdx = 0;
    }}
    renderStage();
  }});
}});

document.querySelectorAll('.range-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    currentRange = btn.dataset.range;
    document.querySelectorAll('.range-btn').forEach(b => b.classList.toggle('active', b === btn));
    const list = getFilteredTimeline();
    const pk = findPeakIso(list);
    currentIdx = pk.hasPeak ? Math.max(0, list.indexOf(pk.iso)) : 0;
    renderStage();
  }});
}});

document.querySelectorAll('.tbl-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    currentTableMode = btn.dataset.tbl;
    document.querySelectorAll('.tbl-btn').forEach(b => b.classList.toggle('active', b === btn));
    renderTable(activeTimeline[currentIdx] || '');
  }});
}});

document.querySelectorAll('.layer-btn').forEach(btn => {{
  btn.addEventListener('click', () => setLayer(btn.dataset.layer));
}});

slider.addEventListener('input', e => {{
  currentIdx = parseInt(e.target.value, 10);
  renderStage();
}});

document.getElementById('prev-btn').addEventListener('click', () => {{
  currentIdx = (currentIdx - 1 + activeTimeline.length) % Math.max(1, activeTimeline.length);
  renderStage();
}});
document.getElementById('next-btn').addEventListener('click', () => {{
  currentIdx = (currentIdx + 1) % Math.max(1, activeTimeline.length);
  renderStage();
}});
document.getElementById('play-btn').addEventListener('click', () => {{
  const btn = document.getElementById('play-btn');
  if (playTimer) {{
    clearInterval(playTimer);
    playTimer = null;
    btn.textContent = '▶ 再生';
  }} else {{
    btn.textContent = '⏸ 停止';
    playTimer = setInterval(() => {{
      currentIdx = (currentIdx + 1) % Math.max(1, activeTimeline.length);
      renderStage();
    }}, 650);
  }}
}});

document.addEventListener('keydown', e => {{
  if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;
  if (e.key === '1') setLayer('t850');
  else if (e.key === '2') setLayer('t925');
  else if (e.key === '3') setLayer('both');
  else if (e.key === 'ArrowLeft') {{
    currentIdx = (currentIdx - 1 + activeTimeline.length) % Math.max(1, activeTimeline.length);
    renderStage();
  }} else if (e.key === 'ArrowRight') {{
    currentIdx = (currentIdx + 1) % Math.max(1, activeTimeline.length);
    renderStage();
  }}
}});

renderStage();
</script>
</body>
</html>
"""
    out_html.write_text(html, encoding="utf-8")
    return out_html
