# ShieldPerp

> **Stop getting wicked out right before your trade plays out.**
>
> **One-click crash & squeeze insurance for Solana Perp traders** — built on PredictSpark's `pm-AMM`, designed for Phoenix orderbook traders, signed in one tap with Solflare, and zero-fee for Verified Humans via World ID.

---

## The Everyday Trader Problem

You open a **$1,000, 10x Long on SOL** at `$200`. You know where SOL is heading this week—but **FOMC or CPI drops today**, and a sudden `-9%` 15-minute flash wick wipes out your entire position right before SOL rebounds to `$215`.

Trying to hedge that short window with crypto options is painful: wide spreads, illiquid strikes, confusing Greeks, and manual rollovers.

## The Solution: 1-Click Event Protection

**ShieldPerp turns complex hedging into one button: *"Hedge My Perp."***

Here is what happens in **3 seconds**:
1. **Pick Your Position:** Select `SOL 10x Long` (or enter your collateral, leverage, and direction).
2. **See the Clear Difference:** Instantly compare **Without Shield** (liquidated at `-9.0%` = `$182.00`) vs. **With Shield** (your `$50` tail-strike protection pays out **`$260.50` (`5.21x`)** on an `-8%` flash drop, lowering your safe liquidation down to **`$177.79`**).
3. **Click Once to Lock:** Connect **Solflare** (or Phantom), click **"Hedge My Perp"**, and approve a single Devnet transaction with real SOL vault escrow.

No Greeks. No PhD required. Just your normal Perp trade—with a safety net when volatility hits.

---

## Why Judges & Traders Care

- **PredictSpark (`pm-AMM` Bounty):** Under the hood, your shield price isn't guessed—it's priced fairly by PredictSpark's time-aware prediction curve ($L\sqrt{T - t}$), which keeps spreads tight before a big news event without punishing liquidity providers as expiry approaches.
- **Phoenix (Orderbook Perps):** Built specifically for active Solana perp traders who want simple, fast downside insurance around macro catalysts without leaving the Solana ecosystem.
- **Solflare (Everyday Wallet UX):** A single clean transaction preview showing **exactly how much crash payout you get** and **your new safe liquidation price** before you hit Approve.
- **World (Verified Human Perk):** Bots and wash traders pay standard **`0.30%` (30 bps)** fees. Real humans verified via **World ID** unlock **`0%` protocol fees**—stored directly on-chain so sybil farms can't drain incentives.
- **OrbitFlare + Pyth Hermes:** Live Pyth price feeds with built-in staleness safety checks and one-click support for **OrbitFlare Free RPC** on Devnet.

---

## How It Works (Simple Flow)

```mermaid
flowchart LR
    A["1. Connect Solflare<br/>+ Optional World ID (0% Fee)"] --> B["2. Choose Perp Size<br/>& Protection Window"]
    B --> C["3. Compare Safe Price<br/>Without Shield vs With Shield"]
    C --> D["4. Click Hedge My Perp<br/>(1 Solana Transaction)"]
    D --> E["5. Flash Crash Hits?<br/>pm-AMM Payout Saves Your Margin"]
```

---

## Why Solana Makes This Possible

Small traders shouldn't pay `$15` in gas just to buy a `$50` crash shield.
- **Sub-cent fees (<`$0.001`):** A `$25`–`$100` hedge stays economical for everyday retail traders.
- **~400ms slot finality:** Your protection locks atomically alongside volatile orderbook moves instead of getting stuck in a mempool while you get liquidated.

---

## For Technical Reviewers: Inside the Code

Every critical formula and check runs cleanly across Rust (`Anchor 0.30.1`), Python (`FastAPI`), and browser JS:

- **On-Chain Smart Contract ([programs/shield_perp/src/lib.rs](programs/shield_perp/src/lib.rs)):**
  - `initialize_shield_market`, `update_oracle_mark` (Pyth-Hermes staleness guard), `hedge_perp_position`, `resolve_market`, `claim_shield_payout`.
  - Clean security separation: only market authority resolves outcomes (`has_one = authority`), only receipt owners claim (`has_one = trader`), and unique `hedge_id` PDA seeds allow multiple shields per wallet safely.
- **Deterministic Fixed-Point `pm-AMM` ([programs/shield_perp/src/pm_amm_math.rs](programs/shield_perp/src/pm_amm_math.rs)):**
  - Uses `i128` fixed-point math (`SCALE = 1_000_000`) for Gaussian CDF $\Phi((y - x)/(L\sqrt{\tau}))$—zero floating-point drift on Solana SBF.
- **Verified Backend & Cockpit ([backend/](backend/), [frontend/index.html](frontend/index.html)):**
  - Exact Python/Rust math parity (`scripts/verify_pm_amm_math.py`), live Pyth Hermes v2 oracle polling with graceful offline fallback, interactive crash-survival chart across `-20%` to `+20%`, and Anchor Borsh payload builder.

---

## Quickstart & Verification (Local)

```powershell
pip install -r requirements.txt
python scripts/verify_pm_amm_math.py
python -m pytest -v
uvicorn backend.main:app --host 127.0.0.1 --port 8010
```

Open `http://127.0.0.1:8010` in your browser.

---

## 5-Minute Devnet Deployment (Solana Playground)

1. Open [https://playground.solana.com/](https://playground.solana.com/) and create an **Anchor (Rust)** project.
2. Paste `programs/shield_perp/src/pm_amm_math.rs` and `programs/shield_perp/src/lib.rs` into `src/`.
3. Click **Build**, ensure Devnet SOL (`solana airdrop 2`), and click **Deploy**.
4. Run `tests/shield_perp.ts` in Playground's **Test** tab to verify live transactions on Solana Explorer.
5. Set `SHIELD_PERP_PROGRAM_ID` (and optional `ORBITFLARE_RPC_URL`) on Render to point the live web app directly at your deployed Devnet program.
