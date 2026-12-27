# 現股交易操作

此功能面向凱基證券台股現股帳戶，交割銀行為中國信託。支援現股買進，以及賣出實際持有且可賣出的部位；不支援融券放空。研究分析和下單流程相互分開，研究訊號不會自動送單。

## 介面與環境

啟動圖形介面：

```bash
python src/main.py dashboard
```

預設只監聽本機 `127.0.0.1`。在左側選「現股交易」，再選交易環境：

- **本機模擬**：本機 SQLite 模擬帳戶，預設資金新台幣 100 萬元，可用假成交驗證操作流程。
- **凱基測試**：連接凱基測試環境，使用測試資料和測試帳戶。
- **凱基正式**：連接正式帳戶；下單前須完成凱基 API 開通和本機安全設定。

終端互動選單：

```bash
python src/main.py trade menu
```

亦可從主選單執行 `python src/main.py`，再按 `T`。CLI 子命令可以查詢帳戶、委託、成交，或預覽及確認單筆委託。

## 交易限制與標的檢查

- 交易市場限台股，委託類型為現股當日限價單。
- 數量輸入股數；整股和盤中零股分開送單。
- 賣出數量會受帳戶持倉、券商回報的可賣股數，以及未成交賣單限制。
- 標的先用證交所與櫃買中心證券名錄核對名稱和市場。名錄不存在的代號（例如 `2001`）會在預覽前拒絕。
- 名錄核對只確認標的存在，不保證當日可交易。停牌、處置、價格限制、帳戶權限及券商風控仍可能拒單。
- 買單檢查可用資金和每筆金額上限；正式凱基買進另須提供使用者核實的中國信託交割戶餘額。
- 每筆買進、賣出和撤單都要使用者逐筆確認。成交狀態以券商回報為準。

## 本機模擬

```bash
# 看帳戶、庫存與可用資金
python src/main.py trade account

# 預覽買進 5 股台積電，限價 100 元
python src/main.py trade order buy 2330 5 100 --preview

# 送出模擬委託，CLI 會再次要求確認
python src/main.py trade order buy 2330 5 100

# 查委託及成交
python src/main.py trade orders
python src/main.py trade fills

# 模擬指定委託的部分成交
python src/main.py trade simulate-fill ORDER_ID 3 99

# 撤銷指定委託，CLI 會先顯示委託並要求確認
python src/main.py trade cancel ORDER_ID
```

以上價格僅作本機模擬。paper 帳戶資料保存在 `data/paper_trading.db`。

## 凱基 API 設定

先依[凱基 SuperPy 官方安裝與憑證說明](https://superpy.kgieworld.com.tw/kgipythonapi/guide/tw/prefix)安裝 SDK 和所需憑證元件，再依[官方開通與測試流程](https://superpy.kgieworld.com.tw/kgipythonapi/guide/tw/terms)申請權限。SDK 的原生元件、作業系統支援和憑證需求以凱基現行文件為準。

設定本機環境變數，不要將密碼或身分證字號提交到 Git：

```bash
export KGI_ACCOUNT='你的凱基帳號'
export KGI_PERSON_ID='你的身分證字號'
export KGI_PASSWORD='你的登入密碼'
```

先以凱基測試環境驗證連線、帳戶、查單和撤單：

```bash
python src/main.py trade --broker kgi-sim account
python src/main.py trade --broker kgi-sim orders
python src/main.py trade --broker kgi-sim fills
```

測試環境下單也須確認。測試資金為模擬值，不會反映中國信託的實際交割餘額。

## 凱基正式交易與中國信託交割款

正式環境還需要凱基正式權限、憑證和 SDK 可用的本機執行環境。先在目前的 shell 設定你自己的單筆上限，再查詢正式帳戶。下面沒有可沿用的範例金額；變數未設定時指令會直接停止：

```bash
export KGI_LIVE_ENABLED=1
export TRADE_MAX_NOTIONAL="${YOUR_MAX_NOTIONAL_TWD:?請改成你自己的單筆最高台幣金額}"
python src/main.py trade --broker kgi-live account
```

`TRADE_MAX_NOTIONAL` 必須是正數台幣金額。未設定、零或非數字時，正式買單會被拒絕。

中國信託餘額需由使用者登入銀行確認。程式不會登入銀行或自動讀取銀行帳戶。每筆正式買單預覽時，把剛核對到的餘額放進變數，不要寫死金額：

```bash
export SETTLEMENT_CASH_TWD="${YOUR_SETTLEMENT_CASH_TWD:?請改成剛在中國信託核對的交割戶餘額}"
: "${SYMBOL:?請改成股票代號}"
: "${SHARES:?請改成股數}"
: "${LIMIT_PRICE:?請改成限價}"

python src/main.py trade --broker kgi-live \
  --settlement-cash "$SETTLEMENT_CASH_TWD" \
  order buy "$SYMBOL" "$SHARES" "$LIMIT_PRICE" --preview

# 檢查預覽後移除 --preview，再次核對代號、股數、限價與餘額，再確認送單
python src/main.py trade --broker kgi-live \
  --settlement-cash "$SETTLEMENT_CASH_TWD" \
  order buy "$SYMBOL" "$SHARES" "$LIMIT_PRICE"
```

在圖形介面選「凱基正式」後，依介面要求填入交割銀行餘額並重新核對委託。系統會依券商回報保留交割款和未成交買單。賣出只限可賣庫存，不會建立空頭部位。

正式交易介面只允許本機回環位址。不要用 `--bind 0.0.0.0` 將正式帳戶介面暴露到網路，也不要透過 Docker dashboard 連接正式交易帳戶。Docker 適合研究與模擬操作，正式券商登入應直接在受控的本機環境進行。

凱基交割金額回報介面可參考[官方 accountSettleAmt 說明](https://superpy.kgieworld.com.tw/kgipythonapi/guide/tw/accountSettleAmt)。它不等同銀行即時餘額，因此中國信託數字仍由使用者核實輸入。

## 送單逾時與待對帳

如果正式送單逾時或回報不明，先不要重送。查詢委託、成交及待對帳記錄：

```bash
python src/main.py trade --broker kgi-live orders
python src/main.py trade --broker kgi-live fills
python src/main.py trade --broker kgi-live reconcile
```

先向凱基確認委託是否存在，再核對帳戶資金和庫存。取得券商查證編號後才解除特定委託的鎖定：

```bash
python src/main.py trade --broker kgi-live \
  reconcile TAG --reference '券商查證編號或回覆'
```

這個流程用來降低通訊逾時造成重複委託的風險；仍應以凱基帳戶實際委託和成交資料為準。

## 凱基能力與限制

- 本專案沒有接入中國信託銀行，不會代替使用者查銀行餘額。
- 正式凱基端到端連線需在安裝官方 SDK、原生元件並具備有效憑證的環境中驗證。API 權限和交易規則由券商決定。
- CLI 的 `paper`、`kgi-sim`、`kgi-live` 是不同帳戶環境；送單前請再看介面顯示的券商、帳戶、標的、買賣方向、股數和價格。
- 永豐接頭保留為相容用途；此專案的主要券商設定是凱基證券。
