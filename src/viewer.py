"""Builds a self-contained interactive HTML dashboard in output/index.html."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def build_dashboard_html(report: dict[str, Any], out_html: str | Path) -> Path:
    """Generate an interactive weather map & snow-watch dashboard HTML."""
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
      display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
      gap: 12px; margin: 16px 0;
    }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px;
    }}
    .card-title {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
    .card-val {{ font-size: 20px; font-weight: 700; margin-top: 4px; }}
    .badge {{
      display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 700;
    }}
    .lvl-0 {{ background: #334155; color: #cbd5e1; }}
    .lvl-1 {{ background: #0369a1; color: #e0f2fe; }}
    .lvl-2 {{ background: #4f46e5; color: #eef2ff; }}
    .lvl-3 {{ background: #be185d; color: #fdf2f8; }}
    .toolbar-row {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 10px; margin-bottom: 12px;
    }}
    .tabs, .layer-switch {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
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
  </style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>❄️ Tokyo Snow Watch — GFS / JMA MSM 48時間天気図・降雪監視</h1>
      <div class="sub" id="gen-time"></div>
    </div>
    <div id="consensus-badge"></div>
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
    <button class="btn" id="peak-btn" style="display:none;">❄️ 降雪ピーク</button>
    <span id="time-label" style="font-family:monospace; font-weight:700; min-width:165px; text-align:right;"></span>
  </div>

  <div id="main-stage"></div>

  <div class="card" style="margin-top:18px;">
    <div class="card-title">48時間ステップ別 降雪リスク評価テーブル（クリックで対象時刻へ移動）</div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>予報時刻 (JST)</th>
            <th>モデル</th>
            <th>リード</th>
            <th>東京(大手町) 降水</th>
            <th>850T</th>
            <th>925T</th>
            <th>23区メッシュ判定</th>
            <th>東京都全域判定</th>
          </tr>
        </thead>
        <tbody id="step-tbody"></tbody>
      </table>
    </div>
  </div>

  <footer style="margin-top:20px; padding-top:12px; border-top:1px solid var(--border); font-size:11.5px; color:var(--muted);">
    <div>データ出典 / Attribution:</div>
    <div>・気象庁 MSM データ: これらのデータは京都大学生存圏研究所が運営する生存圏データベースによって収集・配布されたものです（<a href="http://database.rish.kyoto-u.ac.jp" target="_blank" rel="noopener" style="color:var(--accent);">http://database.rish.kyoto-u.ac.jp</a>）。</div>
    <div>・NOAA GFS (0.25°): NOAA Global Forecast System (NCEP) via AWS Registry of Open Data.</div>
  </footer>
</div>

<script>
const REPORT = {report_json};

function fmtJST(iso) {{
  const d = new Date(iso);
  const jst = new Date(d.getTime() + 9 * 3600 * 1000);
  const mm = String(jst.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(jst.getUTCDate()).padStart(2, '0');
  const hh = String(jst.getUTCHours()).padStart(2, '0');
  return `${{mm}}/${{dd}} ${{hh}}:00 JST`;
}}

function badgeHTML(lvl, label) {{
  return `<span class="badge lvl-${{lvl}}">${{label}} (Lv.${{lvl}})</span>`;
}}

document.getElementById('gen-time').textContent =
  `最終生成: ${{fmtJST(REPORT.generated_at_utc)}} (UTC: ${{REPORT.generated_at_utc}})`;

const cons = REPORT.consensus || {{ max_any_level: 0, max_any_ja: 'データなし', max_consensus_level: 0, max_consensus_ja: 'データなし' }};
document.getElementById('consensus-badge').innerHTML =
  `総合最大リスク: ${{badgeHTML(cons.max_any_level, cons.max_any_ja)}}`;

const cardsEl = document.getElementById('summary-cards');
const models = REPORT.models || {{}};
const cardParts = [];
for (const m of ['msm', 'gfs']) {{
  const md = models[m];
  if (!md) continue;
  const label = m === 'msm' ? '気象庁 MSM (直近48h)' : 'NOAA GFS 0.25° (直近48h)';
  cardParts.push(`
    <div class="card">
      <div class="card-title">${{label}}</div>
      <div class="card-val">${{badgeHTML(md.peak_all_tokyo_level, md.peak_all_tokyo_ja)}}</div>
      <div class="sub" style="margin-top:6px;">
        初期値: ${{md.cycle_id}} (${{fmtJST(md.cycle_utc)}})<br/>
        23区最大: ${{md.peak_wards_ja}} / ステップ数: ${{md.steps.length}}
      </div>
    </div>
  `);
}}
const th = REPORT.thresholds || {{}};
cardParts.push(`
  <div class="card">
    <div class="card-title">降雪検知基準（関東標準）</div>
    <div class="sub" style="margin-top:6px; color:var(--fg);">
      Watch: 降水≥${{th.precip_watch_mmh}}mm/h & (850T≤${{th.watch_t850_c}}℃ or 925T≤${{th.watch_t925_c}}℃)<br/>
      Snow: 降水≥${{th.precip_snow_mmh}}mm/h & 850T≤${{th.snow_t850_c}}℃ & 925T≤${{th.snow_t925_c}}℃<br/>
      Heavy: 降水≥${{th.precip_heavy_mmh}}mm/h & 850T≤${{th.heavy_t850_c}}℃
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

// Auto-detect peak snowfall index so users immediately see the most critical time step
let peakIdx = 0;
let bestScore = -1;
timeline.forEach((iso, idx) => {{
  let score = 0;
  for (const m of ['msm', 'gfs']) {{
    const s = findStep(m, iso);
    if (s) {{
      score += s.central_23wards.max_level * 10 + s.tokyo_all.max_level * 4 + Math.min(3, s.tokyo_point.precip_mmh);
    }}
  }}
  if (score > bestScore && score >= 4) {{
    bestScore = score;
    peakIdx = idx;
  }}
}});

let currentMode = 'split';
let currentLayer = 't850';
let currentIdx = bestScore >= 4 ? peakIdx : 0;
let playTimer = null;

const slider = document.getElementById('time-slider');
slider.max = Math.max(0, timeline.length - 1);
if (bestScore >= 4) {{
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
    return `
      <div class="map-box">
        <img src="${{imgSrc}}" alt="${{title}} ${{layerTag}} ${{validIso}}" />
        <div class="map-meta">
          <span><strong>${{title}}</strong> (${{md.cycle_id}}, +${{s.lead_hours}}h / ${{layerTag}})</span>
          <span>東京: 降水 ${{s.tokyo_point.precip_mmh}}mm/h / 850T ${{s.tokyo_point.t850_c}}℃ / 925T ${{s.tokyo_point.t925_c}}℃</span>
          <span>${{badgeHTML(s.tokyo_all.max_level, s.tokyo_all.max_level_ja)}}</span>
        </div>
      </div>
    `;
  }});

  stage.innerHTML = `<div class="map-grid ${{currentMode === 'split' ? 'split' : ''}}">${{boxes.join('')}}</div>`;
  renderTable(validIso);
}}

function renderTable(activeIso) {{
  const tbody = document.getElementById('step-tbody');
  const rows = [];
  for (let i = 0; i < timeline.length; i++) {{
    const iso = timeline[i];
    for (const m of ['msm', 'gfs']) {{
      const s = findStep(m, iso);
      if (!s) continue;
      const cls = iso === activeIso ? 'active-row' : '';
      rows.push(`
        <tr class="${{cls}}" style="cursor:pointer" onclick="jumpTo(${{i}})">
          <td>${{fmtJST(iso)}}</td>
          <td><strong>${{m.toUpperCase()}}</strong></td>
          <td>+${{s.lead_hours}}h</td>
          <td>${{s.tokyo_point.precip_mmh.toFixed(1)}} mm/h</td>
          <td>${{s.tokyo_point.t850_c.toFixed(1)}} ℃</td>
          <td>${{s.tokyo_point.t925_c.toFixed(1)}} ℃</td>
          <td>${{badgeHTML(s.central_23wards.max_level, s.central_23wards.max_level_ja)}}</td>
          <td>${{badgeHTML(s.tokyo_all.max_level, s.tokyo_all.max_level_ja)}}</td>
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

// Keyboard shortcuts: 1=850T, 2=925T, 3=Both, Left/Right=-3h/+3h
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
