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

### CLI 常用指令

```bash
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

# 0050 成份股多因子分析
python3 src/main.py analyze-etf --days 90 --top-n 15 --output reports/etf0050_analysis.csv

# 預測驗證（兩週後執行）
python3 src/validate_prediction.py --record reports/prediction_record_20260803.json

# 執行每日更新
python3 src/main.py schedule

# 啟動儀表板
python3 src/main.py dashboard

# 清除快取
python3 src/main.py clear

# 查看權重
python3 src/main.py weights
```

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
