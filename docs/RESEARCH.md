# 研究與績效分析

本文件只說明行情研究、訊號、回測和投資組合績效。研究結果不會自動送到券商；若要下單，請另看 [現股交易操作](TRADING.md)。

## 研究入口

```bash
# 單一個股分析
python src/main.py analyze 2330
python src/main.py analyze 2317 --years 2 --json

# 批次多因子評分
python src/main.py score --max-stocks 50

# 0050 成份股分析與報表
python src/main.py analyze-etf --days 90 --top-n 15 --output reports/etf0050_analysis.csv

# 歷史策略回測
python src/main.py backtest --days 90 --strategy multifactor --max-stocks 25
python src/main.py backtest --start 2023-01-01 --end 2026-01-01 --strategy buyhold

# 因子 Rank IC 與權重優化
python src/main.py optimize --days 90 --max-stocks 25

# 0050 回測、基準比較及預測紀錄
python src/main.py backtest-etf --days 90

# 兩週後驗證方向；YYYYMMDD 換成 backtest-etf 實際寫出的檔名日期
python src/validate_prediction.py --record reports/prediction_record_YYYYMMDD.json

# 買賣價位評估（個股或貴金屬；貴金屬代號見 metals 指令）
python src/main.py levels 2330
python src/main.py levels GC=F --years 2
python src/main.py metals

# 模型訓練與每週訊號
python src/main.py train-model --max-stocks 100 --years 2
python src/main.py weekly-signal --top-n 5

# API 連線與每日資料更新
python src/main.py check-api
python src/main.py schedule
```

輸出報告通常寫入 `reports/`。請在解讀報酬或使用訊號前先檢查資料日期、涵蓋標的及缺值狀況。`weekly-signal` 等短期模型功能適合研究，不構成券商委託。`validate_prediction.py` 只比對預測方向：準確率達到 80% 時建議更新模型權重，未達則建議保留，不會自動修改 `src/config.py`。

## 研究流程

1. 以個股分析或批次評分整理市場資料與因子分數。
2. 用歷史回測比較策略與買進持有基準，納入手續費、交易稅與滑價估計。
3. 檢查樣本外期間、回撤、成本和換手率，避免只看單一總報酬數字。
4. 以投資組合每日淨值追蹤實際時間加權報酬，並將結果與年度目標比較。
5. 有研究草稿時，再由使用者到交易介面逐筆檢查價格、股數、可用資金和持倉後決定是否送單。

年化 10%～20% 是使用者的績效目標，不是系統承諾。歷史回測、預測命中率或因子評分無法保證未來報酬。

## 投資組合與正式回測

```bash
# 產生含研究訊號的草稿
python src/main.py portfolio signals 2330 2317 --drafts

# 計算每日投資組合績效
python src/main.py portfolio performance data/valuations.csv

# 歷史投資組合回測（預設 --universe tw，基準為發行量加權股價報酬指數）
python src/main.py portfolio backtest data/history \
  --start 2020-01-02 --end 2025-12-31 \
  --out-of-sample 2024-01-02 --max-drawdown 20 \
  --output reports/portfolio_backtest.json

# 0050 歷史成份：成份快照放在 universe.csv，並同時指定旗標與自備含息基準
python src/main.py portfolio backtest data/history \
  --start 2020-01-02 --end 2025-12-31 \
  --out-of-sample 2024-01-02 --max-drawdown 20 \
  --universe 0050 --benchmark data/0050_total_return.csv \
  --output reports/portfolio_backtest_0050.json

# 排程研究，並監看指定持股（未指定券商時使用本機模擬帳戶）
python src/main.py schedule --daemon --watch 2330 --watch 2317

# 收盤後改讀凱基正式持倉與每日淨值；這只產出研究報告，不會送單
python src/main.py schedule --daemon --watch 2330 \
  --portfolio-broker kgi-live --portfolio-valuations data/valuations.csv
```

每日淨值可透過 `--valuations` 傳入訊號分析，或透過 `--portfolio-valuations` 傳入排程。資料格式如下：

| 檔案 | 欄位 | 用途 |
| --- | --- | --- |
| `valuations.csv` | `date,equity`；選填 `external_flow,traded_notional,trading_cost` | 每日收盤淨值應已扣交易成本且含息。入金為正、出金為負，外部資金流按當日收盤後入帳計算。 |
| `prices.csv` | `date,symbol,open,close` | 未還原且可交易的開收盤價；應包含歷史下市標的。停牌或無成交日可省略。 |
| `universe.csv` | `date,symbol` | 每日當時完整可投資範圍；資料沿用至下一份快照，回測起日以前要有快照。 |
| `factors.csv` | `available_date,symbol,fundamental,institutional,technical,warrant,sentiment` | 用因子實際可取得日避免前視偏誤，分數範圍 0～1。 |
| `actions.csv` | `date,symbol,kind,value`；選填 `payment_date` | `dividend` 現金股利、`split` 股數比例、`exit` 下市回收金額。無公司行動也要保留表頭。省略 `payment_date` 時，股利在除息日入帳；有填且晚於除息日時，現金延到該入帳日。入帳日不可早於除息日，且只適用於 `dividend`。 |

可另用 `--benchmark` 提供含息基準 CSV，欄位為 `date,close`。預設 `--universe tw`，基準使用證交所發行量加權股價報酬指數。`--universe 0050` 不會自行載入成份股，股票池仍來自 `universe.csv`；這個旗標同時要求 0050 含息買進持有基準，否則指令會拒絕執行。不要以今日成份股回填整段歷史。`data/0050_total_return.csv` 是自備檔路徑，專案沒有附上這份基準。

回測每週最後交易日收盤後選股，下一個交易日以開盤價及滑價估計成交，納入交易成本、股利和公司行動。固定權重會沿用至樣本外。產出的績效是模型估計，仍受資料品質、流動性和市場制度差異影響。

## 買賣價位評估

`levels` 與 `metals` 依價格結構推導買進區間、賣出價位、停損與部位建議，個股與貴金屬共用同一套規則（`src/analysis/price_levels.py`）。圖形介面「價位評估」頁提供相同內容與標示價位的走勢圖。

推導方式全部來自價格序列，不含預測或外部目標價：

- **支撐／壓力**：20／60／252 日高低點，以及 5／10／20／50／100／200 日均線。
- **波動尺度**：ATR(14) 決定價位帶寬度與停損距離。
- **買進區間**：20 日低點（+1 ATR）、60 日低點（+0.75 ATR）、跌破 60 日低點（−0.5～−1.5 ATR），資金 30%／40%／30% 分三批。
- **賣出價位**：現價之上的結構壓力（20／60 日高點、MA50／MA100／MA200、52 週高點），相距不到半個 ATR 者併為同一帶，最多取三帶。
- **停損**：最深買進區間下緣再往下 1 個 ATR，跌破視為結構破壞。
- **部位**：以「單筆風險預算（預設 1% 資金）÷ 進場到停損的距離」回推，僅為估算。

結構基準刻意用 60 日低點而非 52 週低點：長期上升的標的（例如一年內翻倍）其 52 週低點可能遠在現價之下，拿它當深水區與停損會得出沒有意義的距離。52 週高低點仍會列出作為背景。

貴金屬的機構情境參考（`src/analysis/metals.py` 的 `CONSENSUS`）是人工維護的靜態資料，附 `as_of` 日期，不會自動更新，也不參與價位計算。金銀比偏高代表白銀相對黃金便宜，但白銀波動約為黃金的 1.25 倍，同樣資金下部位應更小。

這些價位是情境規劃，不是預測，也不構成投資建議；機構目標價離散度很大，請自行核對即時報價並控制部位。價格資料來自 yfinance（貴金屬期貨與台灣 ETF）；台股走 TWSE／FinMind。

## 股票代號與資料檢查

研究資料可涵蓋不同交易所和來源，因此研究命令不等於下單資格檢查。交易前會再以 TWSE／TPEx 證券名錄核對標的，擋下例如名錄不存在的 `2001`。有效代號仍可能因停牌、處置或券商帳戶條件而不能交易。詳見 [交易文件的標的檢查](TRADING.md#交易限制與標的檢查)。

## 資料與限制

- 台股：TWSE OpenAPI 提供部分估值資料；FinMind 提供行情、營收、法人、融資及股利等資料，匿名模式可能受限流或服務可用性影響。
- 美股／日股：CLI `analyze` 不會改用 yfinance。只有圖形介面「多因子分析」用 yfinance 取價；基本面、籌碼、權證與情緒沒有對應資料，維持中性 0.5。
- 資料快取位於 `data/`；分析報告位於 `reports/`；訓練模型可存於 `models/`。
- 過去研究紀錄和歷史數值是當時輸出，不代表目前市場狀況，請勿將舊報告當作即時報價或現行投資建議。

更多容器操作請看 [DOCKER.md](../DOCKER.md)。
