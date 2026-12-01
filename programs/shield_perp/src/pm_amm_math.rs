/// Fixed-point Paradigm pm-AMM (Prediction Market AMM) Math Engine
/// All values scaled by SCALE = 1_000_000 (1e6) for deterministic SBF execution
/// without floating-point non-determinism.

pub const SCALE: i128 = 1_000_000;
const SQRT_2PI_INV_E6: i128 = 398_942; // 1 / sqrt(2 * pi) ~= 0.398942

/// Integer square root via Newton-Raphson for deterministic fixed-point sqrt(T - t)
pub fn isqrt(n: i128) -> i128 {
    if n <= 0 {
        return 0;
    }
    let mut x = n;
    let mut y = (x + 1) / 2;
    while y < x {
        x = y;
        y = (x + n / x) / 2;
    }
    x
}

/// Deterministic rational approximation of standard normal PDF phi(z) = exp(-z^2 / 2) / sqrt(2*pi)
/// Input z_e6 is scaled by 1e6; returns value scaled by 1e6.
pub fn normal_pdf_e6(z_e6: i128) -> i128 {
    let abs_z = z_e6.abs();
    if abs_z >= 5_000_000 {
        return 1;
    }
    // Taylor/rational approximation for exp(-u) where u = z^2 / 2 (scaled 1e6):
    // exp(-u) ~= 1 / (1 + u + u^2/2 + u^3/6 + u^4/24)
    let z2_e6 = (abs_z * abs_z) / SCALE; // z^2 * 1e6
    let u = z2_e6 / 2; // u = z^2 / 2 scaled 1e6
    let u2 = (u * u) / SCALE;
    let u3 = (u2 * u) / SCALE;
    let u4 = (u3 * u) / SCALE;

    let denom = SCALE + u + (u2 / 2) + (u3 / 6) + (u4 / 24);
    let exp_neg_u = (SCALE * SCALE) / denom.max(1);
    (SQRT_2PI_INV_E6 * exp_neg_u) / SCALE
}

/// Deterministic Abramowitz & Stegun approximation of standard normal CDF Phi(z)
/// Input z_e6 scaled by 1e6; output probability in [0, 1_000_000].
pub fn normal_cdf_e6(z_e6: i128) -> i128 {
    if z_e6 <= -5_000_000 {
        return 0;
    }
    if z_e6 >= 5_000_000 {
        return SCALE;
    }
    let sign = if z_e6 < 0 { -1 } else { 1 };
    let x = z_e6.abs(); // scaled 1e6

    // A&S 7.1.26 constants scaled by 1e6
    let p: i128 = 231_641; // 0.2316419
    let t = (SCALE * SCALE) / (SCALE + (p * x) / SCALE);
    let t2 = (t * t) / SCALE;
    let t3 = (t2 * t) / SCALE;
    let t4 = (t3 * t) / SCALE;
    let t5 = (t4 * t) / SCALE;

    let b1: i128 = 319_381;
    let b2: i128 = -356_564;
    let b3: i128 = 1_781_478;
    let b4: i128 = -1_821_256;
    let b5: i128 = 1_330_274;

    let poly = (b1 * t + b2 * t2 + b3 * t3 + b4 * t4 + b5 * t5) / SCALE;
    let pdf = normal_pdf_e6(x);
    let tail = (pdf * poly) / SCALE;

    let cdf_pos = (SCALE - tail).clamp(0, SCALE);
    if sign >= 0 {
        cdf_pos
    } else {
        SCALE - cdf_pos
    }
}

/// Computes initial YES reserve skew `x_yes_e6` for an out-of-the-money tail crash trigger.
/// `trigger_drop_bps = 0` starts at 50/50; `800` (8% shock) initializes near ~18.9% implied tail prob.
pub fn initial_tail_skew_e6(liquidity_l_e6: i128, trigger_drop_bps: u16) -> i128 {
    let bps = (trigger_drop_bps as i128).clamp(0, 5000);
    (liquidity_l_e6.max(100_000) * bps * 11) / 10_000
}

/// Computes pm-AMM implied probability P(event) = Phi((y - x) / (L * sqrt(tau)))
/// where tau_e6 is normalized time remaining in (0, 1_000_000].
pub fn pm_amm_implied_prob_e6(x_yes: i128, y_no: i128, liquidity_l: i128, tau_e6: i128) -> i128 {
    let sqrt_tau_e3 = isqrt(tau_e6.max(10_000)); // sqrt(1e6) = 1000 (1e3)
    let l_eff = ((liquidity_l.max(100_000)) * sqrt_tau_e3) / 1000;
    let z_e6 = ((y_no - x_yes) * SCALE) / l_eff.max(1);
    normal_cdf_e6(z_e6).clamp(20_000, 980_000)
}

/// Quotes shares out for a pm-AMM outcome buy using dynamic L * sqrt(tau) invariant step.
/// Incorporates midpoint probability + slippage impact across invariant slope.
pub fn quote_pm_shares_out(
    x_yes: i128,
    y_no: i128,
    liquidity_l: i128,
    tau_e6: i128,
    collateral_in_e6: i128,
    buy_yes: bool,
) -> (i128, i128) {
    let p_yes = pm_amm_implied_prob_e6(x_yes, y_no, liquidity_l, tau_e6);
    let p_target = if buy_yes { p_yes } else { SCALE - p_yes };

    // Mid-execution invariant slippage adjustment proportional to collateral / (L * sqrt(tau))
    let sqrt_tau_e3 = isqrt(tau_e6.max(10_000));
    let l_eff = ((liquidity_l.max(100_000)) * sqrt_tau_e3) / 1000;
    let impact_e6 = (collateral_in_e6 * SCALE) / (2 * l_eff.max(1));
    let avg_price_e6 = (p_target + impact_e6).clamp(30_000, 980_000);

    let shares_out_e6 = (collateral_in_e6 * SCALE) / avg_price_e6;
    (shares_out_e6, avg_price_e6)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_normal_cdf_symmetry() {
        let p_zero = normal_cdf_e6(0);
        assert!((p_zero - 500_000).abs() <= 5_000, "CDF(0)={}", p_zero);

        let p_pos = normal_cdf_e6(1_000_000); // +1 sigma ~ 0.8413
        let p_neg = normal_cdf_e6(-1_000_000); // -1 sigma ~ 0.1587
        assert!((p_pos - 841_345).abs() <= 10_000, "CDF(+1)={}", p_pos);
        assert!((p_pos + p_neg - 1_000_000).abs() <= 2_000);
    }

    #[test]
    fn test_pm_amm_time_decay_scaling() {
        // When y_no > x_yes (YES inventory skew), L * sqrt(tau) shrinks as tau decreases,
        // sharpening implied probability toward certainty.
        let p_far = pm_amm_implied_prob_e6(0, 5_000_000_000, 10_000_000_000, 1_000_000);
        let p_near = pm_amm_implied_prob_e6(0, 5_000_000_000, 10_000_000_000, 160_000);
        assert!(p_far > 500_000);
        assert!(p_near > p_far);
    }

    #[test]
    fn test_quote_pm_shares_out_respects_slippage_and_bounds() {
        let (shares_small, avg_small) = quote_pm_shares_out(
            0,
            0,
            10_000_000_000,
            1_000_000,
            50_000_000,
            true,
        );
        let (shares_large, avg_large) = quote_pm_shares_out(
            0,
            0,
            10_000_000_000,
            1_000_000,
            500_000_000,
            true,
        );
        assert!(shares_small > 50_000_000);
        assert!(avg_large > avg_small);
        assert!(avg_large <= 980_000);
        assert!(shares_large > shares_small);
    }

    #[test]
    fn test_tail_skew_calibration_gives_realistic_crash_odds() {
        let x_tail = initial_tail_skew_e6(10_000_000_000, 800);
        let p_tail = pm_amm_implied_prob_e6(x_tail, 0, 10_000_000_000, 1_000_000);
        assert!(p_tail > 150_000 && p_tail < 240_000, "p_tail={}", p_tail);
        let (shares, _) = quote_pm_shares_out(
            x_tail,
            0,
            10_000_000_000,
            1_000_000,
            50_000_000,
            true,
        );
        // $50 shield on an ~19% tail event should yield >220 shares (~4.4x+ protection)
        assert!(shares > 220_000_000, "shares={}", shares);
    }
}
