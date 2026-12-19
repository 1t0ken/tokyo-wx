"""Builds a self-contained interactive HTML dashboard in output/index.html."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def build_dashboard_html(report: dict[str, Any], out_html: str | Path) -> Path:
    """Generate an interactive weather map & 48-hour snow-depth watch dashboard HTML."""
    out_html = Path(out_html)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    report_json = json.dumps(report, ensure_ascii=False).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Tokyo Snow Watch — GFS / JMA MSM 48h Weather Map</title>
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
      display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
      gap: 12px; margin: 16px 0;
    }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px;
    }}
    .card-hero {{
      background: linear-gradient(135deg, rgba(30,41,59,0.96), rgba(30,27,75,0.9));
      border-color: #6366f1;
    }}
    .card-title {{ font-size: 12px; color: var(--muted); letter-spacing: 0.03em; }}
    .card-val {{ font-size: 24px; font-weight: 800; margin-top: 4px; font-variant-numeric: tabular-nums; }}
    .card-unit {{ font-size: 13px; font-weight: 600; color: var(--muted); margin-left: 3px; }}
    .badge {{
      display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 700;
    }}
    .lvl-0 {{ background: #334155; color: #cbd5e1; }}
    .lvl-1 {{ background: #0369a1; color: #e0f2fe; }}
    .lvl-2 {{ background: #4f46e5; color: #eef2ff; }}
    .lvl-3 {{ background: #be185d; color: #fdf2f8; }}
    .peak-pill {{
      display: inline-block; padding: 4px 12px; border-radius: 999px;
      background: rgba(99,102,241,0.2); border: 1px solid #818cf8; color: #e0e7ff;
      font-size: 13px; font-weight: 700;
    }}
    .toolbar-row {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 10px; margin-bottom: 12px;
    }}
    .tabs {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .tab-btn, .layer-btn {{
      background: var(--surface); color: var(--fg); border: 1px solid var(--border);
      padding: 7px 13px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600;
      transition: background 0.12s, border-color 0.12s;
    }}
    .tab-btn.active {{ background: #0284c7; border-color: #38bdf8; color: #fff; }}
    .layer-group {{
      display: inline-flex; align-items: center; gap: 4px;
      background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 3px;
    }}
    .layer-label {{ font-size: 12px; color: var(--muted); padding: 0 6px; }}
    .layer-btn {{ border: none; padding: 5px 11px; border-radius: 7px; font-size: 12.5px; }}
    .layer-btn.active[data-layer="t850"] {{ background: #1d4ed8; color: #fff; }}
    .layer-btn.active[data-layer="t925"] {{ background: #0d9488; color: #fff; }}
    .layer-btn.active[data-layer="both"] {{ background: #6d28d9; color: #fff; }}
    .controls {{
      display: flex; flex-wrap: wrap; align-items: center; gap: 10px;
      background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
      padding: 10px 14px; margin-bottom: 14px;
    }}
    .controls input[type=range] {{ flex: 1; min-width: 180px; accent-color: var(--accent); }}
    .btn {{
      background: #1e293b; color: #f8fafc; border: 1px solid #475569;
      padding: 6px 12px; border-radius: 6px; cursor: pointer; font-size: 13px;
    }}
    .btn:hover {{ background: #334155; }}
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
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 10px; }}
    th, td {{ padding: 7px 8px; border-bottom: 1px solid var(--border); text-align: left; }}
    th {{ color: var(--muted); font-weight: 600; background: rgba(15,23,42,0.6); }}
    tr.active-row {{ background: rgba(56,189,248,0.12); }}
    .table-wrap {{ overflow-x: auto; }}
    .num {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }}
  </style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>❄️ Tokyo Snow Watch — GFS / JMA MSM 48時間天気図・積雪推定</h1>
      <div class="sub" id="gen-time"></div>
    </div>
    <div id="header-peak-pill"></div>
  </header>

  <div class="grid-cards" id="summary-cards"></div>

  <div class="toolbar-row">
    <div class="tabs" id="view-tabs">
      <button class="tab-btn active" data-mode="split">GFS / MSM 並列比較</button>
      <button class="tab-btn" data-mode="msm">気象庁 MSM (5km/10km)</button>
      <button class="tab-btn" data-mode="gfs">NOAA GFS (0.25°)</button>
      <button class="tab-btn" data-mode="meteogram">48時間メテオグラム</button>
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
    <button class="btn" id="prev-btn">◀ -3h</button>
    <input type="range" id="time-slider" min="0" max="0" value="0" />
    <button class="btn" id="next-btn">+3h ▶</button>
    <button class="btn" id="peak-btn" style="display:none;">❄️ 積雪ピーク</button>
    <span id="time-label" class="num" style="font-weight:700; min-width:165px; text-align:right;"></span>
  </div>

  <div id="main-stage"></div>

  <div class="card" style="margin-top:18px;">
    <div class="card-title">48時間ステップ別 降雪量・推定積雪深テーブル（行クリックで対象時刻へ移動）</div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>予報時刻 (JST)</th>
            <th>モデル</th>
            <th>リード</th>
            <th>東京 降水</th>
            <th>850T</th>
            <th>925T</th>
            <th>3h降雪(都心)</th>
            <th>推定積雪深(都心)</th>
            <th>23区最大積雪</th>
            <th>シグナル</th>
          </tr>
        </thead>
        <tbody id="step-tbody"></tbody>
      </table>
    </div>
  </div>

  <footer style="margin-top:20px; padding-top:12px; border-top:1px solid var(--border); font-size:11.5px; color:var(--muted);">
    <div>※推定積雪深は数値予報メッシュの降水量・降雪継続時間・850T/925Tから雪比（SLR）・圧密・融解を近似した独自試算値です（気象庁公式の予想降雪量ではありません）。</div>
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

document.getElementById('gen-time').textContent =
  `最終生成: ${{fmtJST(REPORT.generated_at_utc)}} (UTC: ${{REPORT.generated_at_utc}})`;

const models = REPORT.models || {{}};
const ov = REPORT.snow_depth_overview || {{}};
const ptOv = ov.tokyo_point || null;
const wOv = ov.central_23wards || null;
const aOv = ov.tokyo_all || null;

if (ptOv) {{
  const coldMean = (ptOv.mean_cold_potential_cm != null ? ptOv.mean_cold_potential_cm : ptOv.max_peak_cm).toFixed(1);
  document.getElementById('header-peak-pill').innerHTML =
    `<span class="peak-pill">48hピーク推定総積雪（都心平均）: ${{ptOv.mean_peak_cm.toFixed(1)}} cm（低温ブレ上限 ${{coldMean}} cm）</span>`;
}}

const cardsEl = document.getElementById('summary-cards');
const cardParts = [];

if (ptOv) {{
  const gVal = ptOv.per_model && ptOv.per_model.gfs ? ptOv.per_model.gfs.peak_depth_cm.toFixed(1) : '-';
  const mVal = ptOv.per_model && ptOv.per_model.msm ? ptOv.per_model.msm.peak_depth_cm.toFixed(1) : '-';
  const coldMean = (ptOv.mean_cold_potential_cm != null ? ptOv.mean_cold_potential_cm : ptOv.max_peak_cm).toFixed(1);
  const wMax = wOv ? wOv.max_peak_cm.toFixed(1) : '-';
  const aMax = aOv ? aOv.max_peak_cm.toFixed(1) : '-';
  cardParts.push(`
    <div class="card card-hero">
      <div class="card-title">向こう48時間 ピーク時推定総積雪（2モデル統合・都心平地）</div>
      <div class="card-val">${{ptOv.mean_peak_cm.toFixed(1)}}<span class="card-unit">cm（低温ブレ上限 ${{coldMean}}cm）</span></div>
      <div class="sub" style="margin-top:6px; color:#cbd5e1;">
        モデル別: MSM <strong>${{mVal}}cm</strong> / GFS <strong>${{gVal}}cm</strong><br/>
        23区最大: <strong>${{wMax}}cm</strong> / 多摩含む全域(標高補正): <strong>${{aMax}}cm</strong>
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
  const label = m === 'msm' ? '気象庁 MSM 48hピーク積雪' : 'NOAA GFS 48hピーク積雪';
  const peakTimeStr = sd.peak_valid_utc ? fmtJST(sd.peak_valid_utc).replace(' JST', '') : '積雪なし';
  cardParts.push(`
    <div class="card">
      <div class="card-title">${{label}}</div>
      <div class="card-val">${{sd.peak_depth_cm.toFixed(1)}}<span class="card-unit">cm（低温ブレ上限 ${{coldCm.toFixed(1)}}cm）</span></div>
      <div class="sub" style="margin-top:6px;">
        ピーク時刻: <strong>${{peakTimeStr}}</strong> / 降雪時間: 約<strong>${{sd.snow_duration_hours}}時間</strong><br/>
        23区最大: ${{sdW.peak_depth_cm.toFixed(1)}}cm / 初期値: ${{md.cycle_id}}
      </div>
    </div>
  `);
}}

cardParts.push(`
  <div class="card">
    <div class="card-title">積雪推定ロジック（850T/925T高度差補正・T2m不使用）</div>
    <div class="sub" style="margin-top:6px; color:var(--fg);">
      ・不安定なモデル地上気温(T2m)は使わず、925T(約750m)からの湿潤断熱減率(+3.15℃)＋850T安定度＋降水冷却引きずりで仮想地上温度を推定<br/>
      ・湿雪圧密(-8%/3h)・融解を積算し、下層-1℃ブレ時の上限値も併記
    </div>
  </div>
`);
cardsEl.innerHTML = cardParts.join('');

const timeSet = new Set();
for (const m of Object.keys(models)) {{
  for (const s of models[m].steps || []) timeSet.add(s.valid_utc);
}}
const timeline = Array.from(timeSet).sort();

function findStep(modelName, validIso) {{
  const md = models[modelName];
  if (!md) return null;
  return (md.steps || []).find(s => s.valid_utc === validIso) || null;
}}

// Auto-focus peak snowfall/depth time step on initial load
let peakIdx = 0;
let bestScore = -1;
timeline.forEach((iso, idx) => {{
  let score = 0;
  for (const m of ['msm', 'gfs']) {{
    const s = findStep(m, iso);
    if (s) {{
      score += (s.tokyo_point.new_snow_cm || 0) * 5 + (s.tokyo_point.snow_depth_cm || 0) * 0.5 + s.central_23wards.max_level * 4;
    }}
  }}
  if (score > bestScore && score >= 1) {{
    bestScore = score;
    peakIdx = idx;
  }}
}});

let currentMode = 'split';
let currentLayer = 't850';
let currentIdx = bestScore >= 1 ? peakIdx : 0;
let playTimer = null;

const slider = document.getElementById('time-slider');
slider.max = Math.max(0, timeline.length - 1);
if (bestScore >= 1) {{
  const peakBtn = document.getElementById('peak-btn');
  peakBtn.style.display = 'inline-block';
  peakBtn.textContent = `❄️ 降雪ピーク (${{fmtJST(timeline[peakIdx]).replace(' JST', '')}})`;
  peakBtn.addEventListener('click', () => window.jumpTo(peakIdx));
}}

function resolveStepImage(step, layer) {{
  if (!step) return null;
  if (step.map_images && step.map_images[layer]) return step.map_images[layer];
  return step.map_image || null;
}}

function renderStage() {{
  const stage = document.getElementById('main-stage');
  const sliderBar = document.getElementById('slider-bar');
  const layerBar = document.getElementById('layer-bar');

  if (currentMode === 'meteogram') {{
    sliderBar.style.display = 'none';
    layerBar.style.display = 'none';
    const blocks = [];
    if (REPORT.comparison_meteogram) {{
      blocks.push(`<div class="map-box"><img src="${{REPORT.comparison_meteogram}}" alt="Comparison Meteogram" /></div>`);
    }}
    for (const m of ['msm', 'gfs']) {{
      if (models[m] && models[m].meteogram_path) {{
        blocks.push(`<div class="map-box"><img src="${{models[m].meteogram_path}}" alt="${{m}} meteogram" /></div>`);
      }}
    }}
    stage.innerHTML = `<div class="map-grid">${{blocks.join('')}}</div>`;
    return;
  }}

  sliderBar.style.display = 'flex';
  layerBar.style.display = 'inline-flex';
  const validIso = timeline[currentIdx] || '';
  document.getElementById('time-label').textContent = validIso ? fmtJST(validIso) : '-';
  slider.value = currentIdx;

  const showModels = currentMode === 'split' ? ['msm', 'gfs'] : [currentMode];
  const boxes = showModels.map(m => {{
    const s = findStep(m, validIso);
    const md = models[m];
    const title = m === 'msm' ? '気象庁 MSM' : 'NOAA GFS 0.25°';
    const imgSrc = resolveStepImage(s, currentLayer);
    if (!s || !imgSrc) {{
      return `<div class="card"><div class="card-title">${{title}}</div><p class="sub">対象時刻 (${{fmtJST(validIso)}}) のデータなし</p></div>`;
    }}
    const layerTag = currentLayer === 't850' ? '850T' : (currentLayer === 't925' ? '925T' : '850T+925T');
    const depth = (s.tokyo_point.snow_depth_cm || 0).toFixed(1);
    const addCm = (s.tokyo_point.new_snow_cm || 0).toFixed(1);
    return `
      <div class="map-box">
        <img src="${{imgSrc}}" alt="${{title}} ${{layerTag}} ${{validIso}}" />
        <div class="map-meta">
          <span><strong>${{title}}</strong> (${{md.cycle_id}}, +${{s.lead_hours}}h / ${{layerTag}})</span>
          <span class="num">推定積雪: <strong style="color:#f472b6;">${{depth}}cm</strong> (+${{addCm}}cm) | 降水 ${{s.tokyo_point.precip_mmh}}mm/h / 850T ${{s.tokyo_point.t850_c}}℃ / 925T ${{s.tokyo_point.t925_c}}℃</span>
        </div>
      </div>
    `;
  }});

  stage.innerHTML = `<div class="map-grid ${{currentMode === 'split' ? 'split' : ''}}">${{boxes.join('')}}</div>`;
  renderTable(validIso);
}}

function renderTable(activeIso) {{
  const tbody = document.getElementById('step-tbody');
  const peakDepthByModel = {{}};
  for (const m of ['msm', 'gfs']) {{
    const sd = models[m] && models[m].snow_depth_summary && models[m].snow_depth_summary.tokyo_point;
    peakDepthByModel[m] = sd ? sd.peak_depth_cm : -1;
  }}

  const rows = [];
  for (let i = 0; i < timeline.length; i++) {{
    const iso = timeline[i];
    for (const m of ['msm', 'gfs']) {{
      const s = findStep(m, iso);
      if (!s) continue;
      const cls = iso === activeIso ? 'active-row' : '';
      const dPt = s.tokyo_point.snow_depth_cm || 0;
      const addPt = s.tokyo_point.new_snow_cm || 0;
      const dW = s.central_23wards.snow_depth_cm || 0;
      const isPeak = dPt > 0 && dPt === peakDepthByModel[m];
      rows.push(`
        <tr class="${{cls}}" style="cursor:pointer" onclick="jumpTo(${{i}})">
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

window.jumpTo = function(idx) {{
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
    renderStage();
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
  currentIdx = (currentIdx - 1 + timeline.length) % Math.max(1, timeline.length);
  renderStage();
}});
document.getElementById('next-btn').addEventListener('click', () => {{
  currentIdx = (currentIdx + 1) % Math.max(1, timeline.length);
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
      currentIdx = (currentIdx + 1) % Math.max(1, timeline.length);
      renderStage();
    }}, 700);
  }}
}});

document.addEventListener('keydown', e => {{
  if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;
  if (e.key === '1') setLayer('t850');
  else if (e.key === '2') setLayer('t925');
  else if (e.key === '3') setLayer('both');
  else if (e.key === 'ArrowLeft') {{
    currentIdx = (currentIdx - 1 + timeline.length) % Math.max(1, timeline.length);
    renderStage();
  }} else if (e.key === 'ArrowRight') {{
    currentIdx = (currentIdx + 1) % Math.max(1, timeline.length);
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
