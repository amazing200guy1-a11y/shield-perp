"""Deterministic fixed-point pm-AMM pricing & Perp crash protection engine.

Mirrors programs/shield_perp/src/pm_amm_math.rs bit-for-bit on fixed-point math
and builds Borsh payloads for Anchor 0.30.1 client signing.
"""

from __future__ import annotations

import base64
import hashlib
import struct
import time
from typing import Any

SCALE = 1_000_000
SQRT_2PI_INV_E6 = 398_942
STANDARD_FEE_BPS = 30
WORLD_ID_FEE_BPS = 0


def isqrt(n: int) -> int:
    if n <= 0:
        return 0
    x = n
    y = (x + 1) // 2
    while y < x:
        x = y
        y = (x + n // x) // 2
    return x


def normal_pdf_e6(z_e6: int) -> int:
    abs_z = abs(z_e6)
    if abs_z >= 5_000_000:
        return 1
    z2_e6 = (abs_z * abs_z) // SCALE
    u = z2_e6 // 2
    u2 = (u * u) // SCALE
    u3 = (u2 * u) // SCALE
    u4 = (u3 * u) // SCALE
    denom = max(1, SCALE + u + (u2 // 2) + (u3 // 6) + (u4 // 24))
    exp_neg_u = (SCALE * SCALE) // denom
    return (SQRT_2PI_INV_E6 * exp_neg_u) // SCALE


def normal_cdf_e6(z_e6: int) -> int:
    if z_e6 <= -5_000_000:
        return 0
    if z_e6 >= 5_000_000:
        return SCALE
    neg = z_e6 < 0
    x = abs(z_e6)

    p = 231_641
    t = (SCALE * SCALE) // (SCALE + (p * x) // SCALE)
    t2 = (t * t) // SCALE
    t3 = (t2 * t) // SCALE
    t4 = (t3 * t) // SCALE
    t5 = (t4 * t) // SCALE

    poly = (
        319_381 * t
        - 356_564 * t2
        + 1_781_478 * t3
        - 1_821_256 * t4
        + 1_330_274 * t5
    ) // SCALE
    pdf = normal_pdf_e6(x)
    tail = (pdf * poly) // SCALE
    cdf_pos = max(0, min(SCALE, SCALE - tail))
    return (SCALE - cdf_pos) if neg else cdf_pos


def initial_tail_skew_e6(liquidity_l_e6: int, trigger_drop_bps: int) -> int:
    """Exact mirror of Rust initial_tail_skew_e6 for out-of-the-money crash triggers."""
    bps = max(0, min(5000, int(trigger_drop_bps)))
    return (max(100_000, liquidity_l_e6) * bps * 11) // 10_000


def pm_amm_implied_prob_e6(x_yes: int, y_no: int, liquidity_l: int, tau_e6: int) -> int:
    """Exact mirror of Rust pm_amm_implied_prob_e6: Phi((y - x) / (L * sqrt(tau)))."""
    sqrt_tau_e3 = isqrt(max(10_000, tau_e6))
    l_eff = max(1, (max(100_000, liquidity_l) * sqrt_tau_e3) // 1000)
    z_e6 = ((y_no - x_yes) * SCALE) // l_eff
    return max(20_000, min(980_000, normal_cdf_e6(z_e6)))


def quote_pm_shares_out(
    x_yes: int,
    y_no: int,
    liquidity_l: int,
    tau_e6: int,
    collateral_in_e6: int,
    buy_yes: bool,
) -> tuple[int, int]:
    """Exact mirror of Rust quote_pm_shares_out."""
    p_yes = pm_amm_implied_prob_e6(x_yes, y_no, liquidity_l, tau_e6)
    p_target = p_yes if buy_yes else (SCALE - p_yes)
    sqrt_tau_e3 = isqrt(max(10_000, tau_e6))
    l_eff = max(1, (max(100_000, liquidity_l) * sqrt_tau_e3) // 1000)
    impact_e6 = (collateral_in_e6 * SCALE) // (2 * l_eff)
    avg_price_e6 = max(30_000, min(980_000, p_target + impact_e6))
    shares_out_e6 = (collateral_in_e6 * SCALE) // avg_price_e6
    return int(shares_out_e6), avg_price_e6


def compute_hedge_quote(
    entry_price_usd: float,
    mark_price_usd: float,
    perp_collateral_usd: float,
    leverage_x: int,
    hedge_usdc: float,
    is_long_perp: bool = True,
    world_human_verified: bool = False,
    tau_hours: float = 24.0,
    liquidity_l_usd: float = 10_000.0,
    trigger_drop_pct: float = 8.0,
) -> dict[str, Any]:
    """Quote a 1-click pm-AMM tail crash shield and compute liquidation buffer improvement."""
    tau_ratio = max(0.01, min(1.0, tau_hours / 24.0))
    tau_e6 = int(round(tau_ratio * SCALE))
    hedge_e6 = max(1_000_000, int(round(hedge_usdc * SCALE)))
    liq_l_e6 = max(100_000, int(round(liquidity_l_usd * SCALE)))
    trigger_bps = max(0, min(5000, int(round(trigger_drop_pct * 100))))

    fee_bps = WORLD_ID_FEE_BPS if world_human_verified else STANDARD_FEE_BPS
    fee_e6 = (hedge_e6 * fee_bps) // 10_000
    net_hedge_e6 = max(1, hedge_e6 - fee_e6)

    # Calibrate initial reserve skew to out-of-the-money crash trigger distance (e.g. 8% -> ~18.9% prob -> ~5.2x payout)
    x_yes_e6 = initial_tail_skew_e6(liq_l_e6, trigger_bps)
    drift_ratio = ((entry_price_usd - mark_price_usd) / max(1e-6, entry_price_usd)) * (
        1.0 if is_long_perp else -1.0
    )
    y_no_e6 = max(0, int(round(drift_ratio * liq_l_e6 * 11.0)))

    implied_prob_e6 = pm_amm_implied_prob_e6(x_yes_e6, y_no_e6, liq_l_e6, tau_e6)
    shares_out_e6, avg_price_e6 = quote_pm_shares_out(
        x_yes_e6, y_no_e6, liq_l_e6, tau_e6, net_hedge_e6, True
    )

    shares_out = shares_out_e6 / SCALE
    avg_price = avg_price_e6 / SCALE
    max_payout_usd = shares_out
    net_gain_on_trigger_usd = max_payout_usd - hedge_usdc
    payout_multiplier = max_payout_usd / max(1e-6, hedge_usdc)
    effective_l = liquidity_l_usd * (tau_ratio**0.5)

    notional_usd = perp_collateral_usd * leverage_x
    liq_move_pct_unshielded = (0.90 / max(1, leverage_x)) * 100.0
    extra_margin_ratio = max(0.0, max_payout_usd - hedge_usdc) / max(1.0, notional_usd)
    liq_move_pct_shielded = min(95.0, liq_move_pct_unshielded + extra_margin_ratio * 100.0)

    if is_long_perp:
        unshielded_liq_price = entry_price_usd * (1.0 - liq_move_pct_unshielded / 100.0)
        shielded_liq_price = entry_price_usd * (1.0 - liq_move_pct_shielded / 100.0)
        trigger_price = entry_price_usd * (1.0 - trigger_drop_pct / 100.0)
    else:
        unshielded_liq_price = entry_price_usd * (1.0 + liq_move_pct_unshielded / 100.0)
        shielded_liq_price = entry_price_usd * (1.0 + liq_move_pct_shielded / 100.0)
        trigger_price = entry_price_usd * (1.0 + trigger_drop_pct / 100.0)

    return {
        "entry_price_usd": round(entry_price_usd, 4),
        "mark_price_usd": round(mark_price_usd, 4),
        "is_long_perp": is_long_perp,
        "leverage_x": leverage_x,
        "perp_collateral_usd": round(perp_collateral_usd, 2),
        "perp_notional_usd": round(notional_usd, 2),
        "hedge_usdc": round(hedge_usdc, 2),
        "stake_lamports": max(100_000, hedge_e6 // 10),
        "world_human_verified": world_human_verified,
        "fee_bps": fee_bps,
        "protocol_fee_usd": round(fee_e6 / SCALE, 4),
        "implied_prob": round(implied_prob_e6 / SCALE, 4),
        "avg_share_price_usd": round(avg_price, 4),
        "pm_shares_out": round(shares_out, 2),
        "max_payout_usd": round(max_payout_usd, 2),
        "net_shield_gain_usd": round(net_gain_on_trigger_usd, 2),
        "payout_multiplier": round(payout_multiplier, 2),
        "effective_liquidity_l_usd": round(effective_l, 2),
        "tau_hours": tau_hours,
        "trigger_drop_pct": trigger_drop_pct,
        "trigger_price_usd": round(trigger_price, 2),
        "unshielded_liq_price_usd": round(max(0.0, unshielded_liq_price), 2),
        "shielded_liq_price_usd": round(max(0.0, shielded_liq_price), 2),
        "liq_buffer_extension_pct": round(liq_move_pct_shielded - liq_move_pct_unshielded, 2),
    }


def simulate_crash_curve(
    entry_price_usd: float,
    mark_price_usd: float,
    perp_collateral_usd: float,
    leverage_x: int,
    hedge_usdc: float,
    is_long_perp: bool = True,
    world_human_verified: bool = False,
    tau_hours: float = 24.0,
    liquidity_l_usd: float = 10_000.0,
    trigger_drop_pct: float = 8.0,
) -> dict[str, Any]:
    """Generate scenario points from -20% to +20% comparing unshielded vs pm-AMM shielded equity."""
    quote = compute_hedge_quote(
        entry_price_usd=entry_price_usd,
        mark_price_usd=mark_price_usd,
        perp_collateral_usd=perp_collateral_usd,
        leverage_x=leverage_x,
        hedge_usdc=hedge_usdc,
        is_long_perp=is_long_perp,
        world_human_verified=world_human_verified,
        tau_hours=tau_hours,
        liquidity_l_usd=liquidity_l_usd,
        trigger_drop_pct=trigger_drop_pct,
    )
    notional = perp_collateral_usd * leverage_x
    maint_margin = perp_collateral_usd * 0.10
    shocks = list(range(-20, 22, 2))
    points = []

    for pct in shocks:
        price = entry_price_usd * (1.0 + pct / 100.0)
        move = (pct / 100.0) if is_long_perp else (-pct / 100.0)
        pnl = notional * move
        unshielded_equity = max(0.0, perp_collateral_usd + pnl)
        unshielded_liquidated = (perp_collateral_usd + pnl) <= maint_margin

        adverse_pct = -pct if is_long_perp else pct
        triggered = adverse_pct >= trigger_drop_pct
        shield_payout = quote["max_payout_usd"] if triggered else 0.0
        shielded_raw = (perp_collateral_usd + pnl) - hedge_usdc + shield_payout
        shielded_equity = max(0.0, shielded_raw)
        shielded_liquidated = shielded_raw <= maint_margin

        points.append(
            {
                "shock_pct": pct,
                "spot_price_usd": round(price, 2),
                "unshielded_equity_usd": round(unshielded_equity, 2),
                "shielded_equity_usd": round(shielded_equity, 2),
                "shield_triggered": triggered,
                "shield_payout_usd": round(shield_payout, 2),
                "unshielded_liquidated": unshielded_liquidated,
                "shielded_liquidated": shielded_liquidated,
            }
        )

    return {"quote": quote, "curve": points}


def anchor_discriminator(ix_name: str) -> bytes:
    """Standard Anchor 8-byte global instruction discriminator."""
    return hashlib.sha256(f"global:{ix_name}".encode("utf-8")).digest()[:8]


def encode_initialize_market_data(
    market_id: int,
    title: str,
    entry_price_usd: float,
    liquidity_l_usd: float,
    trigger_drop_pct: float,
    expiry_ts: int | None = None,
    max_staleness_sec: int = 86_400,
    seed_vault_lamports: int = 20_000_000,
) -> dict[str, Any]:
    """Serialize Anchor Borsh bytes for `initialize_shield_market`."""
    disc = anchor_discriminator("initialize_shield_market")
    title_bytes = title[:64].encode("utf-8")
    entry_e6 = max(1, int(round(entry_price_usd * SCALE)))
    liq_e6 = max(100_000, int(round(liquidity_l_usd * SCALE)))
    exp = int(expiry_ts or (time.time() + 86_400))
    trigger_bps = max(0, min(5000, int(round(trigger_drop_pct * 100))))

    payload = (
        disc
        + struct.pack("<Q", market_id)
        + struct.pack("<I", len(title_bytes))
        + title_bytes
        + struct.pack("<Q", entry_e6)
        + struct.pack("<Q", liq_e6)
        + struct.pack("<q", exp)
        + struct.pack("<q", max_staleness_sec)
        + struct.pack("<H", trigger_bps)
        + struct.pack("<Q", seed_vault_lamports)
    )
    return {
        "instruction": "initialize_shield_market",
        "discriminator_hex": disc.hex(),
        "data_base64": base64.b64encode(payload).decode("ascii"),
        "data_hex": payload.hex(),
        "args": {
            "market_id": market_id,
            "title": title[:64],
            "entry_price_e6": entry_e6,
            "liquidity_l_e6": liq_e6,
            "expiry_ts": exp,
            "max_staleness_sec": max_staleness_sec,
            "trigger_drop_bps": trigger_bps,
            "seed_vault_lamports": seed_vault_lamports,
        },
    }


def encode_hedge_instruction_data(
    hedge_id: int,
    perp_collateral_usd: float,
    leverage_x: int,
    hedge_usdc: float,
    is_long_perp: bool,
    world_human_verified: bool,
    world_nullifier_hex: str,
) -> dict[str, Any]:
    """Serialize Anchor Borsh instruction bytes for `hedge_perp_position`."""
    disc = anchor_discriminator("hedge_perp_position")
    perp_e6 = max(1, int(round(perp_collateral_usd * SCALE)))
    hedge_e6 = max(1, int(round(hedge_usdc * SCALE)))
    lev = max(1, min(100, int(leverage_x)))
    raw_null = bytes.fromhex(world_nullifier_hex.replace("0x", "").ljust(64, "0")[:64])

    payload = (
        disc
        + struct.pack("<Q", hedge_id)
        + struct.pack("<Q", perp_e6)
        + struct.pack("<B", lev)
        + struct.pack("<Q", hedge_e6)
        + struct.pack("<?", bool(is_long_perp))
        + struct.pack("<?", bool(world_human_verified))
        + raw_null
    )
    return {
        "instruction": "hedge_perp_position",
        "discriminator_hex": disc.hex(),
        "data_base64": base64.b64encode(payload).decode("ascii"),
        "data_hex": payload.hex(),
        "stake_lamports": max(100_000, hedge_e6 // 10),
        "args": {
            "hedge_id": hedge_id,
            "perp_collateral_e6": perp_e6,
            "leverage_x": lev,
            "hedge_usdc_e6": hedge_e6,
            "is_long_perp": bool(is_long_perp),
            "world_human_verified": bool(world_human_verified),
            "world_nullifier_hex": raw_null.hex(),
        },
        "pda_seeds": {
            "market": ["market", "<authority_pubkey>", "u64_le(market_id)"],
            "vault": ["vault", "<market_pda>"],
            "receipt": [
                "hedge",
                "<market_pda>",
                "<trader_pubkey>",
                f"u64_le({hedge_id})",
            ],
        },
    }
