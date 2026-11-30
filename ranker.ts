#!/usr/bin/env node
/**
 * Deterministic offline protocol snapshot derivative stripper & implied‑FDV ranker.
 *
 * Usage:
 *   node ranker.ts <snapshot.json> [output.json]
 *
 * The script reads a JSON array of protocol records, removes tokenised
 * derivatives, deduplicates parent‑child relationships, computes an implied
 * FDV score, clamps outliers, and writes a ranked board JSON file.
 *
 * The implementation relies only on Node.js built‑ins and produces
 * byte‑for‑byte identical output for identical inputs across runs.
 */

import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';

// ---------------------------------------------------------------------------
// Helper utilities – pure functions for easy testing & determinism.
// ---------------------------------------------------------------------------

/** Normalise a string for case‑insensitive keyword checks. */
function norm(str: string): string {
  return str.trim().toLowerCase();
}

/** Heuristic keywords that indicate a derivative / wrapper protocol. */
const DERIVATIVE_KEYWORDS = [
  'wrapped',
  'liquid‑staked',
  'liquid staked',
  'restaked',
  'bridged',
  'bridge',
  'lp',
  'vault receipt',
  'fork',
  'synthetic',
  'derivative',
];

/** Returns true if the protocol should be stripped as a derivative. */
function isDerivative(record: any): boolean {
  // Strip if a ticker symbol is present (i.e. a live token exists).
  if (record.symbol && typeof record.symbol === 'string' && record.symbol.trim() !== '') {
    return true;
  }

  const name = norm(record.name ?? '');
  const description = norm(record.description ?? '');
  const category = norm(record.category ?? '');

  // Keyword heuristic on name / description / category.
  for (const kw of DERIVATIVE_KEYWORDS) {
    if (name.includes(kw) || description.includes(kw) || category.includes(kw)) {
      return true;
    }
  }

  return false;
}

/** Deduplicate child protocols that share the same parent ecosystem. */
function dedupeParentChild(records: any[]): any[] {
  const seenParents = new Set<string>();
  return records.filter((rec) => {
    const parent = rec.parent_protocol?.trim();
    if (!parent) return true;
    if (seenParents.has(parent)) {
      // Child already represented by its parent – drop it.
      return false;
    }
    seenParents.add(parent);
    return true;
  });
}

/** Compute an implied FDV score for a protocol record. */
function computeImpliedFDV(rec: any): number {
  const tvl = Number(rec.tvl_usd) || 0;
  const fees = Number(rec.fees_30d_usd) || 0;
  const rev = Number(rec.revenue_30d_usd) || 0;

  // Avoid division by zero – treat missing revenue as 1 (neutral multiplier).
  const revFactor = rev !== 0 ? rev : 1;
  const multiple = fees / revFactor; // fees‑to‑revenue multiple
  const implied = tvl * (1 + multiple); // simple linear model

  return implied;
}

/** Clamp extreme outliers to a reasonable range (3× median). */
function clampOutliers(values: number[]): number[] {
  const sorted = [...values].sort((a, b) => a - b);
  const median = sorted[Math.floor(sorted.length / 2)] ?? 0;
  const upper = median * 3;
  return values.map((v) => (v > upper ? upper : v));
}

/** Main processing pipeline – pure, deterministic, side‑effect free. */
function processRecords(raw: any[]): any[] {
  // 1. Strip derivatives.
  const nonDerivatives = raw.filter((r) => !isDerivative(r));

  // 2. Deduplicate parent‑child relationships.
  const deduped = dedupeParentChild(nonDerivatives);

  // 3. Compute implied FDV scores.
  const withScore = deduped.map((r) => ({
    ...r,
    implied_fdv: computeImpliedFDV(r),
  }));

  // 4. Clamp outliers.
  const scores = withScore.map((r) => r.implied_fdv);
  const clampedScores = clampOutliers(scores);
  const final = withScore.map((r, i) => ({
    ...r,
    implied_fdv: clampedScores[i],
  }));

  // 5. Deterministic ranking – primary by descending FDV, secondary by name.
  const ranked = final
    .slice()
    .sort((a, b) => {
      if (b.implied_fdv !== a.implied_fdv) return b.implied_fdv - a.implied_fdv;
      return norm(a.name).localeCompare(norm(b.name));
    })
    .map((r, idx) => ({
      name: r.name,
      category: r.category,
      implied_fdv: Number(r.implied_fdv.toFixed(2)),
      rank: idx + 1,
    }));

  return ranked;
}

// ---------------------------------------------------------------------------
// CLI entry point.
// ---------------------------------------------------------------------------

function main() {
  const args = process.argv.slice(2);
  if (args.length < 1) {
    console.error('Usage: node ranker.ts <snapshot.json> [output.json]');
    process.exit(1);
  }

  const inputPath = resolve(args[0]);
  const outputPath = resolve(args[1] ?? 'board.json');

  const rawData = JSON.parse(readFileSync(inputPath, 'utf8'));
  if (!Array.isArray(rawData)) {
    console.error('Input JSON must be an array of protocol records.');
    process.exit(1);
  }

  const board = processRecords(rawData);
  writeFileSync(outputPath, JSON.stringify(board, null, 2), 'utf8');
  console.log(`Wrote ${board.length} ranked entries to ${outputPath}`);
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main();
}