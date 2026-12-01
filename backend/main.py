"""ShieldPerp FastAPI Backend: pm-AMM Perp Hedging, Pyth Hermes Oracles & Anchor TX Builder."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.pm_amm import (
    compute_hedge_quote,
    encode_hedge_instruction_data,
    simulate_crash_curve,
)
from backend.pyth_feed import fetch_pyth_prices

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_HTML = ROOT_DIR / "frontend" / "index.html"

DEFAULT_PROGRAM_ID = os.getenv(
    "SHIELD_PERP_PROGRAM_ID", "ShLd111111111111111111111111111111111111111"
)
DEFAULT_RPC_URL = os.getenv("ORBITFLARE_RPC_URL", "https://api.devnet.solana.com")

app = FastAPI(
    title="ShieldPerp API",
    description="One-Click pm-AMM Event Hedging for Solana Perp Traders (PredictSpark + Phoenix + Solflare + World ID)",
    version="1.0.0",
)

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
    hedge_id: int = Field(1, ge=1)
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
    return encode_hedge_instruction_data(**req.model_dump())
