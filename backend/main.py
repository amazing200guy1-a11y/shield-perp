"""ShieldPerp FastAPI Backend: pm-AMM Perp Hedging, Pyth Hermes Oracles & Anchor TX Builder."""

from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.autonomous_risk_monitor import risk_monitor

from backend.pm_amm import (
    compute_hedge_quote,
    encode_hedge_instruction_data,
    encode_initialize_market_data,
    simulate_crash_curve,
)
from backend.pyth_feed import fetch_pyth_prices

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_HTML = ROOT_DIR / "frontend" / "index.html"

DEFAULT_PROGRAM_ID = os.getenv(
    "SHIELD_PERP_PROGRAM_ID", "Fg1fKEPgxMy3J4FKJ3m7NjHRbeuBY3JhUtxadZoWbiee"
)
DEFAULT_RPC_URL = os.getenv("ORBITFLARE_RPC_URL", "https://api.devnet.solana.com")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    risk_monitor.start()
    try:
        yield
    finally:
        await risk_monitor.stop()


app = FastAPI(
    title="ShieldPerp API",
    description="One-Click pm-AMM Event Hedging for Solana Perp Traders (PredictSpark + Phoenix + Solflare + World ID)",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/api/autonomous/status")
async def autonomous_status() -> dict[str, object]:
    return risk_monitor.get_status()


@app.post("/api/autonomous/pause")
async def autonomous_pause() -> dict[str, object]:
    risk_monitor.pause()
    return risk_monitor.get_status()


@app.post("/api/autonomous/resume")
async def autonomous_resume() -> dict[str, object]:
    risk_monitor.resume()
    return risk_monitor.get_status()


@app.post("/api/autonomous/trigger")
async def autonomous_trigger() -> dict[str, object]:
    try:
        entry = await risk_monitor.run_cycle_once()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Autonomous cycle failed: {exc}") from exc
    return {"entry": entry, "status": risk_monitor.get_status()}

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class QuoteRequest(BaseModel):
    entry_price_usd: float = Field(200.0, gt=0)
    mark_price_usd: float = Field(198.4, gt=0)
    perp_collateral_usd: float = Field(1000.0, gt=0)
    leverage_x: int = Field(10, ge=1, le=50)
    hedge_usdc: float = Field(50.0, gt=0)
    is_long_perp: bool = True
    world_human_verified: bool = False
    tau_hours: float = Field(24.0, gt=0.1, le=720.0)
    liquidity_l_usd: float = Field(10000.0, ge=100.0)
    trigger_drop_pct: float = Field(8.0, ge=1.0, le=50.0)


class WorldVerifyRequest(BaseModel):
    wallet_address: str = Field(..., min_length=8)
    proof_mode: Literal["world_id_demo", "world_id_orb"] = "world_id_demo"
    external_nullifier: str = "shieldperp-devnet-v1"


class HedgeTxPayloadRequest(BaseModel):
    market_id: int = Field(101, ge=1)
    hedge_id: int = Field(1, ge=1)
    title: str = "SOL-PERP Event Shield (24h)"
    entry_price_usd: float = Field(200.0, gt=0)
    liquidity_l_usd: float = Field(10000.0, ge=100.0)
    trigger_drop_pct: float = Field(8.0, ge=0.0, le=50.0)
    seed_vault_lamports: int = Field(20_000_000, ge=0)
    perp_collateral_usd: float = Field(1000.0, gt=0)
    leverage_x: int = Field(10, ge=1, le=50)
    hedge_usdc: float = Field(50.0, gt=0)
    is_long_perp: bool = True
    world_human_verified: bool = False
    world_nullifier_hex: str = "0" * 64


@app.get("/", include_in_schema=False)
async def serve_frontend() -> FileResponse:
    return FileResponse(FRONTEND_HTML)


@app.get("/api/health")
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "shield-perp",
        "cluster": "devnet",
        "program_id": DEFAULT_PROGRAM_ID,
        "wedge": "1-Click Event Hedging for Solana Perp Traders via PredictSpark pm-AMM",
    }


@app.get("/api/config")
async def get_config() -> dict[str, object]:
    return {
        "program_id": DEFAULT_PROGRAM_ID,
        "default_rpc_url": DEFAULT_RPC_URL,
        "fallback_rpc_url": "https://api.devnet.solana.com",
        "cluster": "devnet",
        "explorer_base": "https://explorer.solana.com/tx/",
        "bounties_and_judges": {
            "predictspark_pm_amm": "Uniform Gaussian pm-AMM invariant L * sqrt(T - t)",
            "phoenix": "Orderbook perp liquidation protection during binary macro events",
            "solflare": "1-click transaction preview & PDA receipt settlement",
            "world": "World ID Verified Human 0 bps fee tier (vs 30 bps standard)",
            "orbitflare": "Configurable OrbitFlare Devnet Free RPC endpoint",
        },
    }


@app.get("/api/pyth/prices")
async def pyth_prices() -> dict[str, object]:
    return await fetch_pyth_prices()


@app.post("/api/pm-amm/quote")
async def pm_amm_quote(req: QuoteRequest) -> dict[str, object]:
    return compute_hedge_quote(**req.model_dump())


@app.post("/api/pm-amm/simulate-crash")
async def pm_amm_simulate_crash(req: QuoteRequest) -> dict[str, object]:
    return simulate_crash_curve(**req.model_dump())


@app.post("/api/world-id/verify")
async def world_id_verify(req: WorldVerifyRequest) -> dict[str, object]:
    """Issue a deterministic Devnet nullifier hash for World ID Verified Human fee waiver."""
    digest = hashlib.sha256(
        f"{req.external_nullifier}:{req.proof_mode}:{req.wallet_address}".encode("utf-8")
    ).hexdigest()
    return {
        "verified": True,
        "proof_mode": req.proof_mode,
        "fee_bps": 0,
        "standard_fee_bps": 30,
        "world_nullifier_hex": digest,
        "perk": "0 bps Protocol Fee + Sybil-Resistant Verified Human Badge",
    }


@app.post("/api/tx/hedge-payload")
async def build_hedge_payload(req: HedgeTxPayloadRequest) -> dict[str, object]:
    hedge_ix = encode_hedge_instruction_data(
        hedge_id=req.hedge_id,
        perp_collateral_usd=req.perp_collateral_usd,
        leverage_x=req.leverage_x,
        hedge_usdc=req.hedge_usdc,
        is_long_perp=req.is_long_perp,
        world_human_verified=req.world_human_verified,
        world_nullifier_hex=req.world_nullifier_hex,
    )
    init_ix = encode_initialize_market_data(
        market_id=req.market_id,
        title=req.title,
        entry_price_usd=req.entry_price_usd,
        liquidity_l_usd=req.liquidity_l_usd,
        trigger_drop_pct=req.trigger_drop_pct,
        seed_vault_lamports=req.seed_vault_lamports,
    )
    return {
        **hedge_ix,
        "market_id": req.market_id,
        "init_market_instruction": init_ix,
    }
