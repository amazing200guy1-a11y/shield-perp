"""Pytest suite for ShieldPerp pm-AMM parity, Pyth Hermes parsing, World ID 0 bps fee, and FastAPI endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.pm_amm import (
    SCALE,
    anchor_discriminator,
    compute_hedge_quote,
    encode_hedge_instruction_data,
    encode_initialize_market_data,
    initial_tail_skew_e6,
    normal_cdf_e6,
    pm_amm_implied_prob_e6,
    quote_pm_shares_out,
    simulate_crash_curve,
)
from backend.pyth_feed import PYTH_FEED_IDS, parse_hermes_response
from scripts import verify_pm_amm_math

client = TestClient(app)


def test_fixed_point_parity_with_scripts_and_rust() -> None:
    shares_b, avg_b = quote_pm_shares_out(0, 0, 10_000_000_000, 1_000_000, 50_000_000, True)
    shares_s, avg_s = verify_pm_amm_math.quote_pm_shares_out(
        0, 0, 10_000_000_000, 1_000_000, 50_000_000, True
    )
    assert shares_b == shares_s
    assert avg_b == avg_s
    assert abs(normal_cdf_e6(0) - 500_000) <= 5_000

    p_far = pm_amm_implied_prob_e6(0, 5_000_000_000, 10_000_000_000, 1_000_000)
    p_near = pm_amm_implied_prob_e6(0, 5_000_000_000, 10_000_000_000, 160_000)
    assert p_near > p_far > 500_000

    x_tail = initial_tail_skew_e6(10_000_000_000, 800)
    assert x_tail == verify_pm_amm_math.initial_tail_skew_e6(10_000_000_000, 800)
    shares_tail, _ = quote_pm_shares_out(x_tail, 0, 10_000_000_000, 1_000_000, 50_000_000, True)
    assert shares_tail > 220_000_000


def test_world_id_zero_fee_vs_standard_30bps() -> None:
    std_q = compute_hedge_quote(
        entry_price_usd=200.0,
        mark_price_usd=200.0,
        perp_collateral_usd=1000.0,
        leverage_x=10,
        hedge_usdc=100.0,
        is_long_perp=True,
        world_human_verified=False,
    )
    world_q = compute_hedge_quote(
        entry_price_usd=200.0,
        mark_price_usd=200.0,
        perp_collateral_usd=1000.0,
        leverage_x=10,
        hedge_usdc=100.0,
        is_long_perp=True,
        world_human_verified=True,
    )
    assert std_q["fee_bps"] == 30
    assert std_q["protocol_fee_usd"] == pytest.approx(0.30, abs=1e-4)
    assert world_q["fee_bps"] == 0
    assert world_q["protocol_fee_usd"] == 0.0
    assert world_q["pm_shares_out"] > std_q["pm_shares_out"]


def test_crash_survival_simulation_saves_liquidation() -> None:
    sim = simulate_crash_curve(
        entry_price_usd=200.0,
        mark_price_usd=200.0,
        perp_collateral_usd=1000.0,
        leverage_x=10,
        hedge_usdc=150.0,
        is_long_perp=True,
        world_human_verified=True,
        trigger_drop_pct=8.0,
    )
    assert sim["quote"]["shielded_liq_price_usd"] < sim["quote"]["unshielded_liq_price_usd"]
    # At -10% shock: 10x long equity would drop to 0 without hedge, but +$150 hedge (~298 shares = $298) rescues equity
    minus_10 = [pt for pt in sim["curve"] if pt["shock_pct"] == -10][0]
    assert minus_10["unshielded_liquidated"] is True
    assert minus_10["shield_triggered"] is True
    assert minus_10["shielded_equity_usd"] > minus_10["unshielded_equity_usd"]


def test_pyth_hermes_parser_handles_live_schema() -> None:
    sample = {
        "parsed": [
            {
                "id": PYTH_FEED_IDS["SOL/USD"],
                "price": {"price": "20455000000", "conf": "12000000", "expo": -8, "publish_time": 1700000000},
            }
        ]
    }
    parsed = parse_hermes_response(sample, now_ts=1700000010)
    assert "SOL/USD" in parsed
    assert parsed["SOL/USD"]["price_usd"] == pytest.approx(204.55, rel=1e-4)
    assert parsed["SOL/USD"]["age_sec"] == 10
    assert parsed["SOL/USD"]["source"] == "pyth_hermes_live"


def test_anchor_borsh_payload_length_and_discriminator() -> None:
    disc = anchor_discriminator("hedge_perp_position")
    assert len(disc) == 8
    tx = encode_hedge_instruction_data(
        hedge_id=42,
        perp_collateral_usd=1000.0,
        leverage_x=10,
        hedge_usdc=50.0,
        is_long_perp=True,
        world_human_verified=True,
        world_nullifier_hex="ab" * 32,
    )
    # 8 (disc) + 8 + 8 + 1 + 8 + 1 + 1 + 32 = 67 bytes = 134 hex chars
    assert len(bytes.fromhex(tx["data_hex"])) == 67
    assert tx["args"]["hedge_id"] == 42

    init_tx = encode_initialize_market_data(
        market_id=101,
        title="SOL-PERP Event Shield",
        entry_price_usd=200.0,
        liquidity_l_usd=10000.0,
        trigger_drop_pct=8.0,
    )
    assert len(bytes.fromhex(init_tx["discriminator_hex"])) == 8
    assert init_tx["args"]["trigger_drop_bps"] == 800


def test_fastapi_endpoints_end_to_end() -> None:
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_cfg = client.get("/api/config")
    assert r_cfg.status_code == 200
    assert "world" in r_cfg.json()["bounties_and_judges"]

    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "ShieldPerp" in r_root.text

    r_world = client.post(
        "/api/world-id/verify",
        json={"wallet_address": "DemoSolflareWallet11111111111111111111111"},
    )
    assert r_world.status_code == 200
    assert r_world.json()["verified"] is True
    assert r_world.json()["fee_bps"] == 0

    r_sim = client.post(
        "/api/pm-amm/simulate-crash",
        json={
            "entry_price_usd": 200.0,
            "mark_price_usd": 198.4,
            "perp_collateral_usd": 1000.0,
            "leverage_x": 10,
            "hedge_usdc": 50.0,
            "is_long_perp": True,
            "world_human_verified": True,
        },
    )
    assert r_sim.status_code == 200
    data = r_sim.json()
    assert len(data["curve"]) == 21
    assert data["quote"]["fee_bps"] == 0

    r_tx = client.post(
        "/api/tx/hedge-payload",
        json={
            "hedge_id": 7,
            "perp_collateral_usd": 1000.0,
            "leverage_x": 10,
            "hedge_usdc": 50.0,
            "is_long_perp": True,
            "world_human_verified": True,
            "world_nullifier_hex": r_world.json()["world_nullifier_hex"],
        },
    )
    assert r_tx.status_code == 200
    tx_json = r_tx.json()
    assert len(tx_json["data_hex"]) == 134
    assert "init_market_instruction" in tx_json
