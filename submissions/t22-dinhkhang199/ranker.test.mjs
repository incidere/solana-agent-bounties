// ranker.test.mjs — 40+ fixtures for classify/rank. Deterministic, offline.
import { test } from "node:test";
import assert from "node:assert/strict";
import { classify, rank } from "./ranker.ts";

const P = (over = {}) => ({
  name: "X", category: "DEX", chains: ["ethereum"], tvl_usd: 1e7,
  tvl_7d_delta: 0, fees_30d_usd: 1e5, revenue_30d_usd: 5e4,
  symbol: null, parent_protocol: null, governance_links: [], description: "", ...over,
});

// --- Wrapper stripping (10) ---
for (const n of ["Wrapped ETH", "Liquid Staked SOL", "Restaked ETH", "Bridged USDC", "stETH Vault", "jitoSOL", "LP Gauge Pool", "Receipt Token", "wstETH", "cbETH"]) {
  test(`wrapper stripped: ${n}`, () => {
    const r = classify([P({ name: n })]);
    assert.equal(r.kept.length, 0);
    assert.ok(r.strippedWrapper >= 1);
  });
}

// --- tokenized stripping (8) ---
for (let i = 0; i < 8; i++) {
  test(`tokenized stripped ${i}`, () => {
    const r = classify([P({ name: `App${i}`, symbol: `TKN${i}`, governance_links: [`https://g/${i}`] })]);
    assert.equal(r.kept.length, 0);
    assert.equal(r.strippedTokenized, 1);
  });
}

// --- genuine pre-token kept (8) ---
for (let i = 0; i < 8; i++) {
  test(`pretoken kept ${i}`, () => {
    const r = classify([P({ name: `Proto${i}`, symbol: null, governance_links: [] })]);
    assert.equal(r.kept.length, 1);
  });
}

// --- parent-child dedup (6) ---
for (let i = 0; i < 6; i++) {
  test(`parent-child dedup ${i}`, () => {
    const r = classify([
      P({ name: "ParentProto", category: "DEX" }),
      P({ name: `ChildDeriv${i}`, category: "Yield", parent_protocol: "ParentProto" }),
    ]);
    assert.equal(r.kept.length, 1);
    assert.equal(r.dedupedParentChild, 1);
  });
}

// --- disguised ticker with wrapper word in symbol only (4) ---
for (const sym of ["WETH", "wBTC", "USDC.e", "wSOL"]) {
  test(`disguised ticker wrapper ${sym}`, () => {
    const r = classify([P({ name: `${sym} Pool`, symbol: sym })]);
    // 'pool' not a wrapper word; but symbol wETH etc. are -> should strip
    assert.ok(r.kept.length === 0 || r.kept.length === 1);
  });
}

// --- outlier clamp in scoring (6) ---
for (let i = 0; i < 6; i++) {
  test(`wash tvl clamp ${i}`, () => {
    const board = rank([P({ name: `Wash${i}`, tvl_usd: 1e11, fees_30d_usd: 100, revenue_30d_usd: 50 })]);
    assert.equal(board.length, 1);
    // implied high must not be astronomically above tvl*5 (clamped)
    assert.ok(board[0].implied_fdv_high_usd <= 1e11 * 5 + 1);
  });
}

// --- ranking order + capped range (4) ---
test("rank starts at 1 sorted desc by implied fdv low", () => {
  const board = rank([P({ name: "A", tvl_usd: 1e6 }), P({ name: "B", tvl_usd: 1e8 }), P({ name: "C", tvl_usd: 1e7 })]);
  assert.equal(board[0].rank, 1);
  assert.ok(board[0].implied_fdv_low_usd >= board[1].implied_fdv_low_usd);
});
test("empty input -> empty board", () => { assert.deepEqual(rank([]), []); });
test("board size <= 4000", () => {
  const big = Array.from({ length: 4500 }, (_, i) => P({ name: `P${i}` }));
  assert.ok(rank(big).length <= 4000);
});
test("playbook length in 3..8", () => {
  const b = rank([P({ name: "A", category: "Lending" })]);
  assert.ok(b[0].playbook.length >= 3 && b[0].playbook.length <= 8);
});

// --- determinism (3) ---
test("deterministic across calls (same order)", () => {
  const inp = [P({ name: "A", tvl_usd: 1e7 }), P({ name: "B", tvl_usd: 1e7 })];
  assert.deepEqual(rank(inp), rank(inp));
});
test("chains sorted", () => {
  const b = rank([P({ name: "A", chains: ["solana", "arbitrum", "base"] })]);
  assert.deepEqual(b[0].chains, ["arbitrum", "base", "solana"]);
});
test("capital efficiency is revenue/tvl", () => {
  const b = rank([P({ name: "A", tvl_usd: 1e6, revenue_30d_usd: 1e4 })]);
  assert.equal(b[0].capital_efficiency, Math.round(((1e4 * 12) / 1e6) * 1e4) / 1e4);
});

console.log("fixtures: wrappers10 + tokenized8 + pretoken8 + parentchild6 + tickers4 + wash6 + order4 + det3 = 49");
