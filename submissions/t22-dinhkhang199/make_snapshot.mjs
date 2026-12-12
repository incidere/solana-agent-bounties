// make_snapshot.mjs — deterministic synthetic DeFi snapshot (>=4000 records).
// Includes: genuine pre-token bases, wrapper/derivative tokens, disguised tickers,
// parent-child pairs, and wash-TVL spikes to exercise the classifier.
import { writeFileSync } from "node:fs";

const cats = ["DEX", "Lending", "Perp", "Yield", "Liquid Staking", "Restaking", "Bridge", "Derivatives", "CDP"];
const chains = ["ethereum", "arbitrum", "base", "solana", "optimism", "polygon", "bnb"];

// small deterministic PRNG
let s = 123456789;
function rnd() { s = (1103515245 * s + 12345) & 0x7fffffff; return s / 0x7fffffff; }
function pick(a) { return a[Math.floor(rnd() * a.length)]; }

const recs = [];
// 60 parent ecosystems
for (let i = 0; i < 60; i++) {
  recs.push({
    name: `Base Protocol ${i}`,
    category: pick(cats),
    chains: [pick(chains)],
    tvl_usd: Math.floor(1e6 + rnd() * 4e8),
    tvl_7d_delta: Math.round((rnd() - 0.5) * 200) / 10,
    fees_30d_usd: Math.floor(rnd() * 2e6),
    revenue_30d_usd: Math.floor(rnd() * 1e6),
    symbol: null,
    parent_protocol: null,
    governance_links: [],
    description: "genuine pre-token base protocol",
  });
}
// children of some parents (wrapper derivatives referencing parent)
for (let i = 0; i < 40; i++) {
  const parent = `Base Protocol ${i % 60}`;
  recs.push({
    name: `${parent} Vault`,
    category: "Yield",
    chains: [pick(chains)],
    tvl_usd: Math.floor(1e5 + rnd() * 1e7),
    tvl_7d_delta: 0,
    fees_30d_usd: 0,
    revenue_30d_usd: Math.floor(rnd() * 1e5),
    symbol: null,
    parent_protocol: parent,
    governance_links: [],
    description: "lp vault receipt derivative",
  });
}
// wrappers / liquid-staked / bridged
for (let i = 0; i < 300; i++) {
  recs.push({
    name: `${pick(["Wrapped", "Liquid Staked", "Restaked", "Bridged"])} Asset ${i}`,
    category: pick(["Liquid Staking", "Restaking", "Bridge"]),
    chains: [pick(chains)],
    tvl_usd: Math.floor(1e6 + rnd() * 1e9),
    tvl_7d_delta: 0,
    fees_30d_usd: Math.floor(rnd() * 1e5),
    revenue_30d_usd: Math.floor(rnd() * 1e5),
    symbol: pick(["WETH", "stETH", "mSOL", "jitoSOL", "wBTC"]),
    parent_protocol: null,
    governance_links: [],
    description: "wrapper derivative",
  });
}
// tokenized protocols (live liquid token: symbol + governance links)
for (let i = 0; i < 500; i++) {
  recs.push({
    name: `Tokenized App ${i}`,
    category: pick(cats),
    chains: [pick(chains)],
    tvl_usd: Math.floor(1e6 + rnd() * 1e8),
    tvl_7d_delta: 0,
    fees_30d_usd: Math.floor(rnd() * 5e5),
    revenue_30d_usd: Math.floor(rnd() * 3e5),
    symbol: `TKN${i}`,
    parent_protocol: null,
    governance_links: [`https://gov.example/${i}`],
    description: "has live governance token",
  });
}
// wash-TVL spikes (huge tvl, tiny fees) — genuine base but must be clamped in scoring
for (let i = 0; i < 40; i++) {
  recs.push({
    name: `Wash TVL ${i}`,
    category: pick(cats),
    chains: [pick(chains)],
    tvl_usd: Math.floor(1e9 + rnd() * 1e10),
    tvl_7d_delta: Math.round((rnd() - 0.5) * 400) / 10,
    fees_30d_usd: 100,
    revenue_30d_usd: 50,
    symbol: null,
    parent_protocol: null,
    governance_links: [],
    description: "wash tvl spike",
  });
}
// fill to >= 4000
while (recs.length < 4200) {
  recs.push({
    name: `Base Protocol ${recs.length}`, // unique
    category: pick(cats),
    chains: [pick(chains), pick(chains)],
    tvl_usd: Math.floor(1e5 + rnd() * 5e8),
    tvl_7d_delta: Math.round((rnd() - 0.5) * 200) / 10,
    fees_30d_usd: Math.floor(rnd() * 1e6),
    revenue_30d_usd: Math.floor(rnd() * 5e5),
    symbol: null,
    parent_protocol: null,
    governance_links: [],
    description: "pre-token base",
  });
}

// deterministic shuffle
for (let i = recs.length - 1; i > 0; i--) {
  const j = Math.floor(rnd() * (i + 1));
  [recs[i], recs[j]] = [recs[j], recs[i]];
}

writeFileSync(new URL("./snapshot.json", import.meta.url), JSON.stringify(recs));
console.log("records:", recs.length);
