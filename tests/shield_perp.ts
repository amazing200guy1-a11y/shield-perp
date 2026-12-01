import * as anchor from "@coral-xyz/anchor";
import { Program } from "@coral-xyz/anchor";
import { expect } from "chai";
import { PublicKey, SystemProgram } from "@solana/web3.js";
import * as crypto from "crypto";

describe("shield_perp (pm-AMM Event Hedging for Solana Perp Traders)", () => {
  const provider = anchor.AnchorProvider.env();
  anchor.setProvider(provider);

  // Loaded dynamically when Anchor workspace builds target/idl/shield_perp.json
  const program = anchor.workspace.ShieldPerp as Program<any>;
  const authority = provider.wallet;

  const marketId = new anchor.BN(101);
  const entryPriceE6 = new anchor.BN(200_000_000); // $200 SOL-PERP reference
  const liquidityLE6 = new anchor.BN(10_000_000_000); // L = $10,000 effective depth
  const maxStalenessSec = new anchor.BN(3600);
  const triggerDropBps = 800; // -8% tail shock trigger (~18.9% starting prob -> ~5.2x payout)
  const seedVaultLamports = new anchor.BN(30_000_000); // 0.03 SOL seed liquidity

  let marketPda: PublicKey;
  let vaultPda: PublicKey;
  let hedgePdaStandard: PublicKey;
  let hedgePdaWorldHuman: PublicKey;

  it("initializes a ShieldMarket PDA with tail strike and SOL escrow vault", async () => {
    [marketPda] = PublicKey.findProgramAddressSync(
      [
        Buffer.from("market"),
        authority.publicKey.toBuffer(),
        marketId.toArrayLike(Buffer, "le", 8),
      ],
      program.programId
    );

    [vaultPda] = PublicKey.findProgramAddressSync(
      [Buffer.from("vault"), marketPda.toBuffer()],
      program.programId
    );

    const nowSec = Math.floor(Date.now() / 1000);
    const expiryTs = new anchor.BN(nowSec + 86_400);

    await program.methods
      .initializeShieldMarket(
        marketId,
        "SOL-PERP Macro Shock Shield (24h)",
        entryPriceE6,
        liquidityLE6,
        expiryTs,
        maxStalenessSec,
        triggerDropBps,
        seedVaultLamports
      )
      .accounts({
        market: marketPda,
        vault: vaultPda,
        authority: authority.publicKey,
        systemProgram: SystemProgram.programId,
      })
      .rpc();

    const marketAcct = await program.account.shieldMarket.fetch(marketPda);
    expect(marketAcct.lastMarkPriceE6.toNumber()).to.equal(200_000_000);
    expect(marketAcct.triggerDropBps).to.equal(800);
    expect(marketAcct.outcome).to.equal(0);
  });

  it("updates oracle mark cleanly via Pyth-Hermes fallback authority check", async () => {
    const shockPriceE6 = new anchor.BN(184_000_000); // -8% flash dip
    await program.methods
      .updateOracleMark(shockPriceE6)
      .accounts({
        market: marketPda,
        authority: authority.publicKey,
      })
      .rpc();

    const marketAcct = await program.account.shieldMarket.fetch(marketPda);
    expect(marketAcct.lastMarkPriceE6.toNumber()).to.equal(184_000_000);
  });

  it("hedges a Phoenix perp position with SOL escrow & World ID 0 bps fee tier", async () => {
    const hedgeIdStd = new anchor.BN(1);
    const hedgeIdWorld = new anchor.BN(2);
    const nullifierZero = Array.from(Buffer.alloc(32, 0));
    const worldNullifier = Array.from(
      crypto.createHash("sha256").update("world-id-demo-human").digest()
    );

    [hedgePdaStandard] = PublicKey.findProgramAddressSync(
      [
        Buffer.from("hedge"),
        marketPda.toBuffer(),
        authority.publicKey.toBuffer(),
        hedgeIdStd.toArrayLike(Buffer, "le", 8),
      ],
      program.programId
    );

    [hedgePdaWorldHuman] = PublicKey.findProgramAddressSync(
      [
        Buffer.from("hedge"),
        marketPda.toBuffer(),
        authority.publicKey.toBuffer(),
        hedgeIdWorld.toArrayLike(Buffer, "le", 8),
      ],
      program.programId
    );

    await program.methods
      .hedgePerpPosition(
        hedgeIdStd,
        new anchor.BN(1_000_000_000), // $1,000 perp margin
        10, // 10x leverage
        new anchor.BN(50_000_000), // $50 hedge -> 0.005 SOL escrow
        true,
        false,
        nullifierZero
      )
      .accounts({
        market: marketPda,
        vault: vaultPda,
        receipt: hedgePdaStandard,
        trader: authority.publicKey,
        systemProgram: SystemProgram.programId,
      })
      .rpc();

    await program.methods
      .hedgePerpPosition(
        hedgeIdWorld,
        new anchor.BN(1_000_000_000),
        10,
        new anchor.BN(50_000_000),
        true,
        true,
        worldNullifier
      )
      .accounts({
        market: marketPda,
        vault: vaultPda,
        receipt: hedgePdaWorldHuman,
        trader: authority.publicKey,
        systemProgram: SystemProgram.programId,
      })
      .rpc();

    const stdAcct = await program.account.perpHedgeReceipt.fetch(hedgePdaStandard);
    const worldAcct = await program.account.perpHedgeReceipt.fetch(hedgePdaWorldHuman);

    expect(stdAcct.worldHumanVerified).to.equal(false);
    expect(worldAcct.worldHumanVerified).to.equal(true);
    expect(worldAcct.pmSharesE6.toNumber()).to.be.greaterThan(220_000_000);
    expect(worldAcct.pmSharesE6.toNumber()).to.be.greaterThan(
      stdAcct.pmSharesE6.toNumber()
    );
  });

  it("resolves market and transfers SOL escrow payout to Verified Human trader", async () => {
    await program.methods
      .resolveMarket(1) // 1 = Adverse Event Triggered
      .accounts({
        market: marketPda,
        authority: authority.publicKey,
      })
      .rpc();

    await program.methods
      .claimShieldPayout()
      .accounts({
        market: marketPda,
        vault: vaultPda,
        receipt: hedgePdaWorldHuman,
        trader: authority.publicKey,
        systemProgram: SystemProgram.programId,
      })
      .rpc();

    const settledAcct = await program.account.perpHedgeReceipt.fetch(hedgePdaWorldHuman);
    expect(settledAcct.claimed).to.equal(true);
    expect(settledAcct.payoutE6.toNumber()).to.be.greaterThan(220_000_000);
  });
});
