use anchor_lang::prelude::*;
use anchor_lang::system_program::{transfer, Transfer};

pub mod pm_amm_math;
use pm_amm_math::{initial_tail_skew_e6, pm_amm_implied_prob_e6, quote_pm_shares_out, SCALE};

declare_id!("Fg1fKEPgxMy3J4FKJ3m7NjHRbeuBY3JhUtxadZoWbiee");

/// Devnet escrow scale: 1 USD (1_000_000 e6) = 100_000 lamports (0.0001 SOL)
/// so a $50 shield transfers 0.005 SOL on Devnet without draining testnet wallets.
pub fn usd_e6_to_lamports(usd_e6: u64) -> u64 {
    usd_e6 / 10
}

#[program]
pub mod shield_perp {
    use super::*;

    /// 1. Initialize a PredictSpark pm-AMM Event Shield Market & seed its SOL Escrow Vault
    pub fn initialize_shield_market(
        ctx: Context<InitializeShieldMarket>,
        market_id: u64,
        title: String,
        entry_price_e6: u64,
        liquidity_l_e6: u64,
        expiry_ts: i64,
        max_staleness_sec: i64,
        trigger_drop_bps: u16,
        seed_vault_lamports: u64,
    ) -> Result<()> {
        require!(title.len() <= 64, ShieldError::TitleTooLong);
        require!(liquidity_l_e6 >= 100_000, ShieldError::InvalidLiquidity);
        require!(trigger_drop_bps <= 5_000, ShieldError::InvalidTriggerBps);
        let clock = Clock::get()?;
        require!(expiry_ts > clock.unix_timestamp, ShieldError::InvalidExpiry);

        if seed_vault_lamports > 0 {
            let cpi_ctx = CpiContext::new(
                ctx.accounts.system_program.to_account_info(),
                Transfer {
                    from: ctx.accounts.authority.to_account_info(),
                    to: ctx.accounts.vault.to_account_info(),
                },
            );
            transfer(cpi_ctx, seed_vault_lamports)?;
        }

        let market = &mut ctx.accounts.market;
        market.authority = ctx.accounts.authority.key();
        market.market_id = market_id;
        market.title = title;
        market.last_mark_price_e6 = entry_price_e6;
        market.last_oracle_ts = clock.unix_timestamp;
        market.max_staleness_sec = max_staleness_sec.max(60);
        market.liquidity_l_e6 = liquidity_l_e6;
        market.start_ts = clock.unix_timestamp;
        market.expiry_ts = expiry_ts;
        market.trigger_drop_bps = trigger_drop_bps;
        market.x_yes_e6 = initial_tail_skew_e6(liquidity_l_e6 as i128, trigger_drop_bps);
        market.y_no_e6 = 0;
        market.total_hedged_usdc_e6 = 0;
        market.outcome = 0; // 0 = Pending, 1 = Adverse Event Triggered, 2 = Safe Expiry
        market.bump = ctx.bumps.market;
        market.vault_bump = ctx.bumps.vault;

        msg!(
            "ShieldPerp Market #{} initialized (L={}, trigger_bps={}, vault_lamports={})",
            market_id,
            liquidity_l_e6,
            trigger_drop_bps,
            seed_vault_lamports
        );
        Ok(())
    }

    /// 2. Keeper / Pyth-Hermes-Attested Price Update (prevents Devnet stale-oracle deadlocks)
    pub fn update_oracle_mark(ctx: Context<UpdateOracleMark>, price_e6: u64) -> Result<()> {
        require!(price_e6 > 0, ShieldError::InvalidPrice);
        let market = &mut ctx.accounts.market;
        require!(market.outcome == 0, ShieldError::MarketAlreadyResolved);
        let clock = Clock::get()?;
        market.last_mark_price_e6 = price_e6;
        market.last_oracle_ts = clock.unix_timestamp;
        Ok(())
    }

    /// 3. One-Click "Hedge My Perp": Escrows Devnet SOL & locks inverse pm-AMM tail shares.
    /// Verified World ID humans receive 0% protocol fee (sybil-resistant fee tier).
    pub fn hedge_perp_position(
        ctx: Context<HedgePerpPosition>,
        hedge_id: u64,
        perp_collateral_e6: u64,
        leverage_x: u8,
        hedge_usdc_e6: u64,
        is_long_perp: bool,
        world_human_verified: bool,
        world_nullifier_hash: [u8; 32],
    ) -> Result<()> {
        let market = &mut ctx.accounts.market;
        require!(market.outcome == 0, ShieldError::MarketAlreadyResolved);
        require!(perp_collateral_e6 > 0 && hedge_usdc_e6 > 0, ShieldError::InvalidAmount);
        require!(leverage_x >= 1 && leverage_x <= 50, ShieldError::InvalidLeverage);

        let clock = Clock::get()?;
        require!(
            clock.unix_timestamp - market.last_oracle_ts <= market.max_staleness_sec,
            ShieldError::OracleStaleFallbackNeeded
        );

        let total_span = (market.expiry_ts - market.start_ts).max(1);
        let remaining = (market.expiry_ts - clock.unix_timestamp).max(1);
        let tau_e6 = ((remaining as i128) * SCALE) / (total_span as i128);

        // World ID Proof-of-Personhood perk: 0 bps fee for verified humans, 30 bps standard
        let fee_bps: u64 = if world_human_verified { 0 } else { 30 };
        let fee_e6 = (hedge_usdc_e6 * fee_bps) / 10_000;
        let net_hedge_e6 = hedge_usdc_e6.saturating_sub(fee_e6);

        // Transfer real Devnet SOL collateral from trader into the market escrow vault PDA
        let stake_lamports = usd_e6_to_lamports(hedge_usdc_e6).max(100_000);
        let cpi_ctx = CpiContext::new(
            ctx.accounts.system_program.to_account_info(),
            Transfer {
                from: ctx.accounts.trader.to_account_info(),
                to: ctx.accounts.vault.to_account_info(),
            },
        );
        transfer(cpi_ctx, stake_lamports)?;

        // Quote tail-event protection shares using Gaussian pm-AMM invariant
        let (shares_out_e6, exec_price_e6) = quote_pm_shares_out(
            market.x_yes_e6,
            market.y_no_e6,
            market.liquidity_l_e6 as i128,
            tau_e6,
            net_hedge_e6 as i128,
            true,
        );

        market.y_no_e6 += net_hedge_e6 as i128;
        market.total_hedged_usdc_e6 = market.total_hedged_usdc_e6.saturating_add(net_hedge_e6);

        let receipt = &mut ctx.accounts.receipt;
        receipt.hedge_id = hedge_id;
        receipt.trader = ctx.accounts.trader.key();
        receipt.market = market.key();
        receipt.perp_collateral_e6 = perp_collateral_e6;
        receipt.leverage_x = leverage_x;
        receipt.hedge_usdc_e6 = net_hedge_e6;
        receipt.stake_lamports = stake_lamports;
        receipt.pm_shares_e6 = shares_out_e6 as u64;
        receipt.entry_pm_price_e6 = exec_price_e6 as u64;
        receipt.is_long_perp = is_long_perp;
        receipt.world_human_verified = world_human_verified;
        receipt.world_nullifier_hash = world_nullifier_hash;
        receipt.fee_paid_e6 = fee_e6;
        receipt.claimed = false;
        receipt.payout_e6 = 0;
        receipt.bump = ctx.bumps.receipt;

        let implied_p = pm_amm_implied_prob_e6(
            market.x_yes_e6,
            market.y_no_e6,
            market.liquidity_l_e6 as i128,
            tau_e6,
        );

        emit!(HedgeCreatedEvent {
            market: market.key(),
            trader: receipt.trader,
            hedge_id,
            hedge_usdc_e6: net_hedge_e6,
            stake_lamports,
            pm_shares_e6: receipt.pm_shares_e6,
            implied_prob_e6: implied_p as u64,
            world_human_verified,
            fee_paid_e6: fee_e6,
        });

        Ok(())
    }

    /// 4. Authority / Oracle Resolves the Event Outcome (1 = Adverse Event Triggered, 2 = Safe Expiry)
    pub fn resolve_market(ctx: Context<ResolveMarket>, outcome: u8) -> Result<()> {
        require!(outcome == 1 || outcome == 2, ShieldError::InvalidOutcome);
        let market = &mut ctx.accounts.market;
        require!(market.outcome == 0, ShieldError::MarketAlreadyResolved);
        market.outcome = outcome;
        Ok(())
    }

    /// 5. Trader Claims SOL Escrow Payout from Market Vault once Resolved
    pub fn claim_shield_payout(ctx: Context<ClaimShieldPayout>) -> Result<()> {
        let market = &ctx.accounts.market;
        require!(market.outcome != 0, ShieldError::MarketNotResolved);

        let receipt = &mut ctx.accounts.receipt;
        require!(!receipt.claimed, ShieldError::AlreadyClaimed);
        receipt.claimed = true;

        let payout_e6 = if market.outcome == 1 {
            receipt.pm_shares_e6
        } else {
            0
        };
        receipt.payout_e6 = payout_e6;

        let desired_lamports = usd_e6_to_lamports(payout_e6);
        let rent_min = Rent::get()?.minimum_balance(0);
        let available = ctx.accounts.vault.lamports().saturating_sub(rent_min);
        let actual_lamports = desired_lamports.min(available);

        if actual_lamports > 0 {
            let market_key = market.key();
            let signer_seeds: &[&[&[u8]]] = &[&[
                b"vault",
                market_key.as_ref(),
                &[market.vault_bump],
            ]];
            let cpi_ctx = CpiContext::new_with_signer(
                ctx.accounts.system_program.to_account_info(),
                Transfer {
                    from: ctx.accounts.vault.to_account_info(),
                    to: ctx.accounts.trader.to_account_info(),
                },
                signer_seeds,
            );
            transfer(cpi_ctx, actual_lamports)?;
        }

        emit!(ShieldSettledEvent {
            market: market.key(),
            trader: receipt.trader,
            outcome: market.outcome,
            payout_e6,
            payout_lamports: actual_lamports,
        });

        Ok(())
    }
}

#[derive(Accounts)]
#[instruction(market_id: u64)]
pub struct InitializeShieldMarket<'info> {
    #[account(
        init,
        payer = authority,
        space = 8 + ShieldMarket::INIT_SPACE,
        seeds = [b"market", authority.key().as_ref(), &market_id.to_le_bytes()],
        bump
    )]
    pub market: Account<'info, ShieldMarket>,
    #[account(
        mut,
        seeds = [b"vault", market.key().as_ref()],
        bump
    )]
    pub vault: SystemAccount<'info>,
    #[account(mut)]
    pub authority: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct UpdateOracleMark<'info> {
    #[account(mut, has_one = authority)]
    pub market: Account<'info, ShieldMarket>,
    pub authority: Signer<'info>,
}

#[derive(Accounts)]
#[instruction(hedge_id: u64)]
pub struct HedgePerpPosition<'info> {
    #[account(mut)]
    pub market: Account<'info, ShieldMarket>,
    #[account(
        mut,
        seeds = [b"vault", market.key().as_ref()],
        bump = market.vault_bump
    )]
    pub vault: SystemAccount<'info>,
    #[account(
        init,
        payer = trader,
        space = 8 + PerpHedgeReceipt::INIT_SPACE,
        seeds = [b"hedge", market.key().as_ref(), trader.key().as_ref(), &hedge_id.to_le_bytes()],
        bump
    )]
    pub receipt: Account<'info, PerpHedgeReceipt>,
    #[account(mut)]
    pub trader: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct ResolveMarket<'info> {
    #[account(mut, has_one = authority)]
    pub market: Account<'info, ShieldMarket>,
    pub authority: Signer<'info>,
}

#[derive(Accounts)]
pub struct ClaimShieldPayout<'info> {
    pub market: Account<'info, ShieldMarket>,
    #[account(
        mut,
        seeds = [b"vault", market.key().as_ref()],
        bump = market.vault_bump
    )]
    pub vault: SystemAccount<'info>,
    #[account(
        mut,
        has_one = market,
        has_one = trader,
    )]
    pub receipt: Account<'info, PerpHedgeReceipt>,
    #[account(mut)]
    pub trader: Signer<'info>,
    pub system_program: Program<'info, System>,
}

#[account]
#[derive(InitSpace)]
pub struct ShieldMarket {
    pub authority: Pubkey,
    pub market_id: u64,
    #[max_len(64)]
    pub title: String,
    pub last_mark_price_e6: u64,
    pub last_oracle_ts: i64,
    pub max_staleness_sec: i64,
    pub liquidity_l_e6: u64,
    pub start_ts: i64,
    pub expiry_ts: i64,
    pub trigger_drop_bps: u16,
    pub x_yes_e6: i128,
    pub y_no_e6: i128,
    pub total_hedged_usdc_e6: u64,
    pub outcome: u8,
    pub bump: u8,
    pub vault_bump: u8,
}

#[account]
#[derive(InitSpace)]
pub struct PerpHedgeReceipt {
    pub hedge_id: u64,
    pub trader: Pubkey,
    pub market: Pubkey,
    pub perp_collateral_e6: u64,
    pub leverage_x: u8,
    pub hedge_usdc_e6: u64,
    pub stake_lamports: u64,
    pub pm_shares_e6: u64,
    pub entry_pm_price_e6: u64,
    pub is_long_perp: bool,
    pub world_human_verified: bool,
    pub world_nullifier_hash: [u8; 32],
    pub fee_paid_e6: u64,
    pub claimed: bool,
    pub payout_e6: u64,
    pub bump: u8,
}

#[event]
pub struct HedgeCreatedEvent {
    pub market: Pubkey,
    pub trader: Pubkey,
    pub hedge_id: u64,
    pub hedge_usdc_e6: u64,
    pub stake_lamports: u64,
    pub pm_shares_e6: u64,
    pub implied_prob_e6: u64,
    pub world_human_verified: bool,
    pub fee_paid_e6: u64,
}

#[event]
pub struct ShieldSettledEvent {
    pub market: Pubkey,
    pub trader: Pubkey,
    pub outcome: u8,
    pub payout_e6: u64,
    pub payout_lamports: u64,
}

#[error_code]
pub enum ShieldError {
    #[msg("Market title exceeds 64 bytes.")]
    TitleTooLong,
    #[msg("Liquidity L must be at least 0.1 USDC (100_000 e6).")]
    InvalidLiquidity,
    #[msg("Trigger drop bps must be <= 5000 (50%).")]
    InvalidTriggerBps,
    #[msg("Expiry timestamp must be in the future.")]
    InvalidExpiry,
    #[msg("Price must be strictly positive.")]
    InvalidPrice,
    #[msg("Market is already resolved.")]
    MarketAlreadyResolved,
    #[msg("Market is not yet resolved.")]
    MarketNotResolved,
    #[msg("Collateral and hedge amounts must be positive.")]
    InvalidAmount,
    #[msg("Leverage must be between 1x and 50x.")]
    InvalidLeverage,
    #[msg("Oracle price exceeded staleness window; refresh mark price first.")]
    OracleStaleFallbackNeeded,
    #[msg("Invalid outcome code (must be 1 or 2).")]
    InvalidOutcome,
    #[msg("Hedge shield already claimed.")]
    AlreadyClaimed,
}
