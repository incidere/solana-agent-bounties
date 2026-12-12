// Zero-dependency Node 22+ TypeScript CLI: Offline Protocol Derivative Stripper & Implied-FDV Ranker (t=22)

export interface ProtocolRecord {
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
}

export interface RankedEntry {
  rank: number;
  name: string;
  category: string;
  tvl_usd: number;
  implied_fdv_low_usd: number;
  implied_fdv_high_usd: number;
  capital_efficiency_score: number;
  playbook: string[];
}

const DERIVATIVE_CATS = new Set([
  "liquid staking",
  "liquid restaking",
  "restaking",
  "bridge",
  "cross chain",
  "yield aggregator",
  "wrapped",
]);

const DERIVATIVE_RE =
  /\b(wrapped|liquid[- ]?stak(ed|ing)|restak(ed|ing)|bridged|receipt token|lp token|vault share|staked\s+\w+|lst|lrt)\b/i;

const SECTOR_MULTIPLE: Record<string, [number, number]> = {
  dex: [0.8, 2.2],
  lending: [0.6, 1.8],
  perps: [1.0, 3.0],
  cdp: [0.5, 1.5],
  infra: [1.2, 3.5],
};

const PLAYBOOKS: Record<string, string[]> = {
  dex: [
    "Connect non-custodial wallet and verify official domain.",
    "Execute 2-3 organic spot swaps across major pairs.",
    "Provide concentrated liquidity in a stable or core pair.",
    "Claim accrued LP fees after 7 days to record on-chain activity.",
  ],
  lending: [
    "Supply core collateral asset (e.g., USDC/SOL/ETH).",
    "Borrow conservative (<40% LTV) against supplied collateral.",
    "Repay partial debt to demonstrate healthy lifecycle.",
    "Maintain active position across at least 2 epoch snapshots.",
  ],
  perps: [
    "Deposit margin collateral into main vault.",
    "Open and close hedged low-leverage perp positions.",
    "Settle funding and verify realized PnL on-chain.",
  ],
};

export function hasLiveToken(r: ProtocolRecord): boolean {
  const sym = (r.symbol ?? "").trim();
  if (sym.length > 0 && sym !== "-" && sym.toUpperCase() !== "NONE") return true;
  if ((r.governance_links ?? []).length > 0) return true;
  return false;
}

export function isDerivativeOrWrapper(r: ProtocolRecord): boolean {
  if (DERIVATIVE_CATS.has(r.category.trim().toLowerCase())) return true;
  if (DERIVATIVE_RE.test(`${r.name} ${r.description ?? ""}`)) return true;
  if (r.parent_protocol && r.parent_protocol.trim().length > 0) return true;
  return false;
}

export function rankProtocols(records: ProtocolRecord[]): RankedEntry[] {
  const seen = new Set<string>();
  const filtered: RankedEntry[] = [];

  for (const r of records) {
    if (hasLiveToken(r) || isDerivativeOrWrapper(r)) continue;
    const key = r.name.trim().toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);

    // Clamp wash-TVL spikes: cap effective TVL at 500M and fees/TVL ratio at 0.5/mo
    const tvl = Math.max(0, Math.min(r.tvl_usd, 500_000_000));
    const fees30 = Math.max(0, Math.min(r.fees_30d_usd, tvl * 0.5));
    const rev30 = Math.max(0, Math.min(r.revenue_30d_usd, fees30));

    const catKey = r.category.trim().toLowerCase();
    const [multLow, multHigh] = SECTOR_MULTIPLE[catKey] ?? [0.7, 2.0];
    const annRev = rev30 * 12;
    const baseVal = Math.max(tvl * 0.15, annRev * 8);

    const low = Math.round(baseVal * multLow);
    const high = Math.round(baseVal * multHigh);
    const capEff = tvl > 0 ? Number(((fees30 * 12) / tvl).toFixed(6)) : 0;
    const playbook = PLAYBOOKS[catKey] ?? [
      "Verify official protocol contracts on explorer.",
      "Perform core deposit/interaction workflow.",
      "Maintain organic multi-week on-chain footprint.",
    ];

    filtered.push({
      rank: 0,
      name: r.name,
      category: r.category,
      tvl_usd: tvl,
      implied_fdv_low_usd: low,
      implied_fdv_high_usd: high,
      capital_efficiency_score: capEff,
      playbook,
    });
  }

  filtered.sort((a, b) => {
    if (b.implied_fdv_high_usd !== a.implied_fdv_high_usd) {
      return b.implied_fdv_high_usd - a.implied_fdv_high_usd;
    }
    return a.name.localeCompare(b.name);
  });

  return filtered.map((entry, idx) => ({ ...entry, rank: idx + 1 }));
}
