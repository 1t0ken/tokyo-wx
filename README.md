# Tokyo Snow Watch (GFS + JMA MSM 48時間 降雪監視・天気図動的生成システム)

NOAA **GFS (0.25°)** および 気象庁 **MSM (降水5km / 上層10km)** の直近48時間メッシュデータを自動取得し、**降水量・850hPa気温（850T）・925hPa気温（925T）の等温線天気図**を動的生成するとともに、各モデルのサイクル更新に追随して東京の**降雪予想を自動検知・通知**するシステムです。

- **ライブダッシュボード (GitHub Pages)**: https://1t0ken.github.io/tokyo-snow-watch/

## 主な機能

- **2モデル自動追随フェッチャー**
  - **NOAA GFS 0.25°**: AWS Open Data S3 から `.idx` バイトレンジ要求で `TMP:850mb`, `TMP:925mb`, `APCP/PRATE` のみを高速取得（1サイクルあたり数MB）。`00Z / 06Z / 12Z / 18Z` の更新を自動検知。
  - **気象庁 MSM**: 京都大学生存圏研究所（RISH）公開アーカイブから `L-pall`（850T/925T, 10km）と `Lsurf`（1時間降水量, 5km）をマルチフィールドGRIB2デコード。3時間ごとの更新に追随し、39時間予報サイクル（03/06/09/15/18/21Z）の場合は直前の78時間サイクル（00/12Z）から42〜48時間目を自動補完。
- **動的天気図・アニメーション・メテオグラム生成**
  - 関東広域（`33.5°N–38.0°N, 136.5°E–142.5°E`）の降水量シェード、**850T実線（-3℃/-6℃強調）**、**925T破線（0℃/-1.5℃強調）**、降雪条件合致メッシュのオーバーレイ、東京23区/東京都全域メッシュ枠を描画。
  - 各モデル48時間分のPNG・GIFアニメーション・個別メテオグラム・**GFS vs MSM 比較メテオグラム**を自動生成。
- **関東標準の段階的降雪検知 & 状態遷移トラッキング**
  - `Level 1 (WATCH / みぞれ・降雪の可能性)`: 降水 ≥ 0.2 mm/h かつ (`850T ≤ -3.0℃` または `925T ≤ 0.5℃`)
  - `Level 2 (SNOW / 降雪予想)`: 降水 ≥ 0.3 mm/h かつ (`850T ≤ -3.0℃ かつ 925T ≤ 0.0℃` または `850T ≤ -4.5℃ かつ 925T ≤ 0.5℃`)
  - `Level 3 (HEAVY_SNOW / 大雪警戒)`: 降水 ≥ 1.5 mm/h かつ (`850T ≤ -6.0℃` または `850T ≤ -4.5℃ かつ 925T ≤ -1.5℃`)
  - 前サイクルからの変化（`NEW_SNOW_ALERT`, `ESCALATED`, `CONTINUED_SNOW_ALERT`, `CLEARED`）を `data/state.json` で管理し、`data/alerts.jsonl` への記録および Slack / Discord / 汎用Webhook通知に対応。

## クイックスタート

```bash
# 依存パッケージ導入 (Ubuntu/Debian)
sudo apt-get update && sudo apt-get install -y libeccodes0 libeccodes-dev fonts-ipafont-gothic
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 1回実行（最新サイクルが未処理なら取得・天気図生成・降雪判定）
.venv/bin/python scripts/run_once.py

# 強制再生成（JSON出力）
.venv/bin/python scripts/run_once.py --force --json

# 常駐ポーリングデーモン（15分間隔で更新追随）
.venv/bin/python scripts/daemon.py --interval 15

# ローカルWebダッシュボード起動
.venv/bin/python scripts/serve_dashboard.py --port 8080
```

## GitHub Actions 自動監視・Pages公開・Webhook通知

- `.github/workflows/snow-watch.yml` が30分おきにGFS/MSMの更新を確認し、新サイクルを検知すると天気図・メテオグラム・ダッシュボードを再生成して **GitHub Pages** へ自動デプロイします。
- Slack / Discord 等の通知を有効にするには、リポジトリの **Settings → Secrets and variables → Actions** に `SNOW_WATCH_WEBHOOK_URL` を登録してください（URL形式を自動判定します）。

## データ出典 / Attribution

- **気象庁 MSM データ**: これらのデータは京都大学生存圏研究所が運営する生存圏データベースによって収集・配布されたものです（http://database.rish.kyoto-u.ac.jp）。
  *"These data were collected and distributed by Research Institute for Sustainable Humanosphere, Kyoto University (http://database.rish.kyoto-u.ac.jp/index-e.html)."*
- **NOAA GFS データ**: NOAA Global Forecast System (NCEP) 0.25° Open Data distributed via AWS Registry of Open Data (`noaa-gfs-bdp-pds`).
