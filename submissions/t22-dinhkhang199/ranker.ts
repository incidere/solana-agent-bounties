// ranker.ts — deterministic tokenless/non-derivative DeFi protocol ranker.
// Zero external runtime deps. Byte-for-byte identical across runs.
// Usage: node --experimental-strip-types ranker.ts <snapshot.json> [out.json]

type Protocol = {
  name: string;
  category: string;
  chains: string[];
  tvl_usd: number;
  tvl_7d_delta: number;
  fees_30d_usd: number;
  revenue_30d_usd: number;
  symbol?: string | null;
  parent_protocol?: string | null;
  governance_links?: string[];
  description?: string;
};

type Entry = {
  rank: number;
  name: string;
  category: string;
  chains: string[];
  tvl_usd: number;
  implied_fdv_low_usd: number;
  implied_fdv_high_usd: number;
  capital_efficiency: number;
  playbook: string[];
};

// Words that mark a wrapper / derivative / receipt token.
const WRAPPER_TOKENS = [
  "wrapped", "wsteth", "steth", "reth", "cbeth", "sfrxeth", "ankreth",
  "liquid", "staked", "restaked", "restaking", "bridged", "receipt",
  "vault", "lp", "gauge", "lvusd", "susd", "yasusd", "ausd", "cusd",
  "weth", "wbtc", "wsol", "msol", "jitosol", "bonksol",
];

function lc(s: string | null | undefined): string {
  return (s ?? "").toLowerCase();
}

function isWrapper(p: Protocol): boolean {
  const n = lc(p.name);
  const blob = `${n} ${lc(p.symbol)} ${lc(p.category)}`;
  for (const w of WRAPPER_TOKENS) {
    if (blob.includes(w)) return true;
  }
  // explicit derivative categories
  const cat = lc(p.category);
  if (cat.includes("liquid staking") || cat.includes("restaking") || cat.includes("bridge") || cat.includes("liquid restaking")) return true;
  return false;
}

// A "live liquid governance/utility token" marker: symbol present AND governance links.
function hasLiveToken(p: Protocol): boolean {
  const sym = (p.symbol ?? "").trim();
  if (!sym) return false;
  const gov = Array.isArray(p.governance_links) ? p.governance_links.filter(Boolean) : [];
  // Heuristic: a non-empty symbol plus at least one governance/listing link
  // OR a token-looking symbol with a known-independent ticker.
  return gov.length > 0;
}

// Robust sector-specific FDV multiple (low, high) on annualized revenue/fees.
function sectorMultiple(category: string): [number, number] {
  const c = lc(category);
  if (c.includes("dex") || c.includes("perp")) return [8, 25];
  if (c.includes("lending")) return [6, 18];
  if (c.includes("liquid staking")) return [10, 30];
  if (c.includes("bridge")) return [12, 40];
  if (c.includes("yield")) return [5, 15];
  if (c.includes("derivatives")) return [10, 30];
  if (c.includes("cex")) return [4, 12];
  return [6, 20];
}

// Clamp wash-TVL spikes: annualize fees; if fees/tvl implausibly high, clamp.
function robustAnnualRevenue(p: Protocol): number {
  const rev = Math.max(0, p.revenue_30d_usd || 0) * 12;
  const fees = Math.max(0, p.fees_30d_usd || 0) * 12;
  const base = Math.max(rev, fees);
  const tvl = Math.max(1, p.tvl_usd || 0);
  // If implied fee yield > 500%/yr, treat as wash TVL: cap revenue at 5x tvl.
  if (base / tvl > 5) return tvl * 5;
  return base;
}

function impliedFdv(p: Protocol): [number, number] {
  const [lo, hi] = sectorMultiple(p.category);
  const ar = robustAnnualRevenue(p);
  const tvl = Math.max(1, p.tvl_usd || 0);
  // Blend revenue-multiple and TVL floor so TVL-only pre-token protocols still rank.
  const fromRevLo = ar * lo;
  const fromRevHi = ar * hi;
  const tvlFloor = tvl * 0.5; // conservative floor
  const low = Math.max(fromRevLo, tvlFloor);
  const high = Math.max(fromRevHi, low);
  return [low, high];
}

function capitalEfficiency(p: Protocol): number {
  const tvl = Math.max(1, p.tvl_usd || 0);
  const rev = Math.max(0, p.revenue_30d_usd || 0) * 12;
  return Math.round((rev / tvl) * 1e4) / 1e4; // annual revenue / TVL
}

function playbook(p: Protocol): string[] {
  const c = lc(p.category);
  const chains = p.chains.length ? p.chains.join("/") : "multichain";
  const base = [`Review ${p.name} contracts on ${chains} (audits, admin keys, upgradeability)`];
  if (c.includes("lending")) {
    base.push("Supply a small amount, borrow against it, verify oracle + liquidation params");
    base.push("Check reserve factor, interest model, and collateral factors on-chain");
    base.push("Monitor governance forum for parameter changes and new listings");
  } else if (c.includes("dex") || c.includes("perp")) {
    base.push("Provide liquidity in a narrow range, measure LP PnL after fees vs IL");
    base.push("Inspect fee tier, oracle source, and insurance fund usage");
    base.push("Track open interest / volume on-chain to gauge real demand pre-token");
  } else if (c.includes("yield") || c.includes("liquid staking")) {
    base.push("Check the strategy vault's underlying positions and withdrawal queue");
    base.push("Verify exchange-rate accounting and slashing conditions");
    base.push("Compare protocol yield vs underlying benchmark for sustainability");
  } else {
    base.push("Trace the protocol treasury and fee routing on-chain");
    base.push("Read the docs and compute real fees vs emissions");
    base.push("Look for a governance process that would precede any token launch");
  }
  base.push("Estimate implied FDV band and compare to sector comps before committing capital");
  return base.slice(0, Math.max(3, Math.min(8, base.length)));
}

export function classify(protocols: Protocol[]): {
  kept: Protocol[];
  strippedTokenized: number;
  strippedWrapper: number;
  dedupedParentChild: number;
} {
  let strippedTokenized = 0;
  let strippedWrapper = 0;
  let dedupedParentChild = 0;

  const afterWrap: Protocol[] = [];
  for (const p of protocols) {
    if (isWrapper(p)) { strippedWrapper++; continue; }
    afterWrap.push(p);
  }
  const afterToken: Protocol[] = [];
  for (const p of afterWrap) {
    if (hasLiveToken(p)) { strippedTokenized++; continue; }
    afterToken.push(p);
  }
  // Parent-child dedup: if a child's parent_protocol equals another kept protocol,
  // drop the child (avoid double counting the ecosystem).
  const names = new Set(afterToken.map((p) => lc(p.name)));
  const kept: Protocol[] = [];
  for (const p of afterToken) {
    const par = lc(p.parent_protocol);
    if (par && names.has(par)) { dedupedParentChild++; continue; }
    kept.push(p);
  }
  return { kept, strippedTokenized, strippedWrapper, dedupedParentChild };
}

export function rank(protocols: Protocol[]): Entry[] {
  const { kept } = classify(protocols);
  const scored = kept.map((p) => {
    const [fl, fh] = impliedFdv(p);
    return { p, fl, fh, ce: capitalEfficiency(p) };
  });
  // Deterministic order: by implied FDV low desc, then name asc (stable tiebreak).
  scored.sort((a, b) => {
    if (b.fl !== a.fl) return b.fl - a.fl;
    const an = lc(a.p.name), bn = lc(b.p.name);
    return an < bn ? -1 : an > bn ? 1 : 0;
  });
  const out: Entry[] = [];
  const max = Math.min(4000, scored.length);
  for (let i = 0; i < max; i++) {
    const s = scored[i];
    out.push({
      rank: i + 1,
      name: s.p.name,
      category: s.p.category,
      chains: [...s.p.chains].sort(),
      tvl_usd: s.p.tvl_usd,
      implied_fdv_low_usd: s.fl,
      implied_fdv_high_usd: s.fh,
      capital_efficiency: s.ce,
      playbook: playbook(s.p),
    });
  }
  return out;
}

// CLI entry
async function main() {
  const fs = await import("node:fs");
  const inPath = process.argv[2];
  const outPath = process.argv[3] ?? "board.json";
  if (!inPath) {
    console.error("usage: ranker.ts <snapshot.json> [out.json]");
    process.exit(2);
  }
  const raw = fs.readFileSync(inPath, "utf8");
  const protocols: Protocol[] = JSON.parse(raw);
  const board = rank(protocols);
  const cls = classify(protocols);
  fs.writeFileSync(outPath, JSON.stringify(board) + "\n");
  process.stderr.write(
    `kept=${board.length} strippedWrapper=${cls.strippedWrapper} strippedTokenized=${cls.strippedTokenized} dedupedParentChild=${cls.dedupedParentChild}\n`,
  );
}

if (process.argv[1] && process.argv[1].endsWith("ranker.ts")) {
  main();
}
