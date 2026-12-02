#!/usr/bin/env node
/**
 * Offline Protocol Snapshot Derivative Stripper & Implied-FDV Ranker (t=22)
 * Zero external runtime dependencies; deterministic byte-for-byte output on Node 22+.
 */

import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

export interface ProtocolRecord {
  id?: string;
  name: string;
  category: string;
  chains: string[];
  tvl_usd: number;
  tvl_7d_delta?: number;
  fees_30d_usd?: number;
  revenue_30d_usd?: number;
  symbol?: string | null;
  parent_protocol?: string | null;
  governance_links?: string[];
  description?: string;
}

export interface RankedEntry {
  rank: number;
  canonical_id: string;
  name: string;
  category: string;
  chains: string[];
  merged_children: number;
  tvl_usd: number;
  effective_tvl_usd: number;
  annualized_fees_usd: number;
  annualized_revenue_usd: number;
  capital_efficiency_ratio: number;
  wash_tvl_clamped: boolean;
  implied_fdv_low_usd: number;
  implied_fdv_mid_usd: number;
  implied_fdv_high_usd: number;
  composite_score: number;
  playbook: string[];
}

export interface BoardOutput {
  schema_version: string;
  input_records: number;
  stripped_tokenized: number;
  stripped_derivative: number;
  merged_child_records: number;
  ranked_count: number;
  entries: RankedEntry[];
}

const EMPTY_SYMBOLS = new Set(["", "-", "--", "n/a", "na", "none", "null", "tbd", "soon", "unlaunched", "pre-token"]);

const DERIVATIVE_CATEGORIES = new Set([
  "liquid staking",
  "liquid-staking",
  "liquid restaking",
  "liquid-restaking",
  "restaking",
  "restaked",
  "wrapped",
  "bridged",
  "bridge wrapper",
  "canonical bridge wrapper",
  "lp receipt",
  "vault receipt",
  "yield aggregator wrapper",
  "liquid staking derivative",
  "lsd",
  "lrt",
  "lst",
]);

const DERIVATIVE_TEXT_RE = /\b(wrapped\s+(?:btc|eth|sol|usdc|usdt|token|asset)|liquid[\s-]?stak(?:ed|ing)|liquid[\s-]?restak(?:ed|ing)|restak(?:ed|ing)\s+(?:receipt|token|wrapper)|bridged\s+(?:asset|token|wrapper|usdc|eth|btc)|lp[\s/-]?receipt|vault[\s-]?receipt\s+token|receipt\s+token\s+wrapper|forked\s+single[\s-]?asset\s+wrapper|1:1\s+(?:backed|pegged)\s+wrapper|synthetic\s+wrapper)\b/i;

const DERIVATIVE_NAME_PREFIX_RE = /^(?:w(?:btc|eth|sol|steth|eeth|usdc)|st(?:eth|sol|atom|matic|tia)|r(?:eth|seth)|cb(?:eth|btc)|ezeth|pufeth|sweth|oseth|meth|sfrxeth|susde|ausdc|cusdc|yusdc|pt-|yt-)\b/i;

const LIVE_TOKEN_TEXT_RE = /\b(tge\s+(?:completed|live|launched)|live\s+(?:governance|utility)\s+token|token\s+(?:is\s+)?(?:live|trading)\s+on|listed\s+on\s+(?:binance|coinbase|okx|bybit|uniswap)|token\s+contract\s*:\s*0x[0-9a-f]{10,}|trading\s+under\s+ticker\s+\$?[A-Z]{2,10})\b/i;

const DISGUISED_TICKER_RE = /\$([A-Z][A-Z0-9]{1,9})\b/;
const NON_PROTOCOL_TICKERS = new Set(["USD", "USDC", "USDT", "ETH", "BTC", "SOL", "DAI", "EUR", "TVL", "FDV", "APR", "APY", "ARB", "OP", "BASE"]);

const LIVE_GOV_LINK_RE = /(?:snapshot\.org\/#|tally\.xyz\/gov\/|boardroom\.io\/|coingecko\.com\/en\/coins\/|coinmarketcap\.com\/currencies\/)/i;

interface SectorMultiples {
  tvlMult: [number, number, number];
  feeMult: [number, number, number];
  revMult: [number, number, number];
}

const SECTOR_MULTIPLES: Record<string, SectorMultiples> = {
  dex: { tvlMult: [0.35, 0.70, 1.30], feeMult: [4.0, 8.0, 14.0], revMult: [8.0, 16.0, 28.0] },
  perps: { tvlMult: [0.60, 1.25, 2.40], feeMult: [5.0, 10.0, 18.0], revMult: [10.0, 18.0, 32.0] },
  derivatives: { tvlMult: [0.55, 1.15, 2.20], feeMult: [4.5, 9.0, 16.0], revMult: [9.0, 17.0, 30.0] },
  lending: { tvlMult: [0.20, 0.45, 0.85], feeMult: [5.0, 10.0, 18.0], revMult: [10.0, 20.0, 35.0] },
  bridge: { tvlMult: [0.40, 0.85, 1.60], feeMult: [6.0, 12.0, 20.0], revMult: [10.0, 20.0, 34.0] },
  cdp: { tvlMult: [0.22, 0.48, 0.90], feeMult: [5.0, 9.5, 17.0], revMult: [9.0, 18.0, 30.0] },
  yield: { tvlMult: [0.18, 0.38, 0.75], feeMult: [4.0, 7.5, 13.0], revMult: [8.0, 15.0, 26.0] },
  rwa: { tvlMult: [0.25, 0.55, 1.05], feeMult: [6.0, 11.0, 19.0], revMult: [12.0, 22.0, 36.0] },
  infra: { tvlMult: [0.50, 1.00, 2.00], feeMult: [6.0, 12.0, 22.0], revMult: [12.0, 22.0, 38.0] },
  default: { tvlMult: [0.25, 0.55, 1.10], feeMult: [4.5, 8.5, 15.0], revMult: [8.5, 16.0, 28.0] },
};

const PLAYBOOKS: Record<string, string[]> = {
  dex: [
    "Verify official router contract addresses and audit reports from protocol docs.",
    "Execute 3+ organic swaps across major pairs on primary deployment chains over distinct weeks.",
    "Provide concentrated liquidity in a tight active range around spot price for >= 14 days.",
    "Claim accrued LP fees and rebalance once to record sustained active liquidity participation.",
    "Interact across at least two supported chains if the protocol operates multi-chain deployments.",
  ],
  perps: [
    "Deposit stablecoin collateral into the native margin vault on the primary chain.",
    "Open and close delta-neutral or hedged perpetual positions across 3+ distinct trading epochs.",
    "Place both maker limit orders and taker market orders to qualify across volume and maker tiers.",
    "Supply a bounded allocation to the protocol counterparty/insurance liquidity pool if available.",
    "Maintain non-dust open interest or weekly activity without self-trading wash patterns.",
  ],
  lending: [
    "Supply blue-chip collateral (ETH/USDC/WBTC) into core isolated or main markets.",
    "Borrow a conservative (<45% LTV) stablecoin position and maintain healthy liquidation buffer.",
    "Accrue interest across at least two weekly snapshots before partial repayment.",
    "Test both supply and borrow markets on secondary supported L2 deployments if active.",
  ],
  bridge: [
    "Execute genuine cross-chain transfers across 3+ distinct source-destination chain corridors.",
    "Vary transfer sizes and avoid immediate round-trip loopback transactions within the same hour.",
    "Use native canonical or liquidity-pool routes rather than third-party aggregator wrappers.",
    "Maintain monthly cross-chain activity across at least two distinct calendar months.",
  ],
  cdp: [
    "Open a collateralized vault with conservative collateralization ratio (>175%).",
    "Mint the protocol native stablecoin and deploy it into an official stability pool or core DEX pool.",
    "Maintain vault health through at least one market volatility cycle and repay cleanly.",
  ],
  yield: [
    "Deposit base assets directly into a core native strategy vault (avoiding wrapped receipt resellers).",
    "Hold the position through at least two full harvest/compounding cycles.",
    "Verify withdrawal path and gas efficiency on a partial redemption before scaling.",
  ],
  default: [
    "Verify official contracts and domain authenticity before connecting a dedicated wallet.",
    "Complete core protocol actions across 3+ distinct weeks to establish organic usage history.",
    "Maintain non-dust TVL or protocol-native activity through at least one full epoch.",
    "Participate in non-token governance discussions or testnet/mainnet feedback campaigns if open.",
  ],
};

function round2(n: number): number {
  return Math.round((Number.isFinite(n) ? n : 0) * 100) / 100;
}

function round4(n: number): number {
  return Math.round((Number.isFinite(n) ? n : 0) * 10000) / 10000;
}

export function normalizeCategory(raw: string | undefined): string {
  const s = (raw ?? "").trim().toLowerCase();
  if (!s) return "default";
  if (s.includes("perp") || s.includes("futures")) return "perps";
  if (s.includes("dex") || s.includes("amm") || s.includes("swap")) return "dex";
  if (s.includes("lend") || s.includes("borrow") || s.includes("money market")) return "lending";
  if (s.includes("bridge") || s.includes("cross-chain") || s.includes("interop")) return "bridge";
  if (s.includes("cdp") || s.includes("stablecoin")) return "cdp";
  if (s.includes("yield") || s.includes("farm") || s.includes("vault")) return "yield";
  if (s.includes("rwa") || s.includes("treasury")) return "rwa";
  if (s.includes("deriv") || s.includes("options")) return "derivatives";
  if (s.includes("infra") || s.includes("oracle") || s.includes("rpc") || s.includes("mev")) return "infra";
  return "default";
}

export function slugify(text: string): string {
  return text
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "unknown";
}

export function hasLiveToken(rec: ProtocolRecord): boolean {
  const sym = (rec.symbol ?? "").trim();
  const symLow = sym.toLowerCase();
  if (sym && !EMPTY_SYMBOLS.has(symLow)) {
    if (/^[a-z0-9][a-z0-9._-]{0,14}$/i.test(sym)) return true;
  }
  const desc = rec.description ?? "";
  if (LIVE_TOKEN_TEXT_RE.test(desc)) return true;
  const disguised = desc.match(DISGUISED_TICKER_RE);
  if (disguised && !NON_PROTOCOL_TICKERS.has(disguised[1].toUpperCase())) {
    if (!/\b(no\s+token|tokenless|pre[\s-]?token|no\s+plans?\s+for\s+a?\s*token|potential\s+airdrop)\b/i.test(desc)) {
      return true;
    }
  }
  const links = Array.isArray(rec.governance_links) ? rec.governance_links : [];
  for (const link of links) {
    if (typeof link === "string" && LIVE_GOV_LINK_RE.test(link)) return true;
  }
  return false;
}

export function isWrapperDerivative(rec: ProtocolRecord): boolean {
  const catLow = (rec.category ?? "").trim().toLowerCase();
  if (DERIVATIVE_CATEGORIES.has(catLow)) return true;
  const name = (rec.name ?? "").trim();
  if (DERIVATIVE_NAME_PREFIX_RE.test(name)) return true;
  const combined = `${name} ${rec.description ?? ""}`;
  if (DERIVATIVE_TEXT_RE.test(combined)) return true;
  return false;
}

interface AggregatedProtocol {
  canonical_id: string;
  name: string;
  category: string;
  chains: Set<string>;
  tvl_usd: number;
  max_tvl_7d_delta: number;
  fees_30d_usd: number;
  revenue_30d_usd: number;
  merged_children: number;
  tokenized: boolean;
  derivative: boolean;
}

export function rankProtocols(records: ProtocolRecord[], maxEntries = 4000): BoardOutput {
  const groups = new Map<string, AggregatedProtocol>();
  let mergedChildRecords = 0;

  for (const raw of records) {
    const parentRaw = (raw.parent_protocol ?? "").trim();
    const canonicalKey = parentRaw ? slugify(parentRaw.replace(/^parent#/i, "")) : slugify(raw.name || raw.id || "");
    const displayName = parentRaw ? parentRaw.replace(/^parent#/i, "").trim() : (raw.name ?? "Unknown").trim();
    const tokenized = hasLiveToken(raw);
    const derivative = isWrapperDerivative(raw);
    const tvl = Math.max(0, Number(raw.tvl_usd) || 0);
    const delta7d = Number.isFinite(Number(raw.tvl_7d_delta)) ? Number(raw.tvl_7d_delta) : 0;
    const fees30d = Math.max(0, Number(raw.fees_30d_usd) || 0);
    const rev30d = Math.max(0, Number(raw.revenue_30d_usd) || 0);
    const chains = Array.isArray(raw.chains) ? raw.chains.map((c) => String(c).trim()).filter(Boolean) : [];

    const existing = groups.get(canonicalKey);
    if (!existing) {
      groups.set(canonicalKey, {
        canonical_id: canonicalKey,
        name: displayName,
        category: normalizeCategory(raw.category),
        chains: new Set(chains),
        tvl_usd: tvl,
        max_tvl_7d_delta: delta7d,
        fees_30d_usd: fees30d,
        revenue_30d_usd: rev30d,
        merged_children: parentRaw ? 1 : 0,
        tokenized,
        derivative,
      });
    } else {
      mergedChildRecords += 1;
      existing.merged_children += 1;
      existing.tvl_usd += tvl;
      existing.fees_30d_usd += fees30d;
      existing.revenue_30d_usd += rev30d;
      existing.max_tvl_7d_delta = Math.max(existing.max_tvl_7d_delta, delta7d);
      for (const ch of chains) existing.chains.add(ch);
      if (existing.category === "default") existing.category = normalizeCategory(raw.category);
      existing.tokenized = existing.tokenized || tokenized;
      existing.derivative = existing.derivative && derivative;
    }
  }

  let strippedTokenized = 0;
  let strippedDerivative = 0;
  const eligible: RankedEntry[] = [];

  for (const g of groups.values()) {
    if (g.tokenized) {
      strippedTokenized += 1;
      continue;
    }
    if (g.derivative) {
      strippedDerivative += 1;
      continue;
    }
    const annFees = g.fees_30d_usd * 12;
    const annRev = g.revenue_30d_usd * 12;

    const rawFeeYield = g.tvl_usd > 0 ? annFees / g.tvl_usd : 0;
    let washClamped = false;
    let effectiveTvl = g.tvl_usd;
    if (g.max_tvl_7d_delta > 250 && rawFeeYield < 0.005) {
      const dampFactor = 1 / (1 + (g.max_tvl_7d_delta - 250) / 100);
      effectiveTvl = g.tvl_usd * Math.max(0.15, dampFactor);
      washClamped = true;
    }

    const clampedFeeYield = Math.min(3.0, Math.max(0, effectiveTvl > 0 ? annFees / effectiveTvl : 0));
    const effectiveAnnFees = effectiveTvl > 0 ? Math.min(annFees, effectiveTvl * 3.0) : annFees;
    const effectiveAnnRev = Math.min(annRev, effectiveAnnFees);

    const mult = SECTOR_MULTIPLES[g.category] ?? SECTOR_MULTIPLES.default;
    const fdvBand = (idx: 0 | 1 | 2): number => {
      const fromTvl = effectiveTvl * mult.tvlMult[idx];
      const fromFees = effectiveAnnFees * mult.feeMult[idx];
      const fromRev = effectiveAnnRev * mult.revMult[idx];
      if (effectiveAnnFees > 0 && effectiveAnnRev > 0) {
        return 0.40 * fromTvl + 0.35 * fromFees + 0.25 * fromRev;
      }
      if (effectiveAnnFees > 0) {
        return 0.50 * fromTvl + 0.50 * fromFees;
      }
      return fromTvl;
    };

    const fdvLow = round2(fdvBand(0));
    const fdvMid = round2(Math.max(fdvLow, fdvBand(1)));
    const fdvHigh = round2(Math.max(fdvMid, fdvBand(2)));

    const tvlScore = Math.log10(1 + effectiveTvl) * 8.0;
    const feeScore = Math.log10(1 + effectiveAnnFees) * 6.5;
    const effScore = Math.min(25, clampedFeeYield * 40);
    const chainScore = Math.min(10, g.chains.size * 2.0);
    const penalty = washClamped ? -12.0 : 0;
    const compositeScore = round4(Math.max(0, tvlScore + feeScore + effScore + chainScore + penalty));

    const playbook = PLAYBOOKS[g.category] ?? PLAYBOOKS.default;

    eligible.push({
      rank: 0,
      canonical_id: g.canonical_id,
      name: g.name,
      category: g.category,
      chains: [...g.chains].sort(),
      merged_children: g.merged_children,
      tvl_usd: round2(g.tvl_usd),
      effective_tvl_usd: round2(effectiveTvl),
      annualized_fees_usd: round2(effectiveAnnFees),
      annualized_revenue_usd: round2(effectiveAnnRev),
      capital_efficiency_ratio: round4(clampedFeeYield),
      wash_tvl_clamped: washClamped,
      implied_fdv_low_usd: fdvLow,
      implied_fdv_mid_usd: fdvMid,
      implied_fdv_high_usd: fdvHigh,
      composite_score: compositeScore,
      playbook,
    });
  }

  eligible.sort((a, b) => {
    if (b.composite_score !== a.composite_score) return b.composite_score - a.composite_score;
    if (b.effective_tvl_usd !== a.effective_tvl_usd) return b.effective_tvl_usd - a.effective_tvl_usd;
    return a.canonical_id < b.canonical_id ? -1 : a.canonical_id > b.canonical_id ? 1 : 0;
  });

  const sliced = eligible.slice(0, Math.max(1, maxEntries));
  sliced.forEach((entry, i) => {
    entry.rank = i + 1;
  });

  return {
    schema_version: "1.0.0",
    input_records: records.length,
    stripped_tokenized: strippedTokenized,
    stripped_derivative: strippedDerivative,
    merged_child_records: mergedChildRecords,
    ranked_count: sliced.length,
    entries: sliced,
  };
}

export function serializeBoardDeterministic(board: BoardOutput): string {
  return JSON.stringify(board, null, 2) + "\n";
}

function main(): void {
  const args = process.argv.slice(2);
  let inputPath = "";
  let outputPath = "board.json";
  let maxEntries = 4000;

  for (let i = 0; i < args.length; i++) {
    if ((args[i] === "--input" || args[i] === "-i") && args[i + 1]) {
      inputPath = args[++i];
    } else if ((args[i] === "--output" || args[i] === "-o") && args[i + 1]) {
      outputPath = args[++i];
    } else if (args[i] === "--max" && args[i + 1]) {
      maxEntries = Number(args[++i]) || 4000;
    }
  }
  if (!inputPath) {
    console.error("Usage: node ranker.ts --input <snapshot.json> [--output <board.json>] [--max 4000]");
    process.exit(1);
  }
  const raw = JSON.parse(readFileSync(resolve(inputPath), "utf8"));
  const records: ProtocolRecord[] = Array.isArray(raw) ? raw : Array.isArray(raw?.protocols) ? raw.protocols : [];
  const board = rankProtocols(records, maxEntries);
  const serialized = serializeBoardDeterministic(board);
  writeFileSync(resolve(outputPath), serialized, "utf8");
  console.log(`Ranked ${board.ranked_count} tokenless base protocols from ${board.input_records} records -> ${outputPath}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  main();
}
