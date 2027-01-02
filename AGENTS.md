# AGENTS.md — 台美股即時看盤（Stock Dashboard）

## 1. 專案範圍與目錄邊界
- **專案類型**：純靜態 HTML5 / JS / CSS 台美股即時看盤、股癌選股邏輯索引與股票回測儀表板（GitHub Actions 定時更新快照並部署至 GitHub Pages）
- **核心目錄／檔案**：
  - `site/index.html`：即時看盤、股癌選股邏輯、股票回測三個主分頁
  - `site/app.js`：快照載入（`live.json` + `history.json` / `data.json` fallback）、配色切換、圖表與延遲載入 `backtest.js`
  - `site/gooaye.js`：股癌大盤位階、六大支柱、檢核表與逐字稿索引（`gooaye-meta.json` + `gooaye-episodes.json` / `gooaye-data.json` fallback）
  - `site/backtest.js`：延遲載入之策略回測引擎
  - `site/vendor/`：本地 `lightweight-charts` 函式庫
  - `scripts/fetch-data.mjs`：市場數據抓取與 JSON 拆分腳本
- **單一真相來源（SSOT）**：`site/data.json`、`site/gooaye-data.json`、`site/index.html`、`.github/workflows/deploy.yml`
- **嚴禁提交檔案**：`_dist/`、`smoke-evidence/`、`site/live.json`、`site/history.json`、`site/gooaye-meta.json`、`site/gooaye-episodes.json`、`.env`、`cookies.txt`

## 2. 架構約定
- 維持 `site/backtest.js` 延遲載入，勿改為首頁靜態阻塞 `<script>`。
- 維持 `deploy.yml` 與 `ci-smoke.yml` 的 `esbuild` 壓縮與 `site/vendor/` 複製清單一致。
- 若調整 JSON 拆分 schema（`scripts/fetch-data.mjs`），須同步更新 `site/app.js`、`site/gooaye.js` 與 `scripts/smoke_e2e.py`。
- 任何介面結構或關鍵 ID 異動須同步更新 [docs/feature-map/dashboard.md](docs/feature-map/dashboard.md)。

## 3. 跨平台一鍵驗收指令
- **JS 語法檢查**：
  `node --check site/app.js && node --check site/gooaye.js && node --check site/backtest.js && node --check scripts/fetch-data.mjs`
- **Playwright 無頭瀏覽器實機 Smoke 驗證**：
  `python3 scripts/smoke_e2e.py --dir site --out-dir smoke-evidence`
  （壓縮產物驗證改傳 `--dir _dist`；通過門檻為 `console.error == 0`、`pageerror == 0`、本機 HTTP 與請求錯誤 == 0，三頁籤皆正常渲染且截圖與 `report.json` 寫入磁碟。）

## 4. 已知踩坑與回歸清單
- `live.json` / `history.json` / `gooaye-meta.json` / `gooaye-episodes.json` 為 CI 動態產生並列入 `.gitignore`；乾淨 checkout 下由 `smoke_e2e.py` 依 `fetch-data.mjs` 規格於記憶體即時衍生，避免無謂的本機 404。
- 勿在 CI 觸發或修改 `.github/workflows/deploy.yml` 的高頻定時排程迴圈。

## 5. 人機權責邊界
- **Agent 可自主執行**：JS 語法檢查、Playwright 實機 Smoke 驗證、於 feature 分支修復與本機 commit、產出證據卡。
- **必須由老闆決策**：合併至 `main`、變更 `deploy.yml` 排程頻率或資料來源、變更 GitHub Pages 設定。
