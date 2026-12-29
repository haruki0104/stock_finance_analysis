# 規格與資安查核報告

- 查核日期：2026-12-29
- 查核範圍：`main` 分支工作區（commit `f3d2bf3` + 未提交變更）
- 版本：v1.1.0
- 方法：原始碼逐檔審閱、文件與實作逐條比對、實機執行驗證、`git check-ignore` 覆蓋檢查
- 結論：**功能與文件高度一致，可通過規格查核；資安有 1 項高嚴重度待處理（明碼憑證）**

---

## 一、驗證證據（實機執行結果）

| # | 驗證項目 | 指令 | 結果 |
| --- | --- | --- | --- |
| V1 | 單元測試 | `./venv/bin/python -m pytest` | **94 passed, 1 warning**（6.60s） |
| V2 | 版本 | `python src/main.py version` | `Taiwan Stock Multi-Factor Analysis System v1.1.0` |
| V3 | CLI 子命令齊備 | `python src/main.py --help` | 19 個子命令全部存在，與文件相符 |
| V4 | 交易子命令齊備 | `python src/main.py trade --help` | account／cancel／fills／menu／order／orders／reconcile／simulate-fill |
| V5 | 投資組合子命令 | `python src/main.py portfolio --help` | backtest／performance／signals |
| V6 | 名錄外代號攔阻 | `trade order buy 2001 5 100 --preview` | `Error: 2001 不在支援的上市櫃股票或 ETF 名錄中，請核對代號` |
| V7 | 缺少券商環境變數 | `trade --broker kgi-live account` | `Error: 請在本機設定 KGI_ACCOUNT`（無 traceback、無憑證外洩） |
| V8 | 本機模擬帳戶 | `trade account` | `available_cash: 1000000`，positions 空，符合預設 |
| V9 | 價位評估端到端 | `levels 2330 --years 1` | 完整輸出支撐／壓力、三批買進、三批賣出、停損、部位建議 |
| V10 | 忽略規則覆蓋 | `git check-ignore` | `.pfx`／`data/`／`.env`／`session-ses_024a.md` 已忽略；見 S-1～S-3 |

未執行的驗證（需要券商憑證與正式權限，不在本機可驗證範圍）：
凱基 `kgi-sim`／`kgi-live` 端到端登入、查單、送單、撤單、對帳。文件已明確標示
這部分需在安裝官方 SDK 與有效憑證的環境中自行驗證。

---

## 二、資安查核

### S-1 高｜明碼券商密碼與身分證字號

- 證據：`kgi_key_test/kgi_login_verify.py` 第 5～6 行原以**明碼**保存凱基正式環境的
  `person_id`（身分證字號）與 `person_pwd`（登入密碼），第 7 行 `simulation = False`
  指向正式環境。**本報告不轉錄其值。**
- 證據：`git check-ignore kgi_key_test/kgi_login_verify.py` 原本回報 **NOT IGNORED**；
  該檔當時未被追蹤，但只要執行 `git add -A`／`git add .` 就會把正式環境憑證提交進版控。
  同一目錄的 `D<身分證字號>_KGI.pfx` 憑證檔名本身也洩漏身分證字號
  （憑證內容已被 `*.pfx` 忽略，檔名沒有）。
- 處置（已完成）：
  1. `kgi_key_test/` 已納入 `.gitignore`，阻斷誤提交。
  2. `kgi_key_test/kgi_login_verify.py` 已改寫為從 `KGI_PERSON_ID`／`KGI_PASSWORD`
     環境變數讀取，預設連測試環境，檔內不再含任何憑證。
- **仍需使用者處理**：該密碼曾以明碼存在於本機磁碟，**須視為已外洩**；
  變更凱基登入密碼是唯一補救，程式無法代為完成。身分證字號無法變更。

### S-2 中｜券商 SDK 專有原生二進位檔未忽略

- 證據：`KGI_CGCrypt`（3.1 MB ELF 執行檔）、`libCGCrypt.so`（3.5 MB ELF 共享物件）、
  `errMsg.ini`（38 KB）、`kgi_key_test/errMsg.ini` → 全部 **NOT IGNORED**
- 影響：屬凱基官方 SDK 的第三方專有元件，提交進公開版控有授權與體積問題。
- 處置（本 PR 已完成）：加入 `.gitignore`，改由官方指引安裝。

### S-3 中｜憑證檔名洩漏身分證字號

- 證據：`D<身分證字號>_KGI.pfx`（已在 `.gitignore` 的 `*.pfx` 範圍內，不會被提交）
- 影響：檔名本身即 PII，出現在 `git status` 輸出與任何目錄列表截圖中。
- 建議：改名為不含身分證字號的名稱，例如 `kgi_prod.pfx`。

### S-4 低｜`models/` 忽略規則與追蹤狀態矛盾

- 證據：`.gitignore` 有 `models/`，但 `git ls-files models/` 回傳
  `models/short_term_model.txt`、`models/short_term_model_reg.txt`。
- 影響：`DOCKER.md` 第 234 行稱「`.gitignore` 預設忽略 `models/`」，與實際不符；
  訓練產物（約 300 KB）隨版控發佈。
- 建議：二選一——(a) 停止追蹤並讓使用者自行 `train-model` 產生；
  (b) 保留追蹤，移除該忽略規則並在文件中說明模型檔是刻意隨版控發佈。

### S-5 低｜代理 session log 曾進入版控

- 證據：`session-ses_1bcc.md`（326 KB）被追蹤；`session-ses_024a.md` 未被追蹤。
- 內容掃描：以 `git grep` 搜尋身分證字號樣式、`password`、`KGI_*`
  等樣式，**未發現憑證或個資**。
- 建議：從版控移除 `session-ses_1bcc.md`（歷史仍留存，除非要改寫歷史）。

### S-6 低｜無 CI

- 證據：`.github/workflows/` 為空目錄。`TESTING.md` 第 3 節已規劃 GitHub Actions
  跑 lint 與 pytest，但未實作。
- 建議：加入最小 workflow 執行 `pytest`，讓 PR 有自動驗證。

### S-6b 低｜工具設定檔入版控

- 證據：`.antigravitycli/0504241d-2425-4e5e-9b50-23a87cbbd4d2.json` 被追蹤，
  內容含**本機絕對路徑**（`/home/patrick/Workspace/...`），屬機器專屬狀態。
- 註：該檔已被追蹤，所以新增的 `.gitignore` 規則對它無效，只對新檔案生效。
  要真正移除需 `git rm --cached .antigravitycli/*.json`。
- 建議：確認該工具是否仍在使用；若否，移除追蹤。

### S-7 低｜`.env.example` 未涵蓋交易變數

- 證據：`.env.example` 只有 `FINMIND_TOKEN`；實際讀取的變數還包括
  `KGI_ACCOUNT`／`KGI_PERSON_ID`／`KGI_PASSWORD`／`KGI_LIVE_ENABLED`／
  `TRADE_MAX_NOTIONAL`／`SHIOAJI_*`。
- 附帶發現：`requirements.txt` 有 `python-dotenv`，但**原始碼中沒有任何
  `load_dotenv()` 呼叫**，所以 `.env` 檔不會被自動載入。文件與 `.env.example`
  的存在容易讓人誤以為會生效。
- 建議：補齊 `.env.example` 欄位（僅留空值），並在其中註明「本專案不自動載入 `.env`，
  請自行 `export` 或 `set -a; source .env; set +a`」。

### S-8 資訊｜Docker 映像以 root 執行

- 證據：`Dockerfile` 沒有 `USER` 指令，runtime 階段為 root；
  base image `python:3.10-slim` 未釘版本或 digest。
- 建議：加入非 root 使用者；考慮以 digest 釘住 base image。
- 註：目前映像內不含交易憑證，且 `docker-compose.yml` 只把 dashboard 發佈到
  `127.0.0.1:8501`，實務風險有限。

### 已驗證的良好控制（正面發現）

| 控制 | 位置 | 說明 |
| --- | --- | --- |
| 憑證全走環境變數 | `kgi.py:20`、`shioaji.py:23` | `src/` 內無任何硬編碼憑證 |
| 正式下單雙閘門 | `kgi.py:216`、`core.py:167` | 需 `KGI_LIVE_ENABLED=1` 且正數 `TRADE_MAX_NOTIONAL` |
| 逐筆人工確認 | `core.py:206`、`trade_view.py:120` | 預覽與送出分離，且預覽有 120 秒時效 |
| 正式交易僅限回環 | `trade_view.py:245` | `server.address` 非 127.0.0.1／::1／localhost 即拒用 |
| 送出前落地意圖 | `core.py:235` | 先寫 journal 再呼叫券商，逾時不重送 |
| 帳戶一致性核對 | `kgi.py:92`、`kgi.py:75` | 回報資料的帳號與分公司必須吻合 |
| 帳號去識別 | `kgi.py:82`、`shioaji.py:56` | 只顯示後四碼 |
| 錯誤訊息不外洩 | `core.py:19` | `TradeError` 註明明確要求不含憑證與帳號細節 |
| 交易日誌權限 | `core.py:189` | 目錄以 `0o700` 建立 |
| 交易日誌隔離 | `session.py:45` | 依帳號雜湊分檔，不同環境不共用 |
| 委託內容驗證 | `core.py:52` | 代號格式、整股／零股拆分、限價上下界皆在建立草稿時檢查 |

---

## 三、規格查核

### 3.1 已驗證相符的文件敘述

| 文件敘述 | 驗證方式 | 結果 |
| --- | --- | --- |
| README 列出的 8 個快速開始指令 | V3 實跑 `--help` | 全部存在 |
| `docs/TRADING.md` 的交易子命令與 `--broker` 選項 | V4、V8 | 相符（含 `paper`／`kgi-sim`／`kgi-live`） |
| 「名錄不存在的代號（例如 `2001`）會在預覽前拒絕」 | V6 | 相符 |
| 「賣出受持倉、券商可賣股數與未成交賣單限制」 | `core.py:124` 審閱 | 相符（含零股／整股分開的可賣上限） |
| 「整股和盤中零股分開送單」 | `core.py:57` | 相符 |
| 「`TRADE_MAX_NOTIONAL` 未設定、零或非數字時正式買單被拒絕」 | `core.py:167` | 相符 |
| 「正式交易介面只允許本機回環位址」 | `trade_view.py:245` | 相符 |
| 「不要透過 Docker dashboard 連接正式帳戶」 | `trade_view.py:245` + `docker-compose.yml:30` | 相符（容器內綁 `0.0.0.0`，該頁會被擋下） |
| 「`score --market US/JP` 無法列出股票池」 | `market_clients.py` 審閱 | 相符（兩個 client 只有 `stock_price`） |
| 「`analyze` 固定使用台股資料源」 | `main.py:322`、V3 | 相符 |
| 「`validate_prediction.py` 準確率 ≥80% 才建議更新權重，且不會自動改 config」 | `validate_prediction.py:97` | 相符（僅輸出建議文字） |
| 「paper 帳戶資料保存在 `data/paper_trading.db`」 | `session.py:39`、V8 | 相符 |
| 「交割款 120 秒時效」 | `kgi.py:126` | 相符 |
| `docs/RESEARCH.md` 的價位推導規則（20／60／252 日、ATR14、三批 30/40/30） | `price_levels.py:22`、V9 | 相符 |
| 「貴金屬機構情境為人工維護靜態資料，不參與價位計算」 | `metals.py:31`、`metals.py:127` | 相符 |

### 3.2 文件漂移（需修正）

| # | 嚴重度 | 位置 | 問題 |
| --- | --- | --- | --- |
| D-1 | 中 | `README.md:43` | 仍寫「圖形介面左側可切換『現股交易』和『多因子分析』」兩頁，但 `src/dashboard/app.py` 已加入第三頁「價位評估」，且 `docs/RESEARCH.md:103` 已描述該頁。文件之間互相矛盾。 |
| D-2 | 中 | `README.md:24-41`、`README.md:55-63` | 新增的 `levels`／`metals` 指令與 `src/analysis/price_levels.py`、`src/analysis/metals.py`、`src/dashboard/levels_view.py` 未出現在 README 的快速開始與專案結構中。 |
| D-3 | 低 | `README.md:47`、`.env.example` | 文件暗示 `.env` 會被使用，但程式沒有 `load_dotenv()`（見 S-7）。 |
| D-4 | 低 | `DOCKER.md:234` | 「`.gitignore` 預設忽略 `models/`」與追蹤狀態不符（見 S-4）。 |
| D-5 | 低 | `README.md:66` | 標示 MIT 授權，但專案沒有 `LICENSE` 檔。 |
| D-6 | 低 | `TESTING.md:5` | 標題為「Automated Testing Suite (Future Implementation)」，但 `tests/unit/` 已有 94 個通過的測試；描述已過時。 |

### 3.3 本次未提交變更的規格觀察

工作區有 7 個已修改檔與 6 個未追蹤檔（價位評估功能與 TWSE 欄位解析修正）。
查核發現：

- `src/data/free_data_client.py` 的 `_number()`／`_integer()` 修正了
  除權息日 `X0.00`、停牌 `--` 造成整批資料被丟棄的問題，方向正確。
  惟目前遇到無法解析的價格時**只寫 debug log 仍把該列加入結果**，
  下游若未處理 `None` 可能在計算時產生 NaN。建議後續確認呼叫端
  （`price_levels._normalize` 有 `dropna(subset=["Close"])`，尚可）行為一致。
- `pytest.ini` 加入 `-p no:launch_ros -p no:launch_testing`，在本機
  ROS 2 Jazzy 環境下是必要的（否則 pytest 直接 INTERNALERROR）。

---

## 四、待辦與優先順序

| 優先 | 項目 | 誰處理 |
| --- | --- | --- |
| P0 | **變更凱基登入密碼**（S-1；該密碼曾以明碼存在於本機磁碟，須視為已外洩） | 使用者 |
| P0 | 合併本 PR（`.gitignore` 強化 + 憑證改讀環境變數） | 使用者／審查者 |
| P1 | 修正文件漂移 D-1～D-4 | 已於本 PR 處理 D-1、D-2、D-4 |
| P1 | 憑證檔改名（S-3） | 使用者 |
| P2 | 補齊 `.env.example`、註明不自動載入 `.env`（S-7） | 本 PR 於使用指南說明；`.env.example` 待補 |
| P2 | 加入 GitHub Actions 跑 pytest（S-6） | 待排 |
| P2 | `models/` 追蹤策略二選一（S-4）、移除 `session-ses_1bcc.md`（S-5） | 待排 |
| P3 | Docker 非 root 使用者、base image 釘版本（S-8） | 待排 |
| P3 | 補 `LICENSE` 檔（D-5）、更新 `TESTING.md`（D-6） | 待排 |

---

## 五、範圍與限制

- 本次查核不含：凱基／永豐正式環境的端到端交易驗證、第三方套件 CVE 掃描、
  滲透測試、Docker 映像掃描。
- 未讀取任何憑證檔內容；`.pfx` 僅檢查檔名與忽略狀態。
- 「規格」來源為 repo 內文件（README、docs/RESEARCH.md、docs/TRADING.md、
  DOCKER.md、TESTING.md、GEMINI.md）；repo 沒有外部 ticket 或規格書。
