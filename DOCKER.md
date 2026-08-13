# 使用 Docker 部署

本專案支援使用 Docker 容器化部署，方便在不同環境中執行分析、回測與儀表板。

## 1. 映像檔建置

專案採用**多階段建置**（`builder` + `runtime`），最終映像檔只含必要執行階依賴，體積較小：

```bash
docker build -t stock-analysis .
```

> 建置階段會安裝 `requirements.txt` 內所有依賴（含 `yfinance`、`lightgbm` 等）到 `/root/.local`，再複製到 runtime stage。

## 2. 單次執行 CLI（`docker run`）

`ENTRYPOINT` 已設為 `python src/main.py`，所以 `docker run` 後面直接接 CLI 參數即可。

### 2.1 基本指令範例

```bash
# 顯示版本
docker run --rm stock-analysis version

# 檢查 API 連線狀態
docker run --rm stock-analysis check-api

# 分析單一個股（產出文字報告）
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis analyze 2330 --years 2

# 多因子批次評分
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis score --max-stocks 50
```

### 2.2 回測與 0050 分析

```bash
# 多因子回測（最近 28 天，最多 25 檔）
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis backtest --days 28 --max-stocks 25 --strategy multifactor

# 0050 成份股分析（評分 + PER 合理價位）
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis analyze-etf --days 90 --top-n 15 \
    --output reports/etf0050_analysis.csv

# 0050 回測 + 預測紀錄產出（供兩週後驗證）
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis backtest-etf --days 90

# 因子 Rank IC 分析 + 權重優化
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis optimize --days 28 --max-stocks 25
```

### 2.3 全球市場（TW / US / JP）

CLI 支援 `--market` 全域選項切換市場（預設 `TW`）：

```bash
# 分析美股個股（使用 yfinance）
docker run --rm -v $(pwd)/data:/app/data \
    stock-analysis --market US analyze AAPL

# 分析日股個股（yfinance，自動加上 .T 後綴）
docker run --rm -v $(pwd)/data:/app/data \
    stock-analysis --market JP analyze 7203
```

> **注意**：US/JP 市場價提供股價技術面評分；基本面/籌碼面/權證/情緒因子因資料源差異會回退為 0.5（中性）。

### 2.4 短期預測模型（LightGBM）

```bash
# 訓練短期預測模型（首次需先訓練）
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/models:/app/models \
    stock-analysis train-model --max-stocks 100 --years 2

# 產出本週買賣建議
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/models:/app/models \
    stock-analysis weekly-signal --top-n 5
```

### 2.5 預測驗證（兩週後執行）

`backtest-etf` 會自動產出 `reports/prediction_record_<日期>.json`。兩週後執行驗證：

```bash
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis python src/validate_prediction.py \
    --record reports/prediction_record_YYYYMMDD.json
```

> 若準確率 ≥ 80%，建議將模型權重更新至 `src/config.py`。

## 3. 資料持久化

掛載以下目錄以保存快取與產出：

| 容器路徑 | 用途 | 是否必要 |
|---|---|---|
| `/app/data` | SQLite 快取 (`cache.db`)、歷史價量 | **必要**（避免重複下載） |
| `/app/reports` | 回測報告（JSON/PNG/CSV）、預測紀錄 | 視指令而定 |
| `/app/models` | LightGBM 訓練產出的模型檔 | 僅 `train-model` / `weekly-signal` 必要 |

範例：

```bash
-v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports -v $(pwd)/models:/app/models
```

## 4. 環境變數

| 變數 | 預設 | 說明 |
|---|---|---|
| `FINMIND_TOKEN` | (空) | FinMind API Token；未設定則使用匿名模式（每小時 300 次請求）。設定後可提高限額。 |
| `PYTHONUNBUFFERED` | 1 | 容器內即時輸出 log |
| `PYTHONPATH` | `/app` | 確保 `src.*` 可匯入 |

設定 Token：

```bash
docker run --rm -e FINMIND_TOKEN=your_token_here -v $(pwd)/data:/app/data \
    stock-analysis check-api
```

## 5. Docker Compose 長期服務

`docker-compose.yml` 預設啟動兩個服務：

```bash
# 建置並背景啟動
docker-compose up -d

# 查看日誌
docker-compose logs -f

# 停止
docker-compose down
```

### 服務說明

| 服務 | 指令 | 說明 | Port |
|---|---|---|---|
| `dashboard` | `dashboard` | Streamlit 互動式儀表板 | `8501:8501` |
| `scheduler` | `schedule --daemon` | 每日 18:30 自動更新價量與 PER/PBR（周一至周五） | — |

啟動後於瀏覽器訪問 `http://localhost:8501` 啟用儀表板。

### 自訂 compose

若要新增其他常駐服務（例如定期跑 `backtest-etf`），可仿照既有服務在 `docker-compose.yml` 新增：

```yaml
  etf-backtest:
    build: .
    container_name: stock-analysis-etf
    command: backtest-etf --days 90
    volumes:
      - ./data:/app/data
      - ./reports:/app/reports
    environment:
      - FINMIND_TOKEN=${FINMIND_TOKEN:-}
    networks:
      - stock-network
    restart: "no"
```

## 6. 互動式選單

容器內也可進入互動式選單（同本機執行 `python src/main.py`）：

```bash
docker run --rm -it -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis menu
```

選單涵蓋：check-api / analyze / score / backtest / dashboard / schedule / weights / train-model / weekly-signal / clear。

## 7. 注意事項

- **網路**：`docker-compose.yml` 配置 `stock-network`（bridge 模式），確保容器能存取外部金融 API（TWSE OpenAPI、FinMind、yfinance）。單次 `docker run` 預設使用 host 橋接網路，可直接存取外部。
- **API 限流**：匿名模式 FinMind 限每小時 300 次；`FreeDataClient` 已內建 `urllib3` Retry（3 次重試、backoff 0.5、針對 429/5xx），並以 SQLite 快取降低重複請求。建議正式使用設定 `FINMIND_TOKEN`。
- **映像檔體積**：多階段建置剝離了 `build-essential` 等編譯工具，runtime 映像檔只含執行期依賴。
- **資料源**：
  - **TW**：TWSE OpenAPI（PER/PBR/殖利率，免 Token）+ FinMind（股價/營收/法人/融資/股利，匿名或 Token）+ twstock（備用）
  - **US/JP**：yfinance
- **模型檔**：`models/short_term_model.txt` 由 `train-model` 產出，需掛載 `/app/models` 才能在容器間共用。`.gitignore` 預設忽略 `models/`。