# 台股研究與現股交易

這個專案把兩種用途放在同一個程式中，並以不同文件維護操作方式：

- **研究與分析**：整理行情、因子評分、策略回測與投資組合績效，協助檢視年度 10%～20% 報酬目標。這是研究目標，不是收益保證。
- **現股交易**：以凱基證券為主要券商，支援本機模擬、凱基測試與需要手動確認的凱基正式委託。交割銀行為中國信託；銀行餘額由使用者自行核對後輸入。

研究訊號和回測不會自動送單。研究產生的交易草稿仍須在交易介面核對並確認。交易採現股多頭模式，可買進或賣出持有部位，不做融券放空。

## 文件導覽

- [使用指南](docs/USAGE.md)：安裝、環境變數、指令總覽、故障排除。**建議從這裡開始。**
- [研究與績效分析](docs/RESEARCH.md)：個股分析、因子評分、回測、歷史資料格式、投資組合報酬和限制。
- [現股交易操作](docs/TRADING.md)：圖形介面、中文指令選單、凱基測試與正式交易、交割款和故障處理。
- [Docker 操作](DOCKER.md)：研究服務與本機模擬交易的容器操作。
- [規格與資安查核報告](docs/AUDIT_REPORT.md)：文件與實作的逐條比對、資安發現與驗證證據。

## 安裝

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## 快速開始

```bash
# 啟動研究／交易共用圖形介面，預設僅監聽本機
python src/main.py dashboard

# 進入主選單；按 T 進入現股交易選單
python src/main.py

# 直接開啟中文現股交易選單
python src/main.py trade menu

# 執行台股個股研究
python src/main.py analyze 2330

# 執行歷史策略回測
python src/main.py backtest --days 90 --strategy multifactor --max-stocks 25

# 評估買進區間與賣出價位（個股或貴金屬）
python src/main.py levels 2330
python src/main.py metals
```

圖形介面左側有三個頁面：「現股交易」、「多因子分析」和「價位評估」。三者共用同一個應用程式，但研究邏輯和實際送單流程分開。完整操作請看 [docs/USAGE.md](docs/USAGE.md)，正式交易前請看 [docs/TRADING.md](docs/TRADING.md)。

## 研究資料來源

台股研究與交易使用 TWSE OpenAPI、FinMind 匿名模式及備用來源。FinMind 可選擇設定 `FINMIND_TOKEN`。交易接頭只支援台股現股。

`analyze` 固定使用台股 `FreeDataClient`。全域選項 `--market` 不會把這支指令切到 yfinance；市場為 `TW` 時它只先做上市櫃名錄檢查，其他市場則略過檢查，查詢仍走台股資料源。因此不要用 `analyze` 分析 `AAPL` 或 `7203`。

美股與日股只在圖形介面「多因子分析」頁透過 yfinance 取價。該頁沒有對應的基本面、籌碼、權證與情緒資料，這四項維持中性 0.5；日股代號會加上 `.T`。CLI 的 `score --market US` 或 `JP` 無法列出股票池，因為這兩個 client 只實作 `stock_price`。

## 專案結構

```text
src/analysis/     個股及投資組合研究
src/backtest/     策略回測與報告
src/data/         行情、財務資料、快取及排程
src/features/     多因子特徵與評分
src/model/        多因子模型與訊號
src/dashboard/    Streamlit 研究／交易介面
src/trading/      現股交易、券商接頭及交易紀錄
```

## License

MIT
