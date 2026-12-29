"""Local trading and research dashboard."""
from pathlib import Path
import sys

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.config import _ensure_dirs
from src.dashboard.trade_view import show

st.set_page_config(page_title="台股交易與分析", layout="wide")
_ensure_dirs()
page = st.sidebar.radio("功能", ["現股交易", "多因子分析", "價位評估"])
if page == "現股交易":
    show()
elif page == "多因子分析":
    from src.dashboard.analysis_view import show_analysis

    show_analysis()
else:
    from src.dashboard.levels_view import show_levels

    show_levels()
