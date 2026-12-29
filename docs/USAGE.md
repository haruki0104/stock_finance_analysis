# 使用指南

這份文件是專案的單一入口：從安裝、環境變數、指令總覽到常見故障排除。
研究與交易的分工細節另見 [研究與績效分析](RESEARCH.md)、[現股交易操作](TRADING.md)、
[Docker 操作](../DOCKER.md)。

> 重要界線：研究訊號與回測**不會自動送單**。所有券商委託都要在交易介面逐筆人工確認。
> 年化 10%～20% 是使用者的績效目標，不是系統承諾。

## 1. 環境需求

- Python 3.10 以上（Dockerfile 使用 `python:3.10-slim`）
- 需要網路存取 TWSE OpenAPI、FinMind、yfinance
- 只有「凱基正式交易」需要額外的官方 SDK 與憑證元件；研究與本機模擬不需要

## 2. 安裝

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

驗證安裝：

```bash
python src/main.py version
python src/main.py --help
```

## 3. 環境變數

本專案**不會自動載入 `.env` 檔**（原始碼中沒有任何 `load_dotenv()` 呼叫）。
`.env.example` 只是欄位範本；實際使用時請在目前的 shell 以 `export` 設定，
或用 `set -a; source .env; set +a` 自行載入。

### 研究用（選填）

| 變數 | 用途 | 未設定時 |
| --- | --- | --- |
| `FINMIND_TOKEN` | FinMind API Token | 匿名模式，每小時 300 次請求 |

### 凱基現股交易

| 變數 | 用途 | 未設定時 |
| --- | --- | --- |
| `KGI_ACCOUNT` | 凱基證券帳號 | 連線即失敗，顯示「請在本機設定 KGI_ACCOUNT」 |
| `KGI_PERSON_ID` | 身分證字號 | 同上 |
| `KGI_PASSWORD` | 登入密碼 | 同上 |
| `KGI_LIVE_ENABLED` | 設為 `1` 才允許正式送單／撤單 | 正式送單與撤單被拒絕 |
| `TRADE_MAX_NOTIONAL` | 正式單筆金額上限（台幣，須為正數） | 正式買單被拒絕 |

`SETTLEMENT_CASH_TWD` 不是程式讀取的變數，只是文件範例中用來放中國信託交割戶餘額的
shell 變數，值透過 `--settlement-cash` 傳入。每筆正式買單預覽時重新核對一次。

### 永豐（相容保留，非主要券商）

`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`、`SHIOAJI_ACCOUNT`、
`SHIOAJI_CA_PATH`、`SHIOAJI_CA_PASSWORD`、`TRADE_LIVE_ENABLED`。

### 安全原則

- 密碼、身分證字號、憑證**只放在本機環境變數或憑證檔**，不要寫進任何會被提交的檔案。
- 憑證檔（`*.pfx`／`*.p12`）與 `data/`、`models/`、`.env` 已在 `.gitignore`。
- 正式交易介面只允許本機回環位址，不要用 `--bind 0.0.0.0`，也不要透過 Docker 連正式帳戶。

## 4. 指令總覽

所有指令都從 `python src/main.py` 進入。不加子命令會進互動式選單。

### 4.1 研究與分析

```bash
# 個股分析（台股；會先核對上市櫃名錄）
python src/main.py analyze 2330
python src/main.py analyze 2317 --years 2 --json

# 多因子批次評分
python src/main.py score --max-stocks 50

# 0050 成份股分析與回測
python src/main.py analyze-etf --days 90 --top-n 15 --output reports/etf0050_analysis.csv
python src/main.py backtest-etf --days 90

# 策略回測與因子優化
python src/main.py backtest --days 90 --strategy multifactor --max-stocks 25
python src/main.py optimize --days 90 --max-stocks 25

# 買賣價位評估（個股或貴金屬）
python src/main.py levels 2330
python src/main.py levels GC=F --years 2
python src/main.py metals

# 短期模型與每週訊號
python src/main.py train-model --max-stocks 100 --years 2
python src/main.py weekly-signal --top-n 5

# 兩週後驗證方向（YYYYMMDD 換成實際檔名日期）
python src/validate_prediction.py --record reports/prediction_record_YYYYMMDD.json

# 其他
python src/main.py check-api
python src/main.py weights
python src/main.py clear [--dataset NAME]
python src/main.py schedule
```

### 4.2 投資組合

```bash
python src/main.py portfolio signals 2330 2317 --drafts
python src/main.py portfolio performance data/valuations.csv
python src/main.py portfolio backtest data/history --start 2020-01-02 --end 2025-12-31
```

### 4.3 圖形介面

```bash
# 預設只監聽 127.0.0.1
python src/main.py dashboard
```

左側有三個頁面：**現股交易**、**多因子分析**、**價位評估**。

### 4.4 現股交易

```bash
# 進入中文交易選單
python src/main.py trade menu

# 本機模擬（預設，資金 100 萬台幣，資料在 data/paper_trading.db）
python src/main.py trade account
python src/main.py trade order buy 2330 5 100 --preview
python src/main.py trade order buy 2330 5 100      # 會再次要求確認
python src/main.py trade orders
python src/main.py trade fills
python src/main.py trade simulate-fill ORDER_ID 3 99
python src/main.py trade cancel ORDER_ID

# 凱基測試
python src/main.py trade --broker kgi-sim account

# 凱基正式（需先設定 KGI_LIVE_ENABLED 與 TRADE_MAX_NOTIONAL）
python src/main.py trade --broker kgi-live --settlement-cash 500000 \
  order buy 2330 5 2000 --preview

# 送單逾時後的待對帳查詢
python src/main.py trade --broker kgi-live reconcile
python src/main.py trade --broker kgi-live reconcile TAG --reference '券商查證編號'
```

`--broker` 可選 `paper`（預設）、`kgi-sim`、`kgi-live`、`sinopac-sim`、`live`。

### 4.5 市場選項

全域 `--market TW|US|JP`（預設 `TW`）**只影響部分指令**：

- `analyze`、`score`、`backtest`、`optimize`、`analyze-etf`、`backtest-etf`、
  `train-model`、`weekly-signal`、`schedule` 固定使用台股資料源。
- `analyze` 只在 `--market TW` 時做上市櫃名錄檢查，但查詢一律走台股資料源，
  所以不要用它分析 `AAPL` 或 `7203`。
- `score --market US|JP` 會在列出股票池時失敗（這兩個 client 只實作 `stock_price`）。
- 美股／日股只在圖形介面「多因子分析」與「價位評估」頁透過 yfinance 取價。

## 5. 資料與產出位置

| 路徑 | 內容 | 是否進版控 |
| --- | --- | --- |
| `data/cache.db` | SQLite 行情快取 | 否 |
| `data/paper_trading.db` | 本機模擬帳戶 | 否 |
| `data/trading-*.db` | 各交易環境的委託日誌 | 否 |
| `reports/` | 回測報告（JSON／PNG／CSV）、預測紀錄 | 否（`*.png`／`*.json`／`*.csv`） |
| `models/` | LightGBM 訓練產出 | 部分（見下方注意事項） |

> 注意：`.gitignore` 有 `models/` 規則，但 `models/short_term_model.txt` 與
> `models/short_term_model_reg.txt` 目前仍被版控追蹤（在加入忽略規則前就已提交）。
> 這兩者只要還在索引中，`.gitignore` 就不會生效。

## 6. 測試

```bash
./venv/bin/python -m pytest          # 目前 94 passed
```

`pytest.ini` 已加入 `-p no:launch_ros -p no:launch_testing`。若你的 shell 曾
`source /opt/ros/jazzy/setup.bash`，ROS 的 pytest plugin 會被自動載入並讓
venv 的 pytest 直接 INTERNALERROR；這兩個選項在沒有 ROS 的環境是無害的。

## 7. 常見故障排除

| 症狀 | 原因與處理 |
| --- | --- |
| `請在本機設定 KGI_ACCOUNT` | 尚未 `export` 凱基環境變數 |
| `正式送單或撤單前，請先完成凱基測試並設定 KGI_LIVE_ENABLED` | 缺 `KGI_LIVE_ENABLED=1` |
| `正式下單需先設定正數 TRADE_MAX_NOTIONAL` | 缺 `TRADE_MAX_NOTIONAL` 或值非正數 |
| `中國信託餘額已超過兩分鐘，請重新核對後預覽` | 交割款有 120 秒時效，重新核對後再預覽 |
| `XXX 不在支援的上市櫃股票或 ETF 名錄中` | 代號錯誤，或名錄服務暫時不可用（可稍後重試） |
| `凱基 SuperPy 缺少 Linux 憑證元件 libCGCrypt.so` | 依官方指引安裝憑證元件 |
| `委託 TAG 送出結果未明，請先查詢券商委託紀錄` | **不要重送**，先 `trade orders`／`reconcile` |
| FinMind 匿名模式被限流 | 設定 `FINMIND_TOKEN`，或等快取生效 |

## 8. 送單前的固定檢查清單

1. 確認介面顯示的**券商與帳戶**正確（帳號只會顯示後四碼）。
2. 確認標的、買賣方向、股數（整股／零股分單）、限價。
3. 買單確認可用資金與單筆上限；正式買單另需核實中國信託交割戶餘額。
4. 賣單確認可賣股數（受持倉、券商回報與未成交賣單限制）。
5. 逐筆確認後才送出；成交狀態以券商回報為準。

## 9. 授權

README 標示 MIT，但專案目前**沒有 `LICENSE` 檔**。若要對外發布，請補上正式授權文件。
