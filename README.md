# 台股多因子分析系統

Taiwan Stock Multi-Factor Analysis System

## 功能

- **多因子評分**：對台股上市櫃股票進行五大維度評分（基本面 30%、籌碼面 25%、技術面 20%、權證 10%、市場情緒 15%）
- **個股分析**：輸入股票代號取得完整多因子評估報告（評分、訊號、價格趨勢、建議）
- **回測引擎**：支援多因子輪動、買入持有、等權重等多種策略，含手續費/稅/滑價模型
- **回測優化**：自動計算因子 Rank IC，根據近期預測能力動態調整權重
- **0050 成份股分析**：針對 ETF 成份股進行批量多因子評分，附合理 PER 與建議買進價位
- **預測驗證**：兩週後自動驗證方向準確率，達 80% 以上建議更新模型
- **排程更新**：每日自動更新資料（排程器）
- **即時儀表板**：Streamlit 互動式視覺化介面
- **免 API Token**：資料來自 TWSE OpenAPI + FinMind 匿名模式，無需註冊即可使用

## 系統架構

```
src/
├── main.py              # CLI 入口 (analyze/score/backtest/schedule/dashboard)
├── config.py            # 全域設定（權重、回測參數、排程）
├── data/
│   ├── free_data_client.py   # 免 Token 資料客戶端（TWSE OpenAPI + FinMind 匿名）
│   ├── finmind_client.py     # FinMind 包裝層（Token 選用）
│   ├── cache_manager.py      # SQLite 快取層
│   ├── scheduler.py          # 每日排程更新
│   └── stock_universe.py     # 股票清單管理
├── features/
│   ├── fundamental.py    # 基本面評分
│   ├── institutional.py  # 籌碼面評分
│   ├── technical.py      # 技術面評分
│   ├── warrant.py        # 權證評分
│   └── sentiment.py      # 市場情緒評分
├── model/
│   ├── multi_factor.py   # 多因子模型
│   └── signal.py         # 訊號生成
├── backtest/
│   ├── engine.py         # backtrader 引擎
│   ├── strategies.py     # 交易策略
│   └── report.py         # 回測報告（圖表 + JSON）
├── analysis/
│   └── stock_report.py   # 個股分析報告
└── dashboard/
    └── app.py            # Streamlit 儀表板
```

## 安裝

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## 使用方式

### 互動式選單 (推薦)

只需執行主程式即可進入引導式選單：

```bash
python3 src/main.py
```

### 市場選擇

所有指令皆支援 `--market` 全域選項切換市場（預設 `TW`）：

```bash
# 台股（預設，資料源：TWSE OpenAPI + FinMind）
python3 src/main.py --market TW analyze 2330

# 美股（資料源：yfinance）
python3 src/main.py --market US analyze AAPL

# 日股（yfinance，自動加上 .T 後綴）
python3 src/main.py --market JP analyze 7203
```

> ⚠️ US/JP 市場價提供股價技術面評分；基本面/籌碼面/權證/情緒因子因資料源差異會回退為 0.5（中性）。

### CLI 常用指令

```bash
# 顯示版本
python3 src/main.py version

# 檢查 API 連線
python3 src/main.py check-api

# 分析單一個股
python3 src/main.py analyze 2330
python3 src/main.py analyze 2317 --years 2 --json

# 多因子評分（批次）
python3 src/main.py score --max-stocks 50

# 回測（支援動態日期與多策略）
python3 src/main.py backtest --days 28 --strategy multifactor --max-stocks 25
python3 src/main.py backtest --start 2023-01-01 --end 2026-01-01 --strategy buyhold

# 回測優化：自動分析因子 Rank IC 並調整權重
python3 src/main.py optimize --days 28 --max-stocks 25

# 0050 成份股多因子分析（評分 + PER 合理價位 + 訊號）
python3 src/main.py analyze-etf --days 90 --top-n 15 --output reports/etf0050_analysis.csv

# 0050 回測 + 預測紀錄產出（多因子 vs Buy&Hold，並自動寫出 prediction_record）
python3 src/main.py backtest-etf --days 90

# 短期預測模型訓練（LightGBM，首次使用前需先訓練）
python3 src/main.py train-model --max-stocks 100 --years 2

# 本週買賣建議（依短期模型預測，需先 train-model）
python3 src/main.py weekly-signal --top-n 5

# 預測驗證（兩週後執行）
python3 src/validate_prediction.py --record reports/prediction_record_YYYYMMDD.json

# 執行每日更新
python3 src/main.py schedule

# 啟動儀表板
python3 src/main.py dashboard

# 清除快取
python3 src/main.py clear

# 查看權重
python3 src/main.py weights
```

### 0050 回測與預測流程

`backtest-etf` 是 0050 專屬的一鍵流程，會依序執行：

1. **多因子策略回測**：對 50 檔 0050 成份股跑 `MultiFactorBacktestStrategy`（每週五再平衡）
2. **Buy&Hold 基準回測**：同窗口買入持有作對照
3. **預測紀錄產出**：依當日評分排名，前 10 名為 BUY（預期 `up`）、後 5% 為 SELL（預期 `down`），寫入 `reports/prediction_record_<日期>.json`

兩週後執行 `validate_prediction.py` 比對實際股價方向，若準確率 ≥ 80% 建議更新模型權重至 `src/config.py`。

```bash
# Step 1: 跑 0050 回測並產出預測紀錄
python3 src/main.py backtest-etf --days 90

# Step 2: 兩週後驗證
python3 src/validate_prediction.py --record reports/prediction_record_<日期>.json
```

Docker 環境的使用方式詳見 [DOCKER.md](DOCKER.md)。

## 現股交易與投資組合

使用 `python src/main.py dashboard` 開啟本機網頁。選「現股交易」可用代號或名稱找股票、預覽委託、確認送單，並在右側查看庫存、委託和成交。選「多因子分析」可切換到原有分析頁。終端使用 `python src/main.py trade menu`，也可從主選單按 `T` 進入買賣及帳務選單。正式交易網頁需由本機位址直接啟動，Docker 儀表板可用於模擬和分析。

下單和預覽共用證交所與櫃買中心的證券名錄驗證，會顯示核對到的股票名稱與市場。首版交易範圍為上市櫃四碼普通股與純數字 ETF。像 `2001` 這類名錄查無的代號會在第一階段擋下，合法代號仍須通過券商當日的交易條件。[證交所上市證券名錄](https://isin.twse.com.tw/isin/C_public.jsp?strMode=2) · [上櫃證券名錄](https://isin.twse.com.tw/isin/C_public.jsp?strMode=4)

交易指令預設使用本機模擬帳戶，起始資金為新台幣 100 萬元。數量一律輸入股數，整張與零股分單。所有委託為現股當日限價單，賣單受可賣股數與未成交委託限制。

```bash
python src/main.py trade account
python src/main.py trade order buy 2330 5 100 --preview
python src/main.py trade order buy 2330 5 100
python src/main.py trade simulate-fill <ORDER_ID> 3 99
python src/main.py trade orders
python src/main.py trade fills
python src/main.py trade cancel <ORDER_ID>
python src/main.py trade order sell 2330 3 100
```

以上價格只用於示範本機模擬流程。凱基正式或測試環境需另安裝 `python -m pip install kgisuperpy`，依凱基官方流程簽署 API 文件並安裝憑證元件。啟動程式前在本機環境設定 `KGI_ACCOUNT`（凱基證券帳號）、`KGI_PERSON_ID`、`KGI_PASSWORD`。先以 `trade --broker kgi-sim account` 或介面的「凱基測試」核對帳戶，再測試查單、下單、撤單。測試環境使用估計的模擬資金。憑證、帳號及密碼放在本機。[凱基官方安裝與憑證](https://superpy.kgieworld.com.tw/kgipythonapi/guide/tw/prefix) · [開通與測試](https://superpy.kgieworld.com.tw/kgipythonapi/guide/tw/terms)

完成凱基測試及正式開通後，用 `trade --broker kgi-live account` 核對帳務。正式送單須設定 `KGI_LIVE_ENABLED=1` 與 `TRADE_MAX_NOTIONAL`（每筆含預估費用的台幣上限）。正式買進時先在中國信託核對銀行餘額，再填入介面或使用 `trade --broker kgi-live --settlement-cash <銀行餘額> order … --preview`。系統會預留凱基交割款及未成交買單。買進、賣出與撤單均須手動確認，成交狀態以券商回報為準。既有永豐指令 `sinopac-sim` 與 `live` 可繼續使用。[凱基交割金額介面](https://superpy.kgieworld.com.tw/kgipythonapi/guide/tw/accountSettleAmt)

送單逾時時，先執行 `trade --broker kgi-live orders` 及 `trade --broker kgi-live reconcile`。當日能比對到同一筆委託時，系統在下次送單前自動對帳。若仍無法比對，向券商查明並核對資金及庫存後，用 `trade --broker kgi-live reconcile <TAG> --reference <券商查證編號>` 留存結果、解除鎖定。

```bash
python src/main.py portfolio signals 2330 2317 --drafts
python src/main.py schedule --daemon --watch 2330 --watch 2317
python src/main.py portfolio performance data/valuations.csv
python src/main.py portfolio backtest data/history --start 2020-01-02 --end 2025-12-31 \
  --out-of-sample 2024-01-02 --max-drawdown 20 --output reports/portfolio_backtest.json
```

每日排程依台北時間於平日收盤後更新持倉報告。加上 `--portfolio-broker kgi-live` 可查閱凱基現股持倉。使用 `portfolio signals --valuations data/valuations.csv` 或排程的 `--portfolio-valuations data/valuations.csv` 提供正式帳戶的每日淨值，系統以與行情同一收盤日的淨值判斷持倉占比和是否超出上限。分析草稿需另在交易介面確認送出。第二階段檢查行情日期、資料缺漏和回測品質，並用實際帳戶報酬和樣本外回測追蹤多年年化淨總報酬 10%～20% 的目標。

| 輸入 | 欄位與規則 |
| --- | --- |
| 每日淨值 `valuations.csv` | `date,equity`，選填 `external_flow,traded_notional,trading_cost`。以已扣交易成本、含息的收盤淨值填報。入金為正、出金為負，時間加權報酬將外部資金流視為當日收盤後入帳。 |
| `prices.csv` | `date,symbol,open,close`，提供未還原且可交易的開收盤價，包含歷史上已下市的標的。無成交或停牌日省略該股票的列。 |
| `universe.csv` | `date,symbol`，每個日期提供當時完整的投資範圍，沿用至下一份快照。回測起日前需已有快照。 |
| `factors.csv` | `available_date,symbol,fundamental,institutional,technical,warrant,sentiment`，以分數實際可取得的日期入檔。資料須在當日收盤前後的決策時點已公布，分數範圍 0～1。 |
| `actions.csv` | `date,symbol,kind,value`，可填每股現金股利 `dividend`、新舊股數比 `split` 或下市時每股可收回金額 `exit`。股利使用除息日，提供 `payment_date` 可將可用現金延後到實際入帳日，省略時以除息日入帳估算。無公司行動時仍須提供表頭。 |
| 自備含息基準 | `date,close`，傳入 `--benchmark`。預設向證交所取發行量加權股價報酬指數。分析 0050 歷史成份股時，使用 `--universe 0050 --benchmark <0050含息買入持有CSV>`。 |

歷史回測每週最後一個交易日收盤後選股，於下一個交易日用開盤價和滑價估計成交，包含手續費、交易稅、股利及公司行動。固定權重沿用至樣本外，報告包含逐年、逐月、換手率、成本和最大回撤。專案既有的短期回測與今日成份股清單可用於探索。正式的歷史績效評估需用上表的歷史資料快照。[證交所含息指數](https://www.twse.com.tw/zh/indices/taiex/mfi94u.html)

---

## 回測優化與 0050 分析流程

### 流程圖

```mermaid
flowchart TD
    A[啟動分析] --> B{選擇模式}
    B -->|回測優化| C[python src/main.py optimize]
    B -->|0050分析| D[python src/main.py analyze-etf]
    B -->|個股回測| E[python src/main.py backtest]

    C --> C1[取得股票清單<br/>max-stocks=25]
    C1 --> C2[預載價格資料<br/>2026-07-03 ~ 2026-07-31]
    C2 --> C3[執行原始權重<br/>多因子回測]
    C3 --> C4[計算因子 Rank IC<br/>評估預測能力]
    C4 --> C5{有正IC因子?}
    C5 -->|是| C6[混合原始權重<br/>50% + IC 50%]
    C5 -->|否| C7[保留原始權重]
    C6 --> C8[執行優化權重回測]
    C7 --> C8
    C8 --> C9[執行 Buy&Hold<br/>基準回測]
    C9 --> C10[輸出對比報告<br/>reports/optimization_report.json]

    D --> D1[載入 0050<br/>50檔成份股]
    D1 --> D2[執行多因子評分<br/>基本面 + 技術面 + 籌碼面]
    D2 --> D3[查詢 TWSE PER/PBR<br/>計算合理價位]
    D3 --> D4[產生訊號<br/>BUY / HOLD / SELL]
    D4 --> D5[輸出報表<br/>CSV + JSON]

    E --> E1[指定 3 檔股票<br/>2330/2308/2301]
    E1 --> E2[動態再平衡<br/>每週五打分選股]
    E2 --> E3[回測 4 週績效<br/>報酬/Sharpe/MaxDD]
    E3 --> E4[記錄選股明細<br/>供兩週後驗證]

    C10 --> F[記錄預測結果<br/>prediction_record_YYYYMMDD.json]
    D5 --> F
    E4 --> F
    F --> G[兩週後執行<br/>validate_prediction.py]
    G --> H{準確率 >= 80%?}
    H -->|是| I[建議更新<br/>模型權重]
    H -->|否| J[保留原始<br/>權重配置]
```

### 執行指令紀錄

#### 1. 回測優化流程

```bash
# Step 1: 執行最近 4 週回測 + 因子 Rank IC 分析 + 權重優化
python src/main.py optimize --days 28 --max-stocks 25

# 輸出檔案
# - reports/optimization_report.json
# - reports/multifactor_report.json / .png
# - reports/buyhold_report.json / .png
```

**執行結果範例**（2026-07-03 ~ 2026-07-31）：

| 策略 | 報酬率 | Sharpe | MaxDD |
|------|--------|--------|-------|
| 原始多因子 | -1.64% | -0.0027 | 14.75% |
| 優化多因子 | -1.64% | -0.0027 | 14.75% |
| Buy&Hold | 0.00% | 0.0000 | 0.00% |

> 因子 IC 均為負值或零，系統採取穩健策略，不貿然調整權重。

#### 2. 0050 成份股分析

```bash
# Step 2: 分析 0050 全部 50 檔成份股
python src/main.py analyze-etf --days 90 --top-n 15 --workers 12 \
  --output reports/etf0050_analysis.csv

# 輸出檔案
# - reports/etf0050_analysis.csv
# - reports/etf0050_analysis.json
```

**分析結果摘要**（2026-08-03）：

- 總分第一名：**2357 華碩**（0.487，PER 14.47x，HOLD）
- 買進建議：0 檔（市場整體偏高）
- 賣出建議：17 檔（PER 過高，如創意 97x、聯發科 58x、台達電 52x）

#### 3. 個股預測與驗證

```bash
# Step 3: 分析特定個股並記錄預測
# （已內建於 analyze-etf / backtest 指令中，自動產出）

# Step 4: 兩週後驗證準確率
python src/validate_prediction.py \
  --record reports/prediction_record_20260803.json

# 若準確率 >= 80%，建議更新模型權重至 config.py
```

### 資料流程

```mermaid
sequenceDiagram
    participant User
    participant CLI as main.py
    participant Data as FreeDataClient
    participant TWSE as TWSE OpenAPI
    participant FM as FinMind API
    participant Model as MultiFactorModel
    participant BT as BacktestEngine
    participant Report as Report Generator

    User->>CLI: 執行 optimize / analyze-etf
    CLI->>Data: 請求股票清單 + 價格
    Data->>TWSE: 查詢 PER/PBR/殖利率
    Data->>FM: 查詢股價/營收/法人/融資
    TWSE-->>Data: PER/PBR JSON
    FM-->>Data: 各資料集 DataFrame
    Data->>Data: SQLite 快取寫入
    Data-->>CLI: 回傳乾淨資料
    CLI->>Model: 執行多因子打分
    Model->>Model: 基本面(30%) + 籌碼面(25%)<br/>+ 技術面(20%) + 權證(10%) + 情緒(15%)
    Model-->>CLI: 每檔股票總分
    CLI->>BT: 建立回測引擎
    BT->>BT: 每週五再平衡 + 台股手續費模型
    BT-->>CLI: 回測結果
    CLI->>Report: 產生報表
    Report-->>CLI: JSON + PNG + CSV
    CLI-->>User: 顯示績效與建議
```

---

### Dashboard

```bash
python3 src/main.py dashboard
```

瀏覽器開啟 `http://localhost:8501`

## 資料來源

- **TWSE OpenAPI** (`openapi.twse.com.tw`)：本益比、股價淨值比、現金殖利率 — 免 Token
- **FinMind**（匿名模式）：股價、營收、三大法人、融資融券、股利 — 每小時 300 次
- **twstock**：備用股價資料源

## 環境變數

| 變數 | 必要 | 說明 |
|------|------|------|
| `FINMIND_TOKEN` | 否 | FinMind Token（未設定則匿名模式，每小時 300 次） |

## License

MIT
