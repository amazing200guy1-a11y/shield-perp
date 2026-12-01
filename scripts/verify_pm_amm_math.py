"""Fixed-point pm-AMM parity suite mirroring programs/shield_perp/src/pm_amm_math.rs."""

SCALE = 1_000_000
SQRT_2PI_INV_E6 = 398_942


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
    bps = max(0, min(5000, int(trigger_drop_bps)))
    return (max(100_000, liquidity_l_e6) * bps * 11) // 10_000


def pm_amm_implied_prob_e6(x_yes: int, y_no: int, liquidity_l: int, tau_e6: int) -> int:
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
    p_yes = pm_amm_implied_prob_e6(x_yes, y_no, liquidity_l, tau_e6)
    p_target = p_yes if buy_yes else (SCALE - p_yes)
    sqrt_tau_e3 = isqrt(max(10_000, tau_e6))
    l_eff = max(1, (max(100_000, liquidity_l) * sqrt_tau_e3) // 1000)
    impact_e6 = (collateral_in_e6 * SCALE) // (2 * l_eff)
    avg_price_e6 = max(30_000, min(980_000, p_target + impact_e6))
    shares_out_e6 = (collateral_in_e6 * SCALE) // avg_price_e6
    return shares_out_e6, avg_price_e6


def run_parity_checks() -> None:
    # 50/50 check
    shares_50, avg_50 = quote_pm_shares_out(0, 0, 10_000_000_000, 1_000_000, 50_000_000, True)
    assert shares_50 > 50_000_000 and 500_000 <= avg_50 <= 510_000

    # Tail-strike calibration check (8% crash trigger -> ~18.9% implied prob -> >250 shares on $50)
    x_tail = initial_tail_skew_e6(10_000_000_000, 800)
    p_tail = pm_amm_implied_prob_e6(x_tail, 0, 10_000_000_000, 1_000_000)
    assert 150_000 < p_tail < 240_000
    shares_tail, avg_tail = quote_pm_shares_out(
        x_tail, 0, 10_000_000_000, 1_000_000, 50_000_000, True
    )
    assert shares_tail > 220_000_000

    # Time-decay invariant: L * sqrt(tau) contracts toward expiry -> skewed pool sharpens toward certainty
    p_far = pm_amm_implied_prob_e6(0, 5_000_000_000, 10_000_000_000, 1_000_000)
    p_near = pm_amm_implied_prob_e6(0, 5_000_000_000, 10_000_000_000, 160_000)
    assert p_near > p_far > 500_000

    # Symmetry check on CDF
    assert abs(normal_cdf_e6(0) - 500_000) <= 5_000
    assert abs(normal_cdf_e6(1_000_000) + normal_cdf_e6(-1_000_000) - 1_000_000) <= 2_000

    print(
        f"pm-AMM Tail Quote Test (-8% shock): $50 hedge -> {shares_tail / SCALE:.2f} shares @ ${avg_tail / SCALE:.4f} (P={p_tail / 10_000:.2f}%)"
    )
    print(
        f"pm-AMM Time Decay Test: skewed prob @ tau=1.0: {p_far / 10_000:.2f}% -> @ tau=0.16: {p_near / 10_000:.2f}%"
    )


if __name__ == "__main__":
    run_parity_checks()
