"""Autonomous Risk Monitor Daemon for ShieldPerp: continuous Pyth Sense -> pm-AMM Hedge Eval -> Ledger."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import os
from typing import Any

from backend.pm_amm import compute_hedge_quote
from backend.pyth_feed import fetch_pyth_prices

DEFAULT_INTERVAL_SEC = int(os.getenv("SHIELD_MONITOR_INTERVAL_SEC", "45"))


class AutonomousRiskMonitor:
    """Continuously monitors Pyth prices and computes autonomous pm-AMM hedge triggers."""

    def __init__(self, interval_sec: int = DEFAULT_INTERVAL_SEC) -> None:
        self.interval_sec = max(15, interval_sec)
        self.running = True
        self.cycle_count = 0
        self.last_error: str | None = None
        self.ledger: deque[dict[str, Any]] = deque(maxlen=25)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def pause(self) -> None:
        self.running = False

    def resume(self) -> None:
        self.running = True

    async def run_cycle_once(self) -> dict[str, Any]:
        self.cycle_count += 1
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        prices = await fetch_pyth_prices()
        sol_feed = prices.get("feeds", {}).get("SOL/USD", {})
        sol_price = float(sol_feed.get("price_usd") or 198.40)
        entry_price = round(sol_price * 1.03, 4)
        quote = compute_hedge_quote(
            entry_price_usd=entry_price,
            mark_price_usd=sol_price,
            perp_collateral_usd=1_000.0,
            leverage_x=10,
            hedge_usdc=40.0,
        )

        entry = {
            "cycle": self.cycle_count,
            "timestamp": ts,
            "pyth_status": prices.get("status", "live"),
            "sol_price_usd": round(sol_price, 4),
            "reference_notional_usd": quote.get("perp_notional_usd"),
            "leverage_x": 10,
            "hedge_usdc": quote.get("hedge_usdc"),
            "implied_prob": quote.get("implied_prob"),
            "status": "HEDGE_STAGED" if sol_price < entry_price * 0.96 else "MONITORING_SAFE",
        }
        self.ledger.appendleft(entry)
        self.last_error = None
        return entry

    async def _run_loop(self) -> None:
        while True:
            if self.running:
                try:
                    await self.run_cycle_once()
                except Exception as exc:
                    self.last_error = str(exc)
            await asyncio.sleep(self.interval_sec)

    def get_status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "interval_sec": self.interval_sec,
            "cycle_count": self.cycle_count,
            "last_error": self.last_error,
            "ledger": list(self.ledger),
        }


risk_monitor = AutonomousRiskMonitor()
