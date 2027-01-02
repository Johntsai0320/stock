# Feature Map: Stock Dashboard（台美股即時看盤）

## 1. 功能定義（User Perspective）
- 單頁式台美股看板，包含三個主分頁：
  1. **即時看盤**（台積電／0050／台指期／美股四大指數、ADR 溢價、籌碼卡片、台/美股紅綠配色切換）
  2. **股癌選股邏輯**（大盤位階、六大支柱、6 項實戰檢核表、全集數逐字稿關鍵字搜尋）
  3. **股票回測**（延遲載入 `backtest.js`、預設情境與策略參數回測）
- 對應程式碼：`site/index.html`、`site/app.js`、`site/gooaye.js`、`site/backtest.js`、`scripts/fetch-data.mjs`

## 2. 環境前提（Preconditions）
- 靜態頁面可直接以 `site/` 啟動，或依 `.github/workflows/deploy.yml` 經 `esbuild` 壓縮輸出至 `_dist/`。
- 自動化健康檢查：`python3 scripts/smoke_e2e.py --dir site --out-dir smoke-evidence`
- 拆分快照隔離：若目錄缺少 gitignored 的 `live.json`／`history.json`／`gooaye-meta.json`／`gooaye-episodes.json`，`smoke_e2e.py` 會於記憶體依 `data.json` 與 `gooaye-data.json` 照 `fetch-data.mjs` 規格衍生回應，同時將外部即時報價代理網域攔截為空 JSON，確保離線 CI 穩定呈現快照資料。

## 3. 進入路徑與穩定選取器（Selectors）

| 功能區域 | 穩定選取器 | 主要操作與預期狀態 |
| :--- | :--- | :--- |
| 主分頁切換 | `#nav-market`、`#nav-gooaye`、`#nav-backtest` | 切換 `#view-market`、`#view-gooaye`、`#view-backtest` 顯示 |
| 漲跌配色切換 | `#btn-scheme`、`#scheme-label` | 點擊後在 `台股配色`／`美股配色` 間切換 |
| 狀態列 | `#status-text` | 載入完成後不再顯示 `載入中…` |
| 台美股看板卡片 | `#grid-tw`、`#grid-usidx`、`#grid-us`、`#adr-value`、`#fx-value` | 載入後 `#grid-tw` 與 `#grid-usidx` 子元素 > 0 |
| 股癌支柱與檢核表 | `#gooaye-pillars`、`#gooaye-checklist`、`#gooaye-check-score` | 點擊檢核項後分數由 `0 / 6 通過` 變更 |
| 股癌集數搜尋 | `#gooaye-search`、`#gooaye-ep-list` | 輸入關鍵字（如 `50億` 或 `正二`）後更新列表 |
| 回測系統（延遲載入） | `#view-backtest`、`#bt-scenarios`、`#bt-data-badge` | 切換分頁後觸發載入 `backtest.js` 並渲染 `#bt-scenarios` |

## 4. 完成判準與診斷訊號（Observability）
- **完成訊號（Poll until）**：`#grid-tw` 與 `#grid-usidx` 非空、`#status-text` 脫離 `載入中…`、`#gooaye-pillars` 與 `#gooaye-ep-list` 非空、`#bt-scenarios` 非空。
- **錯誤監控**：`consoleErrors == []`、`pageErrors == []`、`localHttpErrors == []`（僅依解析後網域將 Google Fonts 離線憑證錯誤記於 `externalWarnings`，含完整 URL）。
- **留存證據**：`desktop-market.png`、`desktop-gooaye.png`、`desktop-backtest.png`、`mobile-market.png` 與 `report.json`（失敗時亦於 `finally` 強制寫出）。
