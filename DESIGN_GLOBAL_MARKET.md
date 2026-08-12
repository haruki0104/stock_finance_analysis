# Feature Design: Global Market Support

## Overview
Expand the system to analyze US and Japanese stocks alongside existing Taiwan stocks.

## Key Changes
1.  **Dashboard UI:**
    - Add a sidebar dropdown menu: `Market Selection` (Taiwan, US, Japan).
    - Dynamically filter or fetch stock lists based on the selected market.

2.  **Data Acquisition (Refactoring):**
    - Introduce an abstract `MarketClient` interface.
    - Implement `TaiwanMarketClient` (existing), `USMarketClient` (e.g., using `yfinance`), and `JapanMarketClient`.
    - Modify `src/data/` to select the client based on the user's market selection.

3.  **Analysis Logic:**
    - Global market analysis may require different scoring logic (e.g., sector benchmarks). We will reuse current technical indicators but define new fundamental benchmarks for US/JP markets.

## Plan
1.  **Branching:** Already on `feat-global-market`.
2.  **Dependency Update:** Add `yfinance` to `requirements.txt`.
3.  **UI Updates:** Update `src/dashboard/app.py` for the market selector.
4.  **Client Implementation:** Implement global market clients.
5.  **Integration:** Update `src/main.py` to support market selection in commands.
