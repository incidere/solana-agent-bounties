/**
 * Simple deterministic test for ranker.ts.
 *
 * The test creates a temporary snapshot JSON file, runs the ranker twice,
 * and asserts that the generated board.json files are byte‑identical.
 *
 * Run with:
 *   node test/ranker.test.js
 */

import { spawnSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { resolve, join } from 'node:path';

// Minimal fixture containing a mix of tokenised and derivative protocols.
const fixture = [
  {
    name: 'Alpha Protocol',
    category: 'DeFi',
    chains: ['Ethereum'],
    tvl_usd: 1_000_000,
    tvl_7d_delta: 0.05,
    fees_30d_usd: 50_000,
    revenue_30d_usd: 100_000,
    symbol: '',
    parent_protocol: '',
    governance_links: [],
    description: 'Core lending platform.',
  },
  {
    name: 'Wrapped Alpha',
    category: 'DeFi',
    chains: ['Ethereum'],
    tvl_usd: 200_000,
    tvl_7d_delta: 0.02,
    fees_30d_usd: 10_000,
    revenue_30d_usd: 20_000,
    symbol: 'WALP',
    parent_protocol: '',
    governance_links: [],
    description: 'Wrapped version of Alpha.',
  },
  {
    name: 'Beta Staked',
    category: 'Staking',
    chains: ['Solana'],
    tvl_usd: 500_000,
    tvl_7d_delta: 0.03,
    fees_30d_usd: 25_000,
    revenue_30d_usd: 30_000,
    symbol: '',
    parent_protocol: '',
    governance_links: [],
    description: 'Liquid‑staked wrapper for Beta.',
  },
  {
    name: 'Gamma',
    category: 'Bridge',
    chains: ['Ethereum', 'Solana'],
    tvl_usd: 300_000,
    tvl_7d_delta: 0.01,
    fees_30d_usd: 15_000,
    revenue_30d_usd: 15_000,
    symbol: '',
    parent_protocol: '',
    governance_links: [],
    description: 'Cross‑chain bridge.',
  },
];

function runRanker(snapshotPath, outPath) {
  const result = spawnSync('node', [resolve('ranker.ts'), snapshotPath, outPath], {
    encoding: 'utf8',
  });
  if (result.status !== 0) {
    console.error('Ranker failed:', result.stderr);
    process.exit(1);
  }
}

// Create a temporary directory for the test.
const tmpDir = mkdtempSync(join(tmpdir(), 'ranker-test-'));
const snapshotFile = join(tmpDir, 'snapshot.json');
const boardFile1 = join(tmpDir, 'board1.json');
const boardFile2 = join(tmpDir, 'board2.json');

// Write fixture.
writeFileSync(snapshotFile, JSON.stringify(fixture, null, 2), 'utf8');

// Run ranker twice.
runRanker(snapshotFile, boardFile1);
runRanker(snapshotFile, boardFile2);

// Compare outputs byte‑for‑byte.
const out1 = readFileSync(boardFile1);
const out2 = readFileSync(boardFile2);

if (out1 !== out2) {
  console.error('FAIL: Non‑deterministic output detected.');
  process.exit(1);
}

// Basic sanity checks.
const board = JSON.parse(out1);
if (!Array.isArray(board) || board.length === 0) {
  console.error('FAIL: Empty board output.');
  process.exit(1);
}
if (board[0].name !== 'Alpha Protocol') {
  console.error('FAIL: Unexpected ranking order.');
  process.exit(1);
}

console.log('PASS: Deterministic ranking verified.');

// Cleanup.
rmSync(tmpDir, { recursive: true, force: true });