# 重構計畫與合併／回測規劃

> 本文記錄於 2026-08-12，作為重構前的基準計畫。本輪先執行「合併 + 冒煙 + 0050 回測與預測」；
> 重構目標 A–D 留待下一輪。

## 一、關鍵發現

### 1. `feat_enhance` 分支無新提交
- `feat_enhance` 指向 commit `79a3723`，恰為它與 `main` 的 merge-base。
- `git log main..feat_enhance` 為空，無任何領先提交。
- **處置：刪除 `feat_enhance` 分支**。

### 2. venv 缺少依賴
- venv 內無 `pytest`；`lightgbm` / `yfinance` 也未安裝（這兩個是 `feat-global-market` 在
  `requirements.txt` 新增的依賴）。
- 目前只有一個測試檔 `tests/unit/test_free_data_client.py`。

### 3. 「0050 回測」目前不存在對應指令
- `analyze-etf`（`src/main.py:622-744`）只做評分與訊號，呼叫
  `MultiFactorModel.score_universe`，未匯入 `BacktestEngine`。
- `BacktestEngine` 只在 `backtest`（`:218`）、`optimize` 的 `_run_backtest_engine`（`:327`）、
  `stock_report.analyze_accuracy` 三處使用，且 `backtest` 用的是
  `get_all_stocks(client)[:max_stocks]`，**不是** `ETF0050_COMPONENTS`。
- `ETF0050_COMPONENTS`（`src/main.py:589-596`）是寫死的 50 檔清單，不會自動更新。

### 4. 「預測」目前是手寫 JSON，無程式自動產出
- `validate_prediction.py` 只負責**讀取** `reports/prediction_record_*.json` 驗證，
  整個 `src/` 沒有任何程式會**寫出**該檔。
- 現存唯一一筆 `reports/prediction_record_20260731.json` 是手動建立的。
- `validate_prediction.py:36,99` 的 `results` list 從未填充，是 bug。

---

## 二、本輪執行範圍（合併 + 冒煙 + 0050 回測與預測）

| 步驟 | 動作 | 是否改動檔案 |
|---|---|---|
| 1 | `git branch -D feat_enhance` | 否 |
| 2 | `pip install pytest pytest-cov yfinance lightgbm` | 改環境 |
| 3 | `git merge --no-ff feat-global-market`，手解 5 檔衝突 | 是（merge commit） |
| 4 | 冒煙：`import src.main` + `check-api` | 否 |
| 5 | 新增 `backtest-etf` CLI，產出 `reports/etf0050_backtest_*.json/png` 與
      `reports/prediction_record_<今天>.json` | 是 |
| 6 | 修 `validate_prediction.py:36,99` 的 `results` list bug | 是 |
| 7 | `python src/main.py backtest-etf --days 90` | 否（產出 reports/） |
| 8 | 兩週後 `python src/validate_prediction.py --record ...` | 否（之後再做） |

### 合併衝突解決策略

| 檔案 | 衝突本質 | 解決策略 |
|---|---|---|
| `.gitignore` | 雙方都在 `data/` 附近加項目 | 取聯集 |
| `src/data/cache_manager.py` | import 順序、`init_db()` 放置 | 採 main 版本 |
| `src/data/finmind_client.py` | main 重構出 `_load()` + `try/except`；分支退回內聯 | **保留 main 的 `_load()` 設計**，丟棄分支重複內聯 |
| `src/data/free_data_client.py` | main 加 `int(stock_id)` 修正、日期遮罩、fallback；分支加 `Retry`、防禦 JSON、`zfill(4)` | **語意合併**：Retry session + main 的 PER int 修正 + fallback |
| `src/data/stock_universe.py` | main 有 `code→stock_id` 重命名守衛與 `fillna`；分支沒有 | 採 main 版本 |

自動合入（無衝突）：`Dockerfile`、`requirements.txt`、`config.py`、`dashboard/app.py`、
`main.py`、`multi_factor.py`、`stock_report.py`。

---

## 三、重構目標（下一輪）

### 目標 A：拆分 `main.py` 巨檔（748 行）
- 抽出 `src/analysis/etf0050.py`：`ETF0050_COMPONENTS`、`_get_reasonable_per`、`analyze_etf`。
- 抽出 `src/backtest/optimizer.py`：`_run_backtest_engine`、`_calculate_rank_ic`、
  `_optimize_weights_from_ic`、`_print_optimization_report`。
- `main.py` 只剩 CLI 與轉發。

### 目標 B：消除重複與死碼
- 重複 `_fallback_stocks`（`free_data_client.py:172` vs `stock_universe.py:40`）→ 合一。
- `MultiFactorRotationStrategy`/`MultiFactorBacktestStrategy` sizing 迴列重複
  （`strategies.py:58-73` vs `:135-150`）→ 抽共用方法。
- 三套 RSI（`technical.py:80`、`features/short_term.py`、`ta` lib）→ 統一。
- 三套訊號規則（`signal.py`、`main.py:score`、`main.py:analyze_etf`）→ 統一進
  `model/signal.py`，分支化為 `signal_mode='rank'|'threshold'`。
- 死 import：`features/*.py` 多處未用的 `numpy`/`loguru` → 移除。
- `signal.filter_high_conviction`（`signal.py:30`）從未被呼叫 → 移除或接線。
- `config.TAX_RATE`（`config.py:17`）已定義但 `TaiwanCommission`（`engine.py:21`）未用
  → 補上賣出 0.3% 證所稅（功能 bug，會高估回測報酬）。

### 目標 C：消除寫死常數
- `ETF0050_COMPONENTS` 寫死 → 改為從資料來源抓取當前 0050 成份股，fallback 寫清單。
- `_get_reasonable_per` 產業 PER 區間 → 移到 `config.py` 的 `INDUSTRY_PER_BANDS`。
- `MultiFactorBacktestStrategy` 的 `rebalance_day=4`（週五）→ 移到 config。

### 目標 D：移除 import 副作用
- `config.py:10-11` import 時建目錄；`scheduler.py:12` import 時 `client = FreeDataClient()`。
  改為 lazy / 在呼叫點建立。

---

## 四、測試驗證計畫

### 本輪最小範圍
- **重構前基準快照**：合併前先跑 `analyze-etf --days 90` 與 `backtest --days 28` 存下
  `reports/etf0050_analysis.json`、`multifactor_report.json` 對照。
- **合併後冒煙**：`import src.main` 不報錯 + `check-api` 兩條 API 通。
- **0050 回測產出驗證**：`backtest-etf` 產出 JSON 含 `total_return_pct`/`sharpe_ratio`/
  `max_drawdown_pct` 三欄為數字；`prediction_record_<今天>.json` 含每檔
  `stock_id`/`close_price`/`expected_direction_2w`/`signal`。

### 下一輪完整 pytest 套組
| 模組 | 測試重點 | 方法 |
|---|---|---|
| `features/*.py` 5 個 | 各 `calc_*_score` 回傳 `[0,1]`、空資料回 `0.5` | 合成 DataFrame |
| `model/multi_factor.py` | 權重加總=1、缺資料回 0.5/None | mock client |
| `model/signal.py` | BUY/HOLD/SELL 邊界 | 合成 scores |
| `data/free_data_client.py` | `_parse_twse_date`、`per_pbr` int/str、Retry | requests-mock |
| `data/cache_manager.py` | set/get 往返、過期失效 | tmp_path |
| `backtest/strategies.py` | sizing lot-rounding、diff 門檻 | 合成 feed |
| `backtest/engine.py` | `TaiwanCommission` 含賣出 0.3% 稅 | 數值斷言 |
| `analysis/etf0050.py` | `_get_reasonable_per` 各產業、清單長度=50 | 斷言 |
| `model/short_term_model.py` | train/predict/save/load | 小樣本 fit |
| `features/short_term.py` | 16 個特徵欄位齊全 | 合成 price_df |

整合測試（新目錄 `tests/integration/`）：
- `test_cli_runner.py`：`CliRunner` 跑 `version`/`weights`/`clear`/`--help`。
- `test_backtest_smoke.py`：3 檔合成跑 `BuyAndHoldStrategy` 5 天不崩。
- `test_etf0050_backtest.py`：`backtest-etf` 用 mock client 產出 JSON。

回歸對拍：重構前後跑同指令比對 `total_score` 排序與 `total_return_pct` 應完全一致。