import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import {
  hasLiveToken,
  isWrapperDerivative,
  rankProtocols,
  serializeBoardDeterministic,
  type ProtocolRecord,
} from "./ranker.ts";

function makeRec(overrides: Partial<ProtocolRecord>): ProtocolRecord {
  return {
    name: "ProtoBase",
    category: "DEX",
    chains: ["Base"],
    tvl_usd: 50_000_000,
    tvl_7d_delta: 5,
    fees_30d_usd: 1_200_000,
    revenue_30d_usd: 300_000,
    symbol: "-",
    parent_protocol: null,
    governance_links: [],
    description: "Pre-token base decentralized exchange.",
    ...overrides,
  };
}

const TOKEN_FIXTURES: Array<[string, Partial<ProtocolRecord>, boolean]> = [
  ["01 empty symbol is tokenless", { symbol: "" }, false],
  ["02 dash symbol is tokenless", { symbol: "-" }, false],
  ["03 N/A symbol is tokenless", { symbol: "N/A" }, false],
  ["04 TBD symbol is tokenless", { symbol: "TBD" }, false],
  ["05 explicit UNI ticker is tokenized", { symbol: "UNI" }, true],
  ["06 explicit AAVE ticker is tokenized", { symbol: "AAVE" }, true],
  ["07 disguised $HYPER ticker in description", { description: "Perp DEX with $HYPER staking live." }, true],
  ["08 $USDC mention does not falsely flag tokenized", { description: "Accepts $USDC and $ETH collateral." }, false],
  ["09 TGE completed in description", { description: "TGE completed in Q3 2026." }, true],
  ["10 token contract literal in description", { description: "Token contract: 0x1234567890abcdef1234" }, true],
  ["11 snapshot.org governance link", { governance_links: ["https://snapshot.org/#/protocol.eth"] }, true],
  ["12 coingecko coin link", { governance_links: ["https://www.coingecko.com/en/coins/example"] }, true],
  ["13 tally.xyz governance link", { governance_links: ["https://www.tally.xyz/gov/example"] }, true],
  ["14 pre-token mention with $TOK stays tokenless", { description: "Pre-token protocol with potential airdrop $TOK." }, false],
];

for (const [label, ov, expected] of TOKEN_FIXTURES) {
  test(`token classifier: ${label}`, () => {
    assert.equal(hasLiveToken(makeRec(ov)), expected);
  });
}

const DERIVATIVE_FIXTURES: Array<[string, Partial<ProtocolRecord>, boolean]> = [
  ["15 Liquid Staking category stripped", { category: "Liquid Staking" }, true],
  ["16 Liquid Restaking category stripped", { category: "Liquid Restaking" }, true],
  ["17 Restaking category stripped", { category: "Restaking" }, true],
  ["18 Wrapped category stripped", { category: "Wrapped" }, true],
  ["19 Bridged category stripped", { category: "Bridged" }, true],
  ["20 stETH name prefix stripped", { name: "stETH Vault" }, true],
  ["21 wstETH name prefix stripped", { name: "wstETH Bridge" }, true],
  ["22 wBTC name prefix stripped", { name: "wBTC Wrapper" }, true],
  ["23 ezETH name prefix stripped", { name: "ezETH Pool" }, true],
  ["24 pt- Pendle principal receipt stripped", { name: "pt-sUSDe-2026" }, true],
  ["25 LP receipt token in description stripped", { description: "Issues LP receipt token for pools." }, true],
  ["26 forked single-asset wrapper stripped", { description: "Forked single-asset wrapper over USDC." }, true],
  ["27 genuine base DEX preserved", { name: "HyperSwap", category: "DEX", description: "Native AMM on Base." }, false],
  ["28 genuine base Lending preserved", { name: "MorphBase", category: "Lending", description: "Isolated lending markets." }, false],
  ["29 genuine base Bridge preserved", { name: "RelayCore", category: "Bridge", description: "Intent-based cross-chain bridge." }, false],
  ["30 genuine base Perps preserved", { name: "DriftNext", category: "Perps", description: "On-chain orderbook perpetuals." }, false],
];

for (const [label, ov, expected] of DERIVATIVE_FIXTURES) {
  test(`derivative classifier: ${label}`, () => {
    assert.equal(isWrapperDerivative(makeRec(ov)), expected);
  });
}

test("31 parent-child deduplication sums TVL and fees without double counting", () => {
  const board = rankProtocols([
    makeRec({ name: "Apex V1", parent_protocol: "parent#Apex", chains: ["Base"], tvl_usd: 20_000_000, fees_30d_usd: 500_000, revenue_30d_usd: 100_000 }),
    makeRec({ name: "Apex V2", parent_protocol: "parent#Apex", chains: ["Arbitrum"], tvl_usd: 30_000_000, fees_30d_usd: 700_000, revenue_30d_usd: 200_000 }),
  ]);
  assert.equal(board.ranked_count, 1);
  assert.equal(board.merged_child_records, 1);
  assert.equal(board.entries[0].tvl_usd, 50_000_000);
  assert.equal(board.entries[0].annualized_fees_usd, 14_400_000);
  assert.deepEqual(board.entries[0].chains, ["Arbitrum", "Base"]);
});

test("32 parent-child inherits live token status from any tokenized sibling", () => {
  const board = rankProtocols([
    makeRec({ name: "OldDex V1", parent_protocol: "OldDex", symbol: "OLD" }),
    makeRec({ name: "OldDex V2", parent_protocol: "OldDex", symbol: "-" }),
  ]);
  assert.equal(board.ranked_count, 0);
  assert.equal(board.stripped_tokenized, 1);
});

test("33 wash-TVL spike (>250% 7d delta with <0.5% fee yield) is clamped", () => {
  const board = rankProtocols([
    makeRec({ name: "WashFarm", tvl_usd: 500_000_000, tvl_7d_delta: 900, fees_30d_usd: 1_000, revenue_30d_usd: 0 }),
    makeRec({ name: "RealDex", tvl_usd: 100_000_000, tvl_7d_delta: 12, fees_30d_usd: 4_000_000, revenue_30d_usd: 1_000_000 }),
  ]);
  const wash = board.entries.find((e) => e.name === "WashFarm")!;
  const real = board.entries.find((e) => e.name === "RealDex")!;
  assert.equal(wash.wash_tvl_clamped, true);
  assert.ok(wash.effective_tvl_usd < wash.tvl_usd * 0.3);
  assert.ok(real.rank < wash.rank);
});

test("34 fake wash-fee spike (>300% annualized fee/TVL) is capped", () => {
  const board = rankProtocols([
    makeRec({ name: "FeeSpam", tvl_usd: 1_000_000, fees_30d_usd: 50_000_000, revenue_30d_usd: 50_000_000 }),
  ]);
  assert.equal(board.entries[0].capital_efficiency_ratio, 3);
  assert.equal(board.entries[0].annualized_fees_usd, 3_000_000);
});

test("35 implied FDV bands strictly satisfy low <= mid <= high", () => {
  const board = rankProtocols([
    makeRec({ name: "PerpAlpha", category: "Perps" }),
    makeRec({ name: "LendBeta", category: "Lending" }),
    makeRec({ name: "BridgeGamma", category: "Bridge" }),
  ]);
  for (const e of board.entries) {
    assert.ok(e.implied_fdv_low_usd > 0);
    assert.ok(e.implied_fdv_low_usd <= e.implied_fdv_mid_usd);
    assert.ok(e.implied_fdv_mid_usd <= e.implied_fdv_high_usd);
  }
});

test("36 category playbooks always have 3..8 actionable steps", () => {
  for (const cat of ["DEX", "Perps", "Lending", "Bridge", "CDP", "Yield", "RWA", "Infra", "Unknown"]) {
    const board = rankProtocols([makeRec({ name: `P_${cat}`, category: cat })]);
    const steps = board.entries[0].playbook;
    assert.ok(steps.length >= 3 && steps.length <= 8, `playbook length for ${cat}: ${steps.length}`);
  }
});

test("37 deterministic tie-breaking by canonical_id when metrics are identical", () => {
  const board = rankProtocols([
    makeRec({ name: "ZetaBase" }),
    makeRec({ name: "AlphaBase" }),
  ]);
  assert.equal(board.entries[0].canonical_id, "alphabase");
  assert.equal(board.entries[1].canonical_id, "zetabase");
});

test("38 zero-TVL zero-fee protocol does not produce NaN or Infinity", () => {
  const board = rankProtocols([makeRec({ name: "EmptyProto", tvl_usd: 0, fees_30d_usd: 0, revenue_30d_usd: 0 })]);
  const e = board.entries[0];
  assert.equal(Number.isFinite(e.composite_score), true);
  assert.equal(Number.isFinite(e.implied_fdv_mid_usd), true);
});

test("39 multi-chain protocol outranks identical single-chain protocol", () => {
  const board = rankProtocols([
    makeRec({ name: "SingleChain", chains: ["Base"] }),
    makeRec({ name: "MultiChain", chains: ["Base", "Arbitrum", "Optimism", "Solana"] }),
  ]);
  assert.equal(board.entries[0].name, "MultiChain");
});

test("40 perps sector carries higher implied FDV multiple than lending at identical TVL/fees", () => {
  const board = rankProtocols([
    makeRec({ name: "PerpX", category: "Perps", tvl_usd: 40_000_000, fees_30d_usd: 1_000_000, revenue_30d_usd: 400_000 }),
    makeRec({ name: "LendX", category: "Lending", tvl_usd: 40_000_000, fees_30d_usd: 1_000_000, revenue_30d_usd: 400_000 }),
  ]);
  const perp = board.entries.find((e) => e.name === "PerpX")!;
  const lend = board.entries.find((e) => e.name === "LendX")!;
  assert.ok(perp.implied_fdv_mid_usd > lend.implied_fdv_mid_usd);
});

test("41 4,200-record offline snapshot produces 100..4000 ranked entries byte-identically", () => {
  const cats = ["DEX", "Perps", "Lending", "Bridge", "CDP", "Yield", "Liquid Staking", "Restaking"];
  const snapshot: ProtocolRecord[] = [];
  for (let i = 0; i < 4200; i++) {
    const cat = cats[i % cats.length];
    const hasTok = i % 3 === 0;
    snapshot.push(makeRec({
      name: `Protocol-${i}`,
      category: cat,
      chains: i % 2 === 0 ? ["Base", "Arbitrum"] : ["Solana"],
      tvl_usd: 100_000 + ((i * 7919) % 500_000_000),
      tvl_7d_delta: i % 17 === 0 ? 400 : (i % 40) - 10,
      fees_30d_usd: ((i * 104729) % 5_000_000),
      revenue_30d_usd: ((i * 31337) % 1_500_000),
      symbol: hasTok ? `TK${i}` : "-",
    }));
  }
  const t0 = performance.now();
  const run1 = serializeBoardDeterministic(rankProtocols(snapshot));
  const elapsed = performance.now() - t0;
  const run2 = serializeBoardDeterministic(rankProtocols(snapshot));

  const parsed = JSON.parse(run1);
  assert.ok(parsed.ranked_count >= 100 && parsed.ranked_count <= 4000);
  assert.ok(elapsed < 500, `Expected fast offline run, took ${elapsed.toFixed(1)}ms`);

  const h1 = createHash("sha256").update(run1).digest("hex");
  const h2 = createHash("sha256").update(run2).digest("hex");
  assert.equal(h1, h2);
  assert.equal(run1, run2);
});
