"""Local, manually confirmed order entry for the dashboard."""
from datetime import datetime
from time import monotonic
import sqlite3

import streamlit as st

from src.trading.core import OPEN, OrderDraft, TAIPEI, TradeError, money
from src.trading.instruments import InstrumentError, listed_instruments
from src.trading.session import DIRECTIONS, ENVIRONMENTS, ORDER_LABELS, open_trading


ERRORS = (TradeError, InstrumentError, OSError, sqlite3.Error)


def _currency(value):
    return f"NT$ {value:,.2f}" if value is not None else "未取得"


def _error(error):
    return str(error) if isinstance(error, (TradeError, InstrumentError)) else "本機資料暫時無法讀取"


def _account_data(environment):
    with open_trading(environment) as service:
        broker = service.broker
        return broker.account_label, broker.snapshot(), broker.fills(), datetime.now(TAIPEI), str(service.journal_path)


def _refresh(environment):
    try:
        st.session_state.trade_account = _account_data(environment)
    except ERRORS as error:
        st.session_state.trade_account = None
        st.error(_error(error))


def _symbol_picker():
    query = st.text_input("股票代號或名稱", placeholder="例如 2330 或 台積電").strip()
    if not query:
        return None
    try:
        with st.spinner("查詢上市櫃名錄"):
            catalog = listed_instruments()
    except ERRORS as error:
        st.error(_error(error))
        return None

    item = catalog.get(query)
    if item is None and query.isdecimal():
        st.error(f"{query} 不在支援的上市櫃股票或 ETF 名錄中，請核對代號。")
        return None
    if item is None:
        matches = [code for code, stock in sorted(catalog.items()) if query in stock.name][:50]
        if not matches:
            st.error("找不到符合的上市櫃股票或 ETF。")
            return None
        symbol = st.selectbox("選擇搜尋結果", matches,
                              format_func=lambda code: f"{code} {catalog[code].name} · {catalog[code].market}")
        item = catalog[symbol]
    st.caption(f"{item.symbol} {item.name} · {item.market}")
    return item


def _order_ticket(environment, state):
    st.subheader("現股限價單")
    side = st.radio("買賣方向", list(DIRECTIONS), format_func=DIRECTIONS.get, horizontal=True)
    item = _symbol_picker()
    quantities = st.columns(2)
    shares = quantities[0].number_input("股數", min_value=1, step=1,
                                        help="1 張為 1,000 股。整張和零股請分單。")
    price = quantities[1].text_input("每股限價（元）", placeholder="例如 100.50")
    if shares >= 1000:
        st.caption(f"{shares:,} 股 · {shares // 1000} 張" + (
            f"另 {shares % 1000} 股，請拆單" if shares % 1000 else ""
        ))
    else:
        st.caption(f"{shares:,} 股 · 盤中零股")
    if side == "sell" and item is not None and state is not None:
        st.caption(f"此交易單位可賣 {state.sellable(item.symbol, shares):,} 股")

    amount = None
    if environment == "kgi-live" and side == "buy":
        amount = st.text_input(
            "中國信託交割戶台幣餘額",
            help="請先在中信核對即時銀行餘額。系統會預留凱基交割款及未成交買單金額。",
        ).strip() or None
    fingerprint = (environment, side, item.symbol if item else None, shares, price, amount)
    review = st.session_state.get("trade_review")
    if review is not None and (review[0] != fingerprint or monotonic() - review[1] > 120):
        st.session_state.pop("trade_review", None)
        review = None

    if st.button("檢查並預覽", type="primary", disabled=item is None or not price, key="trade_preview"):
        st.session_state.pop("trade_review", None)
        review = None
        try:
            draft = OrderDraft(item.symbol, side, int(shares), money(price))
            with open_trading(environment, settlement_cash=amount) as service:
                preview = service.preview(draft)
            review = (fingerprint, monotonic(), draft, preview)
            st.session_state.trade_review = review
        except ERRORS as error:
            st.error(_error(error))

    if review is None:
        return
    _, _, draft, preview = review
    with st.container(border=True):
        st.subheader("確認委託")
        st.write(f"**{ENVIRONMENTS[environment]} · {DIRECTIONS[side]} {preview['symbol']} {preview['name']}**")
        st.write(f"帳戶 {preview['account']} · {shares:,} 股 × {_currency(draft.price)}")
        stats = st.columns(3)
        stats[0].metric("委託金額", _currency(preview["notional"]))
        stats[1].metric("預估費用", _currency(preview["estimated_fees"]))
        if side == "buy":
            stats[2].metric("預估總支出", _currency(preview["notional"] + preview["estimated_fees"]))
        else:
            stats[2].metric("預估淨收入", _currency(preview["notional"] - preview["estimated_fees"]))
        if st.button("確認送出正式委託" if environment == "kgi-live" else "確認送出模擬委託",
                     key="trade_submit"):
            st.session_state.pop("trade_review", None)
            try:
                with open_trading(environment, settlement_cash=amount) as service:
                    if service.broker.account_label != preview["account"]:
                        raise TradeError("交易帳戶已變更，請重新預覽")
                    order = service.submit(draft)
                ref = order.id or order.tag
                st.session_state.trade_feedback = (
                    "warning" if order.status in {"unknown", "pending", "rejected"} else "success",
                    f"委託 {ref} · {ORDER_LABELS.get(order.status, order.status)}",
                )
                if environment == "paper":
                    _refresh(environment)
                st.rerun()
            except ERRORS as error:
                st.error(_error(error))


def _table(rows, empty_message):
    if rows:
        st.dataframe(rows, hide_index=True, use_container_width=True)
    else:
        st.caption(empty_message)


def _account_panel(environment, account_data):
    st.subheader("庫存與委託")
    if account_data is None:
        st.info("按「更新帳戶」載入庫存、委託與成交。")
        return
    account_label, state, fills, timestamp, account_key = account_data
    st.caption(f"{account_label} · 更新於 {timestamp:%H:%M:%S}")
    amount = _currency(state.available_cash)
    st.metric("估計可用資金", amount)
    if environment == "kgi-live":
        st.caption("正式買單的可用資金會在輸入銀行餘額後試算。")
    holdings, orders, executions = st.tabs(["庫存", "委託", "成交"])
    with holdings:
        _table([
            {"代號": symbol, "持有股數": position.shares, "可賣股數": state.sellable(symbol),
             "參考價": float(position.mark) if position.mark is not None else None}
            for symbol, position in sorted(state.positions.items())
        ], "目前沒有持股。")
    with orders:
        _table([
            {"單號": order.id or order.tag, "代號": order.draft.symbol,
             "方向": DIRECTIONS[order.draft.side], "委託股數": order.draft.shares,
             "限價": float(order.draft.price), "成交股數": order.filled_shares,
             "狀態": ORDER_LABELS.get(order.status, order.status)}
            for order in reversed(state.orders)
        ], "目前沒有委託。")
        active = {order.id: order for order in state.orders if order.id and order.status in OPEN
                  and order.remaining > 0}
        if active and timestamp.date() == datetime.now(TAIPEI).date():
            _order_actions(environment, active, account_key)
        elif active:
            st.info("委託清單已跨日，請先更新帳戶。")
    with executions:
        _table([
            {"單號": entry["order_id"], "代號": entry["symbol"],
             "方向": DIRECTIONS[entry["side"]], "成交股數": entry["shares"],
             "成交價": float(entry["price"]), "成交時間": entry["filled_at"]}
            for entry in reversed(fills)
        ], "目前沒有成交。")


def _order_actions(environment, active, account_key):
    with st.expander("撤銷委託" if environment != "paper" else "撤銷委託或模擬成交"):
        order_id = st.selectbox("選擇未完成委託", list(active),
                                format_func=lambda key: f"{key} · {active[key].draft.symbol} · "
                                                        f"{DIRECTIONS[active[key].draft.side]}")
        order = active[order_id]
        cancellation = st.session_state.get("trade_cancel_review")
        if st.button("檢查撤單"):
            st.session_state.pop("trade_cancel_review", None)
            cancellation = None
            try:
                with open_trading(environment) as service:
                    if str(service.journal_path) != account_key:
                        raise TradeError("交易帳戶已變更，請先更新帳戶")
                    cancellation = service.preview_cancel(order_id, expected=order)
                st.session_state.trade_cancel_review = cancellation
            except ERRORS as error:
                st.error(_error(error))
        if cancellation is not None and cancellation.order == order and st.button("確認送出撤單"):
            st.session_state.pop("trade_cancel_review", None)
            try:
                with open_trading(environment) as service:
                    result = service.cancel(cancellation)
                label = ORDER_LABELS.get(result.status, result.status)
                st.session_state.trade_feedback = ("info", f"撤單回報 · {label}")
                if environment == "paper":
                    _refresh(environment)
                st.rerun()
            except ERRORS as error:
                st.error(_error(error))
        if environment == "paper":
            shares = st.number_input("模擬成交股數", min_value=1, max_value=order.remaining, step=1,
                                     key=f"trade_qty_{order_id}")
            price = st.text_input("模擬成交價", value=str(order.draft.price), key=f"trade_price_{order_id}")
            if st.button("模擬成交"):
                try:
                    with open_trading(environment) as service:
                        service.broker.fill(order_id, int(shares), money(price))
                    st.session_state.trade_feedback = ("success", "已記錄模擬成交")
                    _refresh(environment)
                    st.rerun()
                except ERRORS as error:
                    st.error(_error(error))


def show():
    st.title("台股交易工作台")
    st.caption("凱基證券 · 中國信託銀行交割 · 現股限價")
    controls, refresh = st.columns([3, 1], vertical_alignment="bottom")
    environment = controls.radio("交易環境", ["paper", "kgi-sim", "kgi-live"],
                                 format_func=ENVIRONMENTS.get, horizontal=True)
    if st.session_state.get("trade_environment") != environment:
        st.session_state.trade_environment = environment
        for key in ("trade_account", "trade_review", "trade_cancel_review", "trade_feedback"):
            st.session_state.pop(key, None)
        if environment == "paper":
            _refresh(environment)
    if environment == "kgi-live" and st.get_option("server.address") not in {"127.0.0.1", "::1", "localhost"}:
        st.error("正式交易需要由本機位址啟動。請透過 dashboard 指令啟動。")
        return
    if refresh.button("更新帳戶"):
        st.session_state.pop("trade_cancel_review", None)
        _refresh(environment)
    feedback = st.session_state.pop("trade_feedback", None)
    if feedback:
        getattr(st, feedback[0])(feedback[1])
    account_data = st.session_state.get("trade_account")
    ticket, account = st.columns([4, 5], gap="large")
    with ticket:
        with st.container(border=True):
            _order_ticket(environment, account_data[1] if account_data else None)
    with account:
        with st.container(border=True):
            _account_panel(environment, account_data)
