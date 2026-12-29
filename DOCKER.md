# 使用 Docker 部署

本專案支援使用 Docker 容器化部署，方便在不同環境中執行分析、回測與儀表板。

研究和現股交易的功能邊界、使用步驟與風險檢查分別整理於 [研究與績效分析](docs/RESEARCH.md) 和 [現股交易操作](docs/TRADING.md)。Docker 適合研究和模擬交易；凱基正式交易請依交易文件在受控的本機環境執行，不要透過容器網路公開正式帳戶介面。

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

### 2.3 市場選項與資料源

`analyze`、`backtest`、`optimize`、`analyze-etf`、`backtest-etf`、`train-model`、`weekly-signal` 與 `schedule` 固定使用台股 `FreeDataClient`。`--market US` 或 `--market JP` 不會把這些指令切到 yfinance，也不會自動把日股代號加上 `.T`。`analyze` 只在 `--market TW` 時先做上市櫃名錄檢查。

```bash
# 台股個股分析
docker run --rm -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis analyze 2330
```

`score` 和 `check-api` 會拿到所選市場的 client。`score --market US` 或 `JP` 在列出股票池時會失敗，因為這兩個 client 只有 `stock_price`，沒有 `all_stock_info`。不要把它當成美股或日股評分指令。

美股與日股評分只在圖形介面「多因子分析」頁。該頁用 yfinance 取價，日股代號加上 `.T`；基本面、籌碼、權證與情緒沒有對應資料，維持中性 0.5。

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

`backtest-etf` 會自動產出 `reports/prediction_record_<日期>.json`。兩週後執行驗證。映像檔的 `ENTRYPOINT` 固定是 `python src/main.py`，後面不能再接 `python src/validate_prediction.py`。請覆寫 entrypoint，或使用已覆寫 entrypoint 的 compose 服務：

```bash
# docker run：必須覆寫 entrypoint
docker run --rm --entrypoint python \
    -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis src/validate_prediction.py \
    --record reports/prediction_record_YYYYMMDD.json

# 或使用 compose 的 validate 服務（entrypoint 已是 validate_prediction.py）
docker compose run --rm validate --record reports/prediction_record_YYYYMMDD.json
```

`YYYYMMDD` 要換成 `backtest-etf` 實際寫出的檔名日期，不是字面字串。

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

`docker-compose.yml` 預設啟動兩個長駐服務 + 五個一次性任務服務。所有服務共用同一個建置映像檔 `stock-analysis:latest`。

### 5.1 建置映像檔

```bash
# 建置所有服務的映像檔（共用同一個 image）
docker compose build

# 或只建置單一服務（會觸發映像檔建置）
docker compose build dashboard
```

### 5.2 長駐服務

```bash
# 啟動 dashboard + scheduler
docker compose up -d

# 查看日誌
docker compose logs -f

# 停止
docker compose down
```

| 服務 | 指令 | 說明 | Port | restart |
|---|---|---|---|---|
| `dashboard` | `dashboard --bind 0.0.0.0` | Streamlit 互動式儀表板。容器內必須綁 `0.0.0.0`，否則主機轉發進不來 | 僅本機 `127.0.0.1:8501:8501` | always |
| `scheduler` | `schedule --daemon` | 每日 18:30 自動更新價量與 PER/PBR（周一至周五） | — | always |

本機 CLI 的 `dashboard` 預設 `--bind 127.0.0.1`。容器裡若沿用這個預設，程序只聽容器自己的 loopback，`ports` 轉發不會通。`docker-compose.yml` 因此把容器綁在 `0.0.0.0`，但主機端只發布 `127.0.0.1:8501`，其他機器仍連不到。啟動後開啟 `http://127.0.0.1:8501`。

不要把連接埠改成 `0.0.0.0:8501:8501`，也不要在這個容器裡登入凱基正式帳戶。正式交易請在本機直接執行，並維持 `--bind 127.0.0.1`。

### 5.3 一次性任務（`docker compose run --rm <service>`）

這些服務 `restart: "no"`，執行完即結束。`--rm` 確保容器退出後自動清理。

```bash
# 0050 回測 + 預測紀錄產出
docker compose run --rm backtest-etf

# 0050 成份股多因子評分分析
docker compose run --rm analyze-etf

# 因子 Rank IC 分析 + 權重優化
docker compose run --rm optimize

# 訓練短期預測模型 (LightGBM，需掛載 models/)
docker compose run --rm train-model

# 預測驗證（兩週後執行）
docker compose run --rm validate --record reports/prediction_record_YYYYMMDD.json
```

| 服務 | 預設指令 | 掛載 | 說明 |
|---|---|---|---|
| `backtest-etf` | `backtest-etf --days 90` | data, reports | 0050 回測 + 預測紀錄 |
| `analyze-etf` | `analyze-etf --days 90 --top-n 15` | data, reports | 0050 評分 + PER 合理價位 |
| `optimize` | `optimize --days 28 --max-stocks 25` | data, reports | Rank IC + 權重優化 |
| `train-model` | `train-model --max-stocks 100 --years 2 --force` | data, models | LightGBM 模型訓練 |
| `validate` | entrypoint 為 `python src/validate_prediction.py`，預設參數 `--help` | data, reports | 預測驗證（需傳 `--record`；不要再加一層 `python`） |

> 一次性服務的指令可在 `docker compose run` 後覆寫，例如：
> `docker compose run --rm backtest-etf backtest-etf --days 60 --top-n 5`

### 5.4 覆寫一次性服務指令

除了 `validate` 已把 entrypoint 改成 `python src/validate_prediction.py`，其餘一次性服務的 entrypoint 仍是 `python src/main.py`。`docker compose run` 後面的參數會取代該服務的預設 command，不能用來把 `analyze` 切到美股或日股。

```bash
# 覆寫成台股個股分析
docker compose run --rm backtest-etf analyze 2330
```

## 6. 互動式選單

容器內也可進入互動式選單（同本機執行 `python src/main.py`）：

```bash
docker run --rm -it -v $(pwd)/data:/app/data -v $(pwd)/reports:/app/reports \
    stock-analysis menu
```

主選單涵蓋研究指令及 `T` 現股交易入口。容器內建議只使用研究和本機模擬交易；交易環境選擇、下單前檢查與凱基正式環境限制請看 [docs/TRADING.md](docs/TRADING.md)。

研究和交易說明已拆開維護。研究用法請看 [docs/RESEARCH.md](docs/RESEARCH.md)。

## 7. 注意事項

- **網路**：`docker-compose.yml` 配置 `stock-network`（bridge 模式），確保容器能存取外部金融 API（TWSE OpenAPI、FinMind、yfinance）。單次 `docker run` 預設使用 host 橋接網路，可直接存取外部。
- **API 限流**：匿名模式 FinMind 限每小時 300 次；`FreeDataClient` 已內建 `urllib3` Retry（3 次重試、backoff 0.5、針對 429/5xx），並以 SQLite 快取降低重複請求。建議正式使用設定 `FINMIND_TOKEN`。
- **映像檔體積**：多階段建置剝離了 `build-essential` 等編譯工具，runtime 映像檔只含執行期依賴。
- **資料源**：
  - **TW**：TWSE OpenAPI（PER/PBR/殖利率，免 Token）+ FinMind（股價/營收/法人/融資/股利，匿名或 Token）+ twstock（備用）
  - **US/JP**：只有圖形介面「多因子分析」用 yfinance 取價。CLI `analyze` 不會切換到這組來源；`score --market US` 或 `JP` 會在列出股票池時失敗。
- **模型檔**：`models/short_term_model.txt` 由 `train-model` 產出，需掛載 `/app/models` 才能在容器間共用。`.gitignore` 有 `models/` 規則，但 `models/short_term_model.txt` 與 `models/short_term_model_reg.txt` 在加入該規則前就已提交，因此仍被版控追蹤；要讓忽略規則生效需先 `git rm --cached`。詳見 [docs/AUDIT_REPORT.md](docs/AUDIT_REPORT.md) 的 S-4。
