"""個股與貴金屬的買賣價位評估頁。"""
from datetime import datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.analysis.metals import (
    CONSENSUS_AS_OF, MACRO_WATCH, evaluate_all, gold_silver_ratio,
)
from src.analysis.price_levels import LevelError, evaluate_levels, render_levels
from src.data.cache_manager import init_db
from src.data.market_clients import JapanMarketClient, TaiwanMarketClient, USMarketClient

DEFAULT_SYMBOL = {"TW": "2330", "US": "AAPL", "JP": "7203"}


def _levels_table(levels: dict) -> pd.DataFrame:
    rows = []
    for zone in levels["buy_zones"]:
        rows.append({"方向": "買進", "批次": zone["tranche"], "下緣": zone["low"],
                     "上緣": zone["high"], "資金比重": f"{zone['weight'] * 100:.0f}%",
                     "依據": zone["basis"]})
    for target in levels["sell_targets"]:
        rows.append({"方向": "賣出", "批次": target["tranche"], "下緣": target["low"],
                     "上緣": target["high"], "資金比重": f"{target['weight'] * 100:.0f}%",
                     "依據": target["basis"]})
    return pd.DataFrame(rows)


def _chart(frame: pd.DataFrame, levels: dict, label: str) -> go.Figure:
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=frame["date"], y=frame["Close"], name="收盤",
                                line=dict(color="#2b6cb0", width=1.6)))
    for zone in levels["buy_zones"]:
        figure.add_hrect(y0=zone["low"], y1=zone["high"], line_width=0,
                         fillcolor="rgba(21,128,61,0.16)")
    for target in levels["sell_targets"]:
        figure.add_hrect(y0=target["low"], y1=target["high"], line_width=0,
                         fillcolor="rgba(185,28,28,0.14)")
    figure.add_hline(y=levels["stop_loss"], line_dash="dot", line_color="#b91c1c",
                     annotation_text="停損", annotation_position="right")
    figure.update_layout(title=f"{label} 現價 {levels['current']:,.2f}（綠＝買進區間、紅＝賣出價位）",
                         height=460, margin=dict(l=10, r=10, t=48, b=10),
                         showlegend=False)
    return figure


def _render_stock_tab():
    market = st.selectbox("市場", ["TW", "US", "JP"], key="levels_market")
    symbol = st.text_input("股票代號", value=DEFAULT_SYMBOL[market], key="levels_symbol").strip()
    years = st.slider("回看年數", 1, 5, 2, key="levels_years")
    if not st.button("評估個股", key="levels_stock_run") or not symbol:
        st.info("輸入代號後按「評估個股」。")
        return

    client = {"TW": TaiwanMarketClient, "US": USMarketClient, "JP": JapanMarketClient}[market]()
    end = datetime.now().strftime("%Y-%m-%d")
    start = (datetime.now() - timedelta(days=int(years * 365) + 10)).strftime("%Y-%m-%d")
    try:
        with st.spinner("取得價格資料…"):
            frame = client.stock_price(symbol, start, end)
    except Exception as error:
        st.error(f"取得價格失敗：{error}")
        return

    try:
        levels = evaluate_levels(frame)
    except LevelError as error:
        st.error(str(error))
        return

    for line in render_levels(levels, label=f"{symbol} ({market})"):
        st.write(line)
    st.dataframe(_levels_table(levels), hide_index=True, use_container_width=True)
    st.plotly_chart(_chart(frame, levels, f"{symbol} ({market})"), use_container_width=True)


def _render_metal_tab():
    st.caption("黃金／白銀以 COMEX 期貨報價（美元／盎司）評估；台灣 ETF 另行列出。")
    if st.button("更新貴金屬價位", key="levels_metals_run"):
        with st.spinner("取得黃金、白銀與 ETF 報價…"):
            st.session_state["metal_results"] = evaluate_all()

    results = st.session_state.get("metal_results")
    if not results:
        st.info("按「更新貴金屬價位」載入。")
        return

    ratio = gold_silver_ratio()
    if ratio:
        columns = st.columns(4)
        columns[0].metric("金銀比", f"{ratio['current']}")
        columns[1].metric("近一年均值", f"{ratio['mean_1y']}")
        columns[2].metric("近一年最低", f"{ratio['min_1y']}")
        columns[3].metric("近一年最高", f"{ratio['max_1y']}")
        st.caption("金銀比偏高代表白銀相對黃金便宜；回歸均值時白銀通常漲得比黃金多，但也跌得更兇。")

    for result in results:
        st.subheader(f"{result['symbol']} {result['name']}（{result['unit']}）")
        if "error" in result:
            st.warning(result["error"])
            continue
        levels = result["levels"]
        for line in render_levels(levels):
            st.write(line)
        st.dataframe(_levels_table(levels), hide_index=True, use_container_width=True)
        consensus = result.get("consensus")
        if consensus:
            st.caption(f"機構情境參考（{CONSENSUS_AS_OF}，人工維護，非本頁計算）：{consensus['summary']}")
            st.dataframe(pd.DataFrame(consensus["forecasts"]), hide_index=True,
                         use_container_width=True)

    st.subheader("要盯的催化劑")
    for item in MACRO_WATCH:
        st.write(f"- {item}")
    st.caption("以上為依價格結構推導的情境規劃，不是預測，也不構成投資建議。")


def show_levels():
    st.title("價位評估")
    st.caption("買進區間與賣出價位由價格結構（均線、區間高低點）與 ATR 推導，"
               "個股與貴金屬共用同一套規則。")
    init_db()
    stock_tab, metal_tab = st.tabs(["個股", "貴金屬"])
    with stock_tab:
        _render_stock_tab()
    with metal_tab:
        _render_metal_tab()
