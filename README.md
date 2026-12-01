# ShieldPerp

**One-Click Event Hedging for Solana Perp Traders powered by PredictSpark's `pm-AMM`**

Built fresh for the **Solana Perps & Prediction Markets Hackathon** (closes Dec 8, 2026 at 4:00 PM ET).

---

## Why This Exists (One Crisp Wedge)

Leveraged Perp traders (e.g., `SOL-PERP 10x–20x` on Phoenix) routinely get wicked out by sudden binary macro events—FOMC prints, CPI surprises, or ETF headlines—even when their medium-term thesis is right. Hedging via illiquid short-dated options requires steep spreads and complex greeks.

**ShieldPerp** collapses binary crash protection into **one button**:
1. Pick or connect your Perp position (`SOL`, `BTC`, `ETH`, Long or Short, 1x–50x).
2. ShieldPerp prices an inverse outcome share using **PredictSpark's dynamic `pm-AMM` invariant** $\Phi((y - x) / (L\sqrt{T - t}))$ inside an Anchor Solana program (`i128` fixed-point SBF math—zero floating-point drift).
3. See the exact **"Without Shield vs With pm-AMM Shield"** liquidation price difference and lock your hedge in **one Solflare / Phantom transaction**.

---

## System Architecture

```mermaid
flowchart LR
    U["Perp Trader (Solflare / Phantom)"] -->|"1-Click Hedge Request"| UI["ShieldPerp Terminal (Titanium UI)"]
    W["World ID Proof-of-Personhood"] -->|"0 bps Fee Tier + Nullifier"| UI
    PH["Pyth Hermes v2 Oracle"] -->|"Live SOL/BTC/ETH Mark + Staleness Guard"| API["FastAPI pm-AMM & TX Builder"]
    UI --> API
    API -->|"Borsh Discriminator + Quote Curve"| UI
    UI -->|"Sign & Send via OrbitFlare / Devnet RPC"| SC["Anchor Program: shield_perp"]
    SC -->|"PDA: [market, authority, id]"| M["ShieldMarket State (L * sqrt(tau))"]
    SC -->|"PDA: [hedge, market, trader, id]"| R["PerpHedgeReceipt PDA"]
```

---

## Alignment with Hackathon Sponsors & Judges

| Track / Partner | How ShieldPerp Integrates It |
| --- | --- |
| **PredictSpark (`pm-AMM` Bounty)** | Implements fixed-point `i128` Gaussian CDF `pm-AMM` math (`programs/shield_perp/src/pm_amm_math.rs`) scaling invariant depth dynamically as $L\sqrt{T - t}$ to minimize LVR bleed toward expiry. |
| **Phoenix (Perps)** | Protects leveraged orderbook perp exposure against binary event wicks with explicit **Unshielded Liq Price vs Shielded Liq Price** visual comparison. |
| **Solflare (Wallets & UX)** | Everyday-trader 1-click flow with clear payout preview, PDA receipts, and direct Solflare/Phantom browser signing. |
| **World (World ID)** | Built-in **Verified Human** badge (`world_human_verified` + 32-byte `world_nullifier_hash` stored on-chain) granting **`0 bps` protocol fee** vs **`30 bps` standard** to deter wash-trading & sybil farming. |
| **OrbitFlare (Free RPC)** | Configurable `ORBITFLARE_RPC_URL` in backend (`backend/main.py`) and live RPC override directly inside the terminal UI. |

---

## Why Solana Is Required

Coordinating leveraged perpetuals alongside short-window `pm-AMM` binary shields requires:
- **~400ms slot finality** so protective `pm-AMM` fills lock before an orderbook wick reaches the perp liquidation threshold.
- **Sub-cent execution fees (<\$0.001)** so everyday retail traders hedging \$1,000 positions with \$25–\$50 shields do not lose 20–40% of their hedge premium to gas fees.

---

## Project Structure

- `programs/shield_perp/src/lib.rs` — Anchor 0.30.1 program (`initialize_shield_market`, `update_oracle_mark`, `hedge_perp_position`, `resolve_market`, `claim_shield_payout`) with separate authority/trader checks and Pyth staleness guard (`max_staleness_sec`).
- `programs/shield_perp/src/pm_amm_math.rs` — Fixed-point `i128` Gaussian PDF/CDF & `quote_pm_shares_out` + Rust unit tests.
- `tests/shield_perp.ts` — Anchor TypeScript integration test suite.
- `backend/` — FastAPI server (`main.py`, `pm_amm.py`, `pyth_feed.py`) serving live Pyth Hermes feeds, crash-curve simulations, World ID nullifier endpoint, and Borsh instruction payloads.
- `frontend/index.html` — Sculpted Gunmetal Titanium 1-click hedging cockpit.
- `tests/test_shield_perp_api.py` — Pytest suite validating fixed-point parity, World ID fee waiver, crash curve, and API routes.

---

## Local Quickstart & Verification

```powershell
pip install -r requirements.txt
python scripts/verify_pm_amm_math.py
pytest -v
uvicorn backend.main:app --host 127.0.0.1 --port 8010
```

Open `http://127.0.0.1:8010` in your browser.

---

## Deploy the Anchor Program to Devnet via Solana Playground (5 Minutes)

Because hackathon guidelines recommend **Solana Playground** for rapid browser builds without local Rust/Anchor toolchain friction:

1. Open [https://playground.solana.com/](https://playground.solana.com/) and create a new **Anchor (Rust)** workspace.
2. Copy `programs/shield_perp/src/pm_amm_math.rs` and `programs/shield_perp/src/lib.rs` into the Playground `src/` folder.
3. Click **Build** — Playground automatically replaces `declare_id!(...)` with your new Devnet Program Keypair.
4. Ensure your Playground wallet has Devnet SOL (`solana airdrop 2` in Playground terminal) and click **Deploy** to Devnet.
5. Copy the deployed Program ID and set `SHIELD_PERP_PROGRAM_ID=<your_devnet_program_id>` (and optional `ORBITFLARE_RPC_URL`) in Render environment variables.
6. Run `tests/shield_perp.ts` directly inside Playground's **Test** tab to capture your live **Solana Explorer Devnet transaction link** for submission!
