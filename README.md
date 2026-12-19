# Tokyo Snow Watch (GFS + JMA MSM 1週間 統合積雪推定・天気図動的生成システム)

NOAA **GFS (0.25° / 168時間)** および 気象庁 **MSM (降水5km / 上層10km / 48時間)** のメッシュデータを自動取得し、**降水量・850hPa気温（850T）・925hPa気温（925T）の等温線天気図**を動的生成するとともに、**直近48時間は MSM 70% : GFS 30%、48時間以降は GFS 100%** でシームレスに統合した**向こう1週間（168時間）の降雪・ピーク積雪推定**を自動監視するシステムです。

- **ライブダッシュボード (GitHub Pages)**: https://1t0ken.github.io/tokyo-snow-watch/

## 主な機能

- **2モデル自動追随フェッチャー（1週間レンジ）**
  - **NOAA GFS 0.25°（0〜168時間）**: AWS Open Data S3 から `.idx` バイトレンジ要求で `TMP:850mb`, `TMP:925mb`, `APCP/PRATE` のみを高速取得（0〜48hは3時間毎、54〜168hは6時間毎の計37ステップ）。`00Z / 06Z / 12Z / 18Z` の更新を自動検知。
  - **気象庁 MSM（0〜48時間）**: 京都大学生存圏研究所（RISH）公開アーカイブから `L-pall`（850T/925T, 10km）と `Lsurf`（1時間降水量, 5km）をマルチフィールドGRIB2デコード。3時間ごとの更新に追随し、39時間予報サイクル（03/06/09/15/18/21Z）の場合は直前の78時間サイクル（00/12Z）から42〜48時間目を自動補完。
- **重み付き1週間統合推移 & 物理積雪推定（T2m不使用）**
  - **〜48時間（3時間毎）**: 高解像度な **MSM 70% : GFS 30%** の重み付き平均で降水・850T・925Tを統合。
  - **48時間〜168時間（6時間毎）**: MSM対象外のため **GFS 100%** へ連続接続。
  - 不安定な数値予報の地上気温（T2m）に頼らず、**925Tからの湿潤断熱減率補正（平地 +3.15℃ / 多摩 +2.35℃）＋850T安定度＋降水冷却引きずり＋湿雪圧密・融解**からピーク積雪深と下層 -1℃ 低温ブレ上限を試算。
- **切替式 天気図・7日間メテオグラム・自動通知**
  - ダッシュボード上で **`850hPa (850T)` / `925hPa (925T)` / `両方重ね`** をワンクリック（キー `1`/`2`/`3`）で切替可能。
  - 7日間統合メテオグラム（+48h境界表示付き）・個別メテオグラム・アニメーションGIFを自動生成。
  - 状態変化（`NEW_SNOW_ALERT`, `ESCALATED`, `CONTINUED_SNOW_ALERT`, `CLEARED`）を `data/state.json` で管理し、`data/alerts.jsonl` 記録および Slack / Discord / 汎用Webhook通知に対応。

## クイックスタート

```bash
# 依存パッケージ導入 (Ubuntu/Debian)
sudo apt-get update && sudo apt-get install -y libeccodes0 libeccodes-dev fonts-ipafont-gothic
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 1回実行（最新サイクルが未処理なら取得・天気図生成・統合積雪推定）
.venv/bin/python scripts/run_once.py

# 強制再生成（JSON出力）
.venv/bin/python scripts/run_once.py --force --json

# 常駐ポーリングデーモン（15分間隔で更新追随）
.venv/bin/python scripts/daemon.py --interval 15

# ローカルWebダッシュボード起動
.venv/bin/python scripts/serve_dashboard.py --port 8080
```

## GitHub Actions 自動監視・Pages公開・Webhook通知

- `.github/workflows/snow-watch.yml` が30分おきにGFS/MSMの更新を確認し、新サイクルを検知すると天気図・7日間メテオグラム・ダッシュボードを再生成して **GitHub Pages** へ自動デプロイします。
- Slack / Discord 等の通知を有効にするには、リポジトリの **Settings → Secrets and variables → Actions** に `SNOW_WATCH_WEBHOOK_URL` を登録してください（URL形式を自動判定します）。

## データ出典 / Attribution

- **気象庁 MSM データ**: これらのデータは京都大学生存圏研究所が運営する生存圏データベースによって収集・配布されたものです（http://database.rish.kyoto-u.ac.jp）。
  *"These data were collected and distributed by Research Institute for Sustainable Humanosphere, Kyoto University (http://database.rish.kyoto-u.ac.jp/index-e.html)."*
- **NOAA GFS データ**: NOAA Global Forecast System (NCEP) 0.25° Open Data distributed via AWS Registry of Open Data (`noaa-gfs-bdp-pds`).
