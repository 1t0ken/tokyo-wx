# tokyo-wx (JMA MSM + NOAA GFS 気象データ・天気図・積雪推定)

気象庁 **MSM（降水・地上 5km / 上層 10km / 48時間）** と NOAA **GFS（0.25° / 168時間）** を自動取得し、**汎用的な気象データ（JSON）・天気図（850T / 925T）・1時間推移グラフ・週間予報** を配信するとともに、上空気温・湿球温度・風向に基づく**精緻な積雪深推定**もあわせて提供する静的パイプラインです。

- **ライブダッシュボード (GitHub Pages)**: https://1t0ken.github.io/tokyo-wx/
- **最新 JSON データ**: https://1t0ken.github.io/tokyo-wx/report.json

## 主な機能

- **2モデル自動取得・JSON 配信**
  - **気象庁 MSM（0〜48時間）**: 京都大学生存圏研究所（RISH）アーカイブから `L-pall`（`t850`, `t925`, `rh925`）と `Lsurf`（`r1h`, `u10`, `v10`, `t2m`, `rh2m`, `prmsl`, `tcdc` 全雲量）を GRIB2 デコード。3時間おきの更新に追随し、39hサイクルの場合は直前の78hサイクル（00/12Z）から42〜48hを自動補完。
  - **NOAA GFS 0.25°（0〜168時間）**: AWS Open Data S3 から `.idx` バイトレンジ要求で `TMP:850mb`, `TMP:925mb`, `RH:925mb`, `UGRD/VGRD:10m`, `APCP/PRATE`, `TMP/TMAX/TMIN:2m`, `TCDC` を高速取得（0〜48hは3h毎、54〜168hは6h毎）。
- **物理ベースの積雪推定（NWP T2m不使用）**
  - 積雪深・雨雪判定は数値予報の地上気温（`T2m`）やアメダス実測を使わず、**`Tw925`（925hPa湿球温度）＋減率補正＋850/925安定度＋降水冷却＋東京湾（E/SE）vs 内陸（N/NW）の10m風向補正**から算出。
  - 積雪が 1cm 以上のときだけダッシュボード最上部に積雪バナーを表示。
- **ダッシュボード構成**
  - ① 48時間推定積雪バナー（`>= 1cm` 時のみ表示）
  - ② MSM 48h 天気図（`850T` / `925T` 切替）
  - ③ 1時間推移グラフ（MSM 70% : GFS 30% の降水＋推定地上気温＋総積雪）
  - ④ GFS 週間予報（7日間の天気・降水・積雪・最高/最低気温）
  - 状態変化の Webhook 通知（`SNOW_WATCH_WEBHOOK_URL`）にも対応。

## クイックスタート

```bash
# 依存パッケージ導入 (Ubuntu/Debian)
sudo apt-get update && sudo apt-get install -y libeccodes0 libeccodes-dev fonts-ipafont-gothic
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 1回実行（最新サイクルが未処理なら取得・天気図生成・JSON出力）
.venv/bin/python scripts/run_once.py

# 強制再生成（JSON出力）
.venv/bin/python scripts/run_once.py --force --json

# ローカルWebダッシュボード起動
.venv/bin/python scripts/serve_dashboard.py --port 8080
```

## JSON データ取得例

```bash
# MSM 生データ（JST表示）
curl -fsSL "https://1t0ken.github.io/tokyo-wx/report.json?t=$(date +%s)" \
  | jq -r '"msm=\(.models.msm.cycle_id)", (.models.msm.steps[] | "\((.valid_utc | strptime("%Y-%m-%dT%H:%MZ") | mktime + 32400) | strftime("%m/%d %H:%M JST"))  cloud=\(.tokyo_point.tcdc_pct)%  T2m=\(.tokyo_point.t2m_c)℃  RH2m=\(.tokyo_point.rh2m_pct)%  Pmsl=\(.tokyo_point.prmsl_hpa)hPa  p=\(.tokyo_point.precip_mmh)mm/h  T850=\(.tokyo_point.t850_c)℃  T925=\(.tokyo_point.t925_c)℃")'
```

## GitHub Actions 自動更新

- `.github/workflows/snow-watch.yml` が30分おき（`:11`, `:41`）に GFS / MSM の更新を確認し、新サイクルを検知すると `output/`（`index.html`, `report.json`, 天気図PNG）を再生成して **GitHub Pages** へ自動デプロイします。
- Slack / Discord 等の通知を有効にする場合は、リポジトリの **Settings → Secrets and variables → Actions** に `SNOW_WATCH_WEBHOOK_URL` を登録してください。

## データ出典 / Attribution

- **気象庁 MSM データ**: これらのデータは京都大学生存圏研究所が運営する生存圏データベースによって収集・配布されたものです（http://database.rish.kyoto-u.ac.jp）。
  *"These data were collected and distributed by Research Institute for Sustainable Humanosphere, Kyoto University (http://database.rish.kyoto-u.ac.jp/index-e.html)."*
- **NOAA GFS データ**: NOAA Global Forecast System (NCEP) 0.25° Open Data distributed via AWS Registry of Open Data (`noaa-gfs-bdp-pds`).
