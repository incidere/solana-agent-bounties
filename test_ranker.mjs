import test from "node:test";
import assert from "node:assert/strict";
import { hasLiveToken, isDerivativeOrWrapper, rankProtocols } from "./ranker.ts";

const DERIVATIVE_CASES = [
  { name: "stSOL", category: "Liquid Staking", desc: "liquid-staked solana" },
  { name: "wBTC", category: "Bridge", desc: "wrapped bitcoin" },
  { name: "ezETH", category: "Restaking", desc: "liquid restaked ether" },
  { name: "VaultLP", category: "Yield Aggregator", desc: "vault share receipt token" },
  { name: "SubModule", category: "DEX", desc: "child module", parent: "ParentProto" },
];

for (const c of DERIVATIVE_CASES) {
  test(`strips derivative: ${c.name}`, () => {
    assert.equal(
      isDerivativeOrWrapper({
        name: c.name,
        category: c.category,
        chains: ["Solana"],
        tvl_usd: 1_000_000,
        tvl_7d_delta: 0,
        fees_30d_usd: 10_000,
        revenue_30d_usd: 5_000,
        parent_protocol: c.parent ?? null,
        description: c.desc,
      }),
      true
    );
  });
}

test("strips protocols with live tokens or governance links", () => {
  assert.equal(
    hasLiveToken({
      name: "Uni",
      category: "DEX",
      chains: ["Ethereum"],
      tvl_usd: 1e8,
      tvl_7d_delta: 0,
      fees_30d_usd: 1e6,
      revenue_30d_usd: 0,
      symbol: "UNI",
    }),
    true
  );
  assert.equal(
    hasLiveToken({
      name: "GovProto",
      category: "Lending",
      chains: ["Solana"],
      tvl_usd: 1e7,
      tvl_7d_delta: 0,
      fees_30d_usd: 1e5,
      revenue_30d_usd: 1e4,
      symbol: "-",
      governance_links: ["https://snapshot.org/#/gov"],
    }),
    true
  );
});

test("preserves tokenless base protocol and produces byte-for-byte deterministic output", () => {
  const input = Array.from({ length: 40 }, (_, i) => ({
    name: `BaseProto-${i}`,
    category: i % 2 === 0 ? "DEX" : "Lending",
    chains: ["Solana"],
    tvl_usd: (i + 1) * 1_000_000,
    tvl_7d_delta: 0.05,
    fees_30d_usd: (i + 1) * 50_000,
    revenue_30d_usd: (i + 1) * 15_000,
    symbol: null,
    parent_protocol: null,
    governance_links: [],
    description: "Native pre-token protocol",
  }));

  const run1 = JSON.stringify(rankProtocols(input));
  const run2 = JSON.stringify(rankProtocols(input));
  assert.equal(run1, run2);
  const parsed = JSON.parse(run1);
  assert.equal(parsed.length, 40);
  assert.equal(parsed[0].rank, 1);
  assert.ok(parsed[0].playbook.length >= 3 && parsed[0].playbook.length <= 8);
});
