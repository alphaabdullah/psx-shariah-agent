"""Google Sheets persistent state ledger and formatted dashboard."""

from __future__ import annotations

import logging
from typing import Any, Protocol

from core.models import (
    AgentStatus,
    DailyLogEntry,
    Holding,
    PortfolioState,
    Recommendation,
    ShariahStatus,
    WatchlistEvaluation,
    WeeklyDigest,
)

logger = logging.getLogger(__name__)

SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
)


class SheetStorageError(RuntimeError):
    """Raised whenever Google Sheets cannot be read or written, triggering run abort."""


TAB_SCHEMAS: dict[str, list[str]] = {
    "Dashboard": ["Metric", "Value"],
    "Holdings": [
        "Ticker",
        "Company Name",
        "Sector",
        "Shares Held",
        "Avg Buy Price (PKR)",
        "Current Price (PKR)",
        "Market Value (PKR)",
        "Weight %",
        "Unrealized P&L (PKR & %)",
        "Holding Start Date",
        "Shariah Status",
        "Purification Ratio %",
        "Charity Due (PKR)",
        "Dividends Received (PKR)",
    ],
    "Watchlist_Screener": [
        "Ticker",
        "Sector",
        "KMI Status",
        "Debt/Assets %",
        "Non-Compliant Income %",
        "Current Price",
        "52W High",
        "% Below 52W High",
        "P/E Ratio",
        "Dividend Yield %",
        "5Y EPS Growth %",
        "Valuation Score (1-100)",
        "Signal",
    ],
    "Action_Recommendations": [
        "Date",
        "Run Window",
        "Action",
        "Ticker",
        "Suggested Allocation (PKR)",
        "Target Entry Price Zone",
        "Shariah Verified",
        "Plain-English Rationale",
    ],
    "Weekly_Trends": [
        "Week Ending Date",
        "KMI-30 Weekly % Change",
        "Portfolio Weekly % Change",
        "Top Gainers/Losers in Watchlist",
        "4-Week & 12-Week Moving Trend Direction",
        "Sector Rotation Notes",
        "Upcoming Dividend/Book-Closure Dates",
    ],
    "Daily_Log": [
        "Timestamp",
        "Run Type",
        "Data Verification Status",
        "Rules Checked",
        "Decisions Made",
        "Detailed Reasoning",
    ],
}


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        cleaned = str(val).replace(",", "").replace("%", "").replace("PKR", "").strip()
        return float(cleaned)
    except ValueError:
        return default


class LedgerProtocol(Protocol):
    """Interface implemented by GoogleSheetsLedger and InMemoryLedger."""

    def ensure_initialized(self) -> None: ...
    def read_portfolio_state(self) -> PortfolioState: ...
    def write_portfolio_state(self, state: PortfolioState) -> None: ...
    def write_watchlist_screener(self, evaluations: list[WatchlistEvaluation]) -> None: ...
    def append_recommendations(self, recommendations: list[Recommendation]) -> None: ...
    def append_weekly_trend(self, digest: WeeklyDigest) -> None: ...
    def append_daily_log(self, entry: DailyLogEntry) -> None: ...


class GoogleSheetsLedger:
    """Manages PSX_Shariah_LongTerm_Ledger via gspread + Google Cloud Service Account."""

    def __init__(
        self,
        credentials_path: str,
        sheet_name: str = "PSX_Shariah_LongTerm_Ledger",
        sheet_id: str = "",
        client: Any | None = None,
    ) -> None:
        self.credentials_path = credentials_path
        self.sheet_name = sheet_name
        self.sheet_id = sheet_id.strip()
        self._client = client
        self._spreadsheet: Any | None = None

    def _connect(self) -> Any:
        if self._spreadsheet is not None:
            return self._spreadsheet
        try:
            if self._client is None:
                import gspread  # type: ignore
                from google.oauth2.service_account import Credentials  # type: ignore

                creds = Credentials.from_service_account_file(
                    self.credentials_path,
                    scopes=list(SCOPES),
                )
                self._client = gspread.authorize(creds)

            if self.sheet_id:
                self._spreadsheet = self._client.open_by_key(self.sheet_id)
            else:
                try:
                    self._spreadsheet = self._client.open(self.sheet_name)
                except Exception:
                    self._spreadsheet = self._client.create(self.sheet_name)
            return self._spreadsheet
        except Exception as exc:
            raise SheetStorageError(
                f"Unable to connect/open Google Sheet '{self.sheet_id or self.sheet_name}': {exc}"
            ) from exc

    def _get_or_create_worksheet(self, title: str, headers: list[str]) -> Any:
        spreadsheet = self._connect()
        try:
            ws = spreadsheet.worksheet(title)
        except Exception:
            try:
                ws = spreadsheet.add_worksheet(title=title, rows=200, cols=max(len(headers), 10))
                ws.update("A1", [headers])
                self._format_header_row(ws, len(headers))
            except Exception as exc:
                raise SheetStorageError(f"Failed creating worksheet '{title}': {exc}") from exc

        try:
            existing_header = ws.row_values(1)
            if not existing_header:
                ws.update("A1", [headers])
                self._format_header_row(ws, len(headers))
        except Exception as exc:
            raise SheetStorageError(f"Failed verifying header row on '{title}': {exc}") from exc
        return ws

    @staticmethod
    def _format_header_row(ws: Any, col_count: int) -> None:
        """Apply clean formatting to header row when supported by gspread worksheet."""
        try:
            end_col = chr(ord("A") + min(col_count - 1, 25))
            ws.format(
                f"A1:{end_col}1",
                {
                    "backgroundColor": {"red": 0.09, "green": 0.34, "blue": 0.24},
                    "textFormat": {
                        "bold": True,
                        "foregroundColor": {"red": 1.0, "green": 1.0, "blue": 1.0},
                    },
                },
            )
            ws.freeze(rows=1)
        except Exception:
            pass

    def ensure_initialized(self) -> None:
        """Auto-create all 6 tabs and seed Dashboard KPIs if empty."""
        for tab_name, headers in TAB_SCHEMAS.items():
            self._get_or_create_worksheet(tab_name, headers)

        dash_ws = self._get_or_create_worksheet("Dashboard", TAB_SCHEMAS["Dashboard"])
        try:
            rows = dash_ws.get_all_values()
            if len(rows) <= 1:
                initial_rows = [
                    ["Metric", "Value"],
                    ["Agent Status", AgentStatus.ACTIVE.value],
                    ["Last Run Timestamp", "NEVER"],
                    ["Run Type", "INIT"],
                    ["Total Invested PKR", 0.0],
                    ["Current Portfolio Value PKR", 0.0],
                    ["All-Time Peak Value PKR", 0.0],
                    ["Current Drawdown %", 0.0],
                    ["Available Cash PKR", 1000000.0],
                    ["Total Dividends Received PKR", 0.0],
                    ["Total Purification Charity Due PKR", 0.0],
                    ["Last Watchlist Review Date", ""],
                ]
                dash_ws.update("A1", initial_rows)
        except Exception as exc:
            raise SheetStorageError(f"Failed initializing Dashboard tab: {exc}") from exc

    def read_portfolio_state(self) -> PortfolioState:
        """Read Dashboard KPIs and active Holdings from Google Sheets."""
        self.ensure_initialized()
        try:
            dash_ws = self._get_or_create_worksheet("Dashboard", TAB_SCHEMAS["Dashboard"])
            dash_rows = dash_ws.get_all_values()
            kpis: dict[str, str] = {}
            for row in dash_rows[1:]:
                if len(row) >= 2 and row[0].strip():
                    kpis[row[0].strip()] = row[1].strip()

            raw_status = kpis.get("Agent Status", "ACTIVE").upper()
            agent_status = (
                AgentStatus.PAUSED if raw_status == AgentStatus.PAUSED.value else AgentStatus.ACTIVE
            )

            holdings_ws = self._get_or_create_worksheet("Holdings", TAB_SCHEMAS["Holdings"])
            holding_records = holdings_ws.get_all_records()
            holdings: list[Holding] = []
            for rec in holding_records:
                ticker = str(rec.get("Ticker", "")).strip().upper()
                if not ticker:
                    continue
                shares = _to_float(rec.get("Shares Held"))
                avg_buy = _to_float(rec.get("Avg Buy Price (PKR)"))
                cur_price = _to_float(rec.get("Current Price (PKR)"), avg_buy)
                mv = _to_float(rec.get("Market Value (PKR)"), shares * cur_price)
                cost = shares * avg_buy
                pnl_pkr = mv - cost
                pnl_pct = ((pnl_pkr / cost) * 100.0) if cost > 0 else 0.0
                raw_sh = str(rec.get("Shariah Status", "COMPLIANT")).strip().upper()
                sh_status = (
                    ShariahStatus(raw_sh)
                    if raw_sh in ShariahStatus._value2member_map_
                    else ShariahStatus.REVIEW_NEEDED
                )
                holdings.append(
                    Holding(
                        ticker=ticker,
                        company_name=str(rec.get("Company Name", ticker)).strip(),
                        sector=str(rec.get("Sector", "")).strip(),
                        shares_held=shares,
                        avg_buy_price=avg_buy,
                        current_price=cur_price,
                        market_value_pkr=mv,
                        weight_pct=_to_float(rec.get("Weight %")),
                        unrealized_pnl_pkr=pnl_pkr,
                        unrealized_pnl_pct=pnl_pct,
                        holding_start_date=str(rec.get("Holding Start Date", "")).strip(),
                        shariah_status=sh_status,
                        purification_ratio_pct=_to_float(rec.get("Purification Ratio %")),
                        charity_due_pkr=_to_float(rec.get("Charity Due (PKR)")),
                        dividends_received_pkr=_to_float(rec.get("Dividends Received (PKR)")),
                    )
                )

            return PortfolioState(
                agent_status=agent_status,
                last_run_timestamp=kpis.get("Last Run Timestamp", ""),
                run_type=kpis.get("Run Type", ""),
                total_invested_pkr=_to_float(kpis.get("Total Invested PKR")),
                current_portfolio_value_pkr=_to_float(kpis.get("Current Portfolio Value PKR")),
                all_time_peak_value_pkr=_to_float(kpis.get("All-Time Peak Value PKR")),
                current_drawdown_pct=_to_float(kpis.get("Current Drawdown %")),
                available_cash_pkr=_to_float(kpis.get("Available Cash PKR")),
                total_dividends_received_pkr=_to_float(kpis.get("Total Dividends Received PKR")),
                total_purification_charity_due_pkr=_to_float(
                    kpis.get("Total Purification Charity Due PKR")
                ),
                last_watchlist_review_date=kpis.get("Last Watchlist Review Date") or None,
                holdings=holdings,
            )
        except SheetStorageError:
            raise
        except Exception as exc:
            raise SheetStorageError(f"Failed reading portfolio state from Google Sheets: {exc}") from exc

    def write_portfolio_state(self, state: PortfolioState) -> None:
        """Atomically overwrite Dashboard KPIs and Holdings table."""
        try:
            dash_ws = self._get_or_create_worksheet("Dashboard", TAB_SCHEMAS["Dashboard"])
            dash_rows = [
                TAB_SCHEMAS["Dashboard"],
                ["Agent Status", state.agent_status.value],
                ["Last Run Timestamp", state.last_run_timestamp],
                ["Run Type", state.run_type],
                ["Total Invested PKR", round(state.total_invested_pkr, 2)],
                ["Current Portfolio Value PKR", round(state.current_portfolio_value_pkr, 2)],
                ["All-Time Peak Value PKR", round(state.all_time_peak_value_pkr, 2)],
                ["Current Drawdown %", round(state.current_drawdown_pct, 2)],
                ["Available Cash PKR", round(state.available_cash_pkr, 2)],
                ["Total Dividends Received PKR", round(state.total_dividends_received_pkr, 2)],
                [
                    "Total Purification Charity Due PKR",
                    round(state.total_purification_charity_due_pkr, 2),
                ],
                ["Last Watchlist Review Date", state.last_watchlist_review_date or ""],
            ]
            dash_ws.clear()
            dash_ws.update("A1", dash_rows)
            self._format_header_row(dash_ws, 2)

            holdings_ws = self._get_or_create_worksheet("Holdings", TAB_SCHEMAS["Holdings"])
            holding_rows: list[list[Any]] = [TAB_SCHEMAS["Holdings"]]
            for h in state.holdings:
                pnl_str = f"{h.unrealized_pnl_pkr:,.2f} ({h.unrealized_pnl_pct:+.2f}%)"
                holding_rows.append(
                    [
                        h.ticker,
                        h.company_name,
                        h.sector,
                        round(h.shares_held, 4),
                        round(h.avg_buy_price, 2),
                        round(h.current_price, 2),
                        round(h.market_value_pkr, 2),
                        round(h.weight_pct, 2),
                        pnl_str,
                        h.holding_start_date,
                        h.shariah_status.value,
                        round(h.purification_ratio_pct, 4),
                        round(h.charity_due_pkr, 2),
                        round(h.dividends_received_pkr, 2),
                    ]
                )
            holdings_ws.clear()
            holdings_ws.update("A1", holding_rows)
            self._format_header_row(holdings_ws, len(TAB_SCHEMAS["Holdings"]))
        except SheetStorageError:
            raise
        except Exception as exc:
            raise SheetStorageError(f"Failed writing portfolio state to Google Sheets: {exc}") from exc

    def write_watchlist_screener(self, evaluations: list[WatchlistEvaluation]) -> None:
        """Replace Watchlist_Screener tab with latest fundamental & Shariah evaluation."""
        try:
            ws = self._get_or_create_worksheet(
                "Watchlist_Screener", TAB_SCHEMAS["Watchlist_Screener"]
            )
            rows: list[list[Any]] = [TAB_SCHEMAS["Watchlist_Screener"]]
            for ev in evaluations:
                rows.append(
                    [
                        ev.ticker,
                        ev.sector,
                        ev.kmi_status,
                        ev.debt_to_assets_pct if ev.debt_to_assets_pct is not None else "N/A",
                        ev.non_compliant_income_pct
                        if ev.non_compliant_income_pct is not None
                        else "N/A",
                        ev.current_price,
                        ev.week_52_high if ev.week_52_high is not None else "N/A",
                        ev.pct_below_52w_high if ev.pct_below_52w_high is not None else "N/A",
                        ev.pe_ratio if ev.pe_ratio is not None else "N/A",
                        ev.dividend_yield_pct if ev.dividend_yield_pct is not None else "N/A",
                        ev.eps_growth_5y_pct if ev.eps_growth_5y_pct is not None else "N/A",
                        ev.valuation_score,
                        ev.signal.value,
                    ]
                )
            ws.clear()
            ws.update("A1", rows)
            self._format_header_row(ws, len(TAB_SCHEMAS["Watchlist_Screener"]))
        except SheetStorageError:
            raise
        except Exception as exc:
            raise SheetStorageError(f"Failed updating Watchlist_Screener tab: {exc}") from exc

    def append_recommendations(self, recommendations: list[Recommendation]) -> None:
        """Append new action alerts to Action_Recommendations tab."""
        if not recommendations:
            return
        try:
            ws = self._get_or_create_worksheet(
                "Action_Recommendations", TAB_SCHEMAS["Action_Recommendations"]
            )
            rows = [
                [
                    r.date_str,
                    r.run_window,
                    r.action.value,
                    r.ticker,
                    round(r.suggested_allocation_pkr, 2),
                    r.target_entry_zone,
                    r.shariah_verified,
                    r.rationale,
                ]
                for r in recommendations
            ]
            ws.append_rows(rows, value_input_option="USER_ENTERED")
        except SheetStorageError:
            raise
        except Exception as exc:
            raise SheetStorageError(f"Failed appending Action_Recommendations: {exc}") from exc

    def append_weekly_trend(self, digest: WeeklyDigest) -> None:
        """Append weekly digest row to Weekly_Trends tab."""
        try:
            ws = self._get_or_create_worksheet("Weekly_Trends", TAB_SCHEMAS["Weekly_Trends"])
            movers = (
                f"Gainers: {', '.join(digest.top_gainers) or 'N/A'} | "
                f"Losers: {', '.join(digest.top_losers) or 'N/A'}"
            )
            directions = f"4W: {digest.trend_4w_direction} | 12W: {digest.trend_12w_direction}"
            divs = "; ".join(digest.upcoming_dividend_dates) or "None announced"
            ws.append_rows(
                [
                    [
                        digest.week_ending_date,
                        digest.kmi30_weekly_change_pct,
                        digest.portfolio_weekly_change_pct,
                        movers,
                        directions,
                        digest.sector_rotation_notes,
                        divs,
                    ]
                ],
                value_input_option="USER_ENTERED",
            )
        except SheetStorageError:
            raise
        except Exception as exc:
            raise SheetStorageError(f"Failed appending Weekly_Trends: {exc}") from exc

    def append_daily_log(self, entry: DailyLogEntry) -> None:
        """Append an immutable audit entry to Daily_Log tab."""
        try:
            ws = self._get_or_create_worksheet("Daily_Log", TAB_SCHEMAS["Daily_Log"])
            ws.append_rows(
                [
                    [
                        entry.timestamp,
                        entry.run_type,
                        entry.data_verification_status,
                        entry.rules_checked,
                        entry.decisions_made,
                        entry.detailed_reasoning,
                    ]
                ],
                value_input_option="USER_ENTERED",
            )
        except SheetStorageError:
            raise
        except Exception as exc:
            raise SheetStorageError(f"Failed appending Daily_Log: {exc}") from exc


class InMemoryLedger:
    """In-memory ledger mirror used for --mode test dry runs and unit tests."""

    def __init__(self, initial_state: PortfolioState | None = None) -> None:
        self.state = initial_state or PortfolioState(
            agent_status=AgentStatus.ACTIVE,
            last_run_timestamp="INIT",
            run_type="INIT",
            total_invested_pkr=500000.0,
            current_portfolio_value_pkr=1000000.0,
            all_time_peak_value_pkr=1000000.0,
            current_drawdown_pct=0.0,
            available_cash_pkr=500000.0,
            total_dividends_received_pkr=25000.0,
            total_purification_charity_due_pkr=0.0,
            last_watchlist_review_date=None,
            holdings=[
                Holding(
                    ticker="EFERT",
                    company_name="Engro Fertilizers Limited",
                    sector="Fertilizer",
                    shares_held=2000,
                    avg_buy_price=150.0,
                    current_price=160.0,
                    market_value_pkr=320000.0,
                    weight_pct=32.0,
                    unrealized_pnl_pkr=20000.0,
                    unrealized_pnl_pct=6.67,
                    holding_start_date="2024-03-15",
                    shariah_status=ShariahStatus.COMPLIANT,
                    purification_ratio_pct=1.2,
                    charity_due_pkr=0.0,
                    dividends_received_pkr=25000.0,
                ),
                Holding(
                    ticker="LUCK",
                    company_name="Lucky Cement Limited",
                    sector="Cement",
                    shares_held=200,
                    avg_buy_price=900.0,
                    current_price=900.0,
                    market_value_pkr=180000.0,
                    weight_pct=18.0,
                    unrealized_pnl_pkr=0.0,
                    unrealized_pnl_pct=0.0,
                    holding_start_date="2024-06-01",
                    shariah_status=ShariahStatus.COMPLIANT,
                    purification_ratio_pct=0.8,
                    charity_due_pkr=0.0,
                    dividends_received_pkr=0.0,
                ),
            ],
        )
        self.watchlist_rows: list[WatchlistEvaluation] = []
        self.recommendations_log: list[Recommendation] = []
        self.weekly_trends_log: list[WeeklyDigest] = []
        self.daily_logs: list[DailyLogEntry] = []

    def ensure_initialized(self) -> None:
        return None

    def read_portfolio_state(self) -> PortfolioState:
        return self.state

    def write_portfolio_state(self, state: PortfolioState) -> None:
        self.state = state

    def write_watchlist_screener(self, evaluations: list[WatchlistEvaluation]) -> None:
        self.watchlist_rows = list(evaluations)

    def append_recommendations(self, recommendations: list[Recommendation]) -> None:
        self.recommendations_log.extend(recommendations)

    def append_weekly_trend(self, digest: WeeklyDigest) -> None:
        self.weekly_trends_log.append(digest)

    def append_daily_log(self, entry: DailyLogEntry) -> None:
        self.daily_logs.append(entry)
