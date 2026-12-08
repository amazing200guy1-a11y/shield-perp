# ShieldPerp

> **One-click crash insurance for Solana Perp traders.**
>
> Stay in your leveraged trade through sudden flash crashes—without getting wicked out by a stop-loss at the bottom.

- **Live Demo:** https://shield-perp.onrender.com
- **Live Devnet Program ID:** `Fg1fKEPgxMy3J4FKJ3m7NjHRbeuBY3JhUtxadZoWbiee` ([Solana Explorer](https://explorer.solana.com/address/Fg1fKEPgxMy3J4FKJ3m7NjHRbeuBY3JhUtxadZoWbiee?cluster=devnet))
- **Deployment TX:** [`oiD2vj9w...88zCQ`](https://explorer.solana.com/tx/oiD2vj9wgKYaRsJiTjuw2D8WCvieGt9qoP8WtMiKkUTpAmu8a1pvh8fWWta8mfyE1kdWGdJ1fBar5fAWMp88zCQ?cluster=devnet)
- **Built For:** Solana Perps & Prediction Markets Hackathon (Main Track + PredictSpark `pm-AMM` Bounty)

---

## The Problem (In 10 Seconds)

Every Solana Perp trader knows this nightmare:
You open a **$1,000, 10x Long on SOL** at `$200`. You’re right about where SOL is going this week—but right before US economic news (FOMC / CPI), a **10-minute `-9%` flash drop** hits, liquidates your entire `$1,000`, and *then* SOL bounces right back to `$215` without you.

* **Stop-losses** don't save you—they kick you out at the bottom for a guaranteed loss.
* **Options** don't save you—they're too complicated, illiquid on Solana pairs, and full of confusing Greeks.

---

## What ShieldPerp Does (In 1 Click)

**ShieldPerp is "flight-delay insurance" for leverage.**

1. **Connect Solflare** and pick your Perp size (e.g., `SOL 10x Long`, `$1,000` margin).
2. **See the Before & After Instantly:**
   - **Without Shield:** Wiped out at **`$182.00`** (`-9.0%`).
   - **With a `$50` Shield:** If an `-8%` crash hits (`$184.00`), your Shield pays **`$260.50`** cash (`5.21x`), lowering your safe liquidation to **`$177.79`** so your trade survives the wick.
3. **Click Once (`"Hedge My Perp"`):** Lock your protection in a single Solana transaction—no closing your Perp, no Greeks, no hassle.

---

## Why Each Judge & Partner Fits Naturally

* **PredictSpark (`pm-AMM`):** Prices fair, time-aware crash protection (`4h` to `24h` windows) on-chain without needing an options orderbook.
* **Phoenix:** Built directly around protecting leveraged orderbook Perp traders before macro volatility.
* **Solflare:** Everyday trader-first UX—shows exact safe prices before you approve a single Devnet escrow transaction.
* **World (World ID):** Verified Humans unlock a **`0%` (`0 bps`) protocol fee** tier (stored via nullifier on-chain), while bots/unverified wallets pay `0.30%` (`30 bps`) to stop sybil farming.
* **OrbitFlare + Pyth:** Live Pyth price feeds with staleness protection + instant OrbitFlare Free RPC support.

---

## Why It Needs Solana

Buying a `$25–$50` crash shield for a 4-hour macro window only works when transaction fees are under **`$0.001`** and finality takes **`~400ms`**. On slow, high-fee chains, gas fees eat the entire protection budget.

---

## Key Design Notes

- **Protects Through Flash Wicks (`Price drops → Shield triggers → Payout buffers margin → Perp survives the bounce`):** Unlike a stop-loss that sells you out at the bottom, ShieldPerp keeps your leveraged Perp open and injects a fixed payout when spot hits your drop threshold to replenish your margin buffer.
- **Vault-Capped LP Safety:** Each shield pool locks collateral inside its own isolated Vault PDA (strictly capped solvency), adjusts tail odds automatically (`initial_tail_skew_e6`), and uses `30 bps` fees (`0 bps` for World ID verified humans) to compensate LPs.
- **Fast Touch Triggers + v2 Roadmap:** Built on Gaussian `pm-AMM` pricing (`L * sqrt(T - t)`) with Pyth staleness checks; v2 expands into full intra-block touch settlement and mainnet liquidity.

---

## Architecture & On-Chain Flow

```mermaid
flowchart LR
    A["1. Connect Solflare<br/>+ Optional World ID (0% Fee)"] --> B["2. Pick Perp Size<br/>& Protection Window"]
    B --> C["3. Compare Safe Price<br/>Without vs With Shield"]
    C --> D["4. Click Hedge My Perp<br/>(Atomic Solana TX + Vault Escrow)"]
    D --> E["5. Crash Hits?<br/>Vault Pays Shield Receipt Automatically"]
```

---

## For Technical Reviewers: Code & Verification

* [programs/shield_perp/src/lib.rs](programs/shield_perp/src/lib.rs) — Anchor `0.30.1` program (`initialize_shield_market`, `update_oracle_mark`, `hedge_perp_position`, `resolve_market`, `claim_shield_payout`) with separate `authority`/`trader` permissions, Pyth staleness guard (`max_staleness_sec`), and real SOL `vault` PDA escrow.
* [programs/shield_perp/src/pm_amm_math.rs](programs/shield_perp/src/pm_amm_math.rs) — Deterministic `i128` fixed-point `pm-AMM` Gaussian CDF (`L * sqrt(tau)`) + tail-strike calibration (`initial_tail_skew_e6`) and Rust unit tests.
* [backend/](backend/) & [frontend/index.html](frontend/index.html) — FastAPI quote/simulation server, Pyth Hermes oracle fetcher, Anchor Borsh transaction builder, and Sculpted Gunmetal Titanium UI.
* [tests/test_shield_perp_api.py](tests/test_shield_perp_api.py) & [tests/shield_perp.ts](tests/shield_perp.ts) — Fixed-point parity tests, crash survival tests, World ID 0 bps tests, and Anchor integration tests.

### Run & Test Locally

```powershell
pip install -r requirements.txt
python scripts/verify_pm_amm_math.py
python -m pytest -v
uvicorn backend.main:app --host 127.0.0.1 --port 8010
```

### Deploy the Anchor Program to Devnet (5 Mins on Solana Playground)

1. Open [https://playground.solana.com/](https://playground.solana.com/) and create an **Anchor (Rust)** project.
2. Replace `src/pm_amm_math.rs` and `src/lib.rs` with our two files from `programs/shield_perp/src/`.
3. Click **Build**, ensure Devnet SOL (`solana airdrop 2`), and click **Deploy**.
4. Run `tests/shield_perp.ts` in the Playground **Test** tab and paste your deployed **Program ID** into **Advanced** on https://shield-perp.onrender.com (or set `SHIELD_PERP_PROGRAM_ID` on Render).
