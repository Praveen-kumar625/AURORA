// Praveen Kumar Jayswal
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import {
  compareCounts,
  countHits,
  formatRatchetReport,
  loadAllowlist,
  scanTree,
} from '../scripts/swiss-guard.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

// Narrow, documented exception: Praveen's ivory/navy home hero
// (components/home/hero.tsx) intentionally sits outside the Swiss system —
// pill CTAs, raw ivory/navy/gold colours, a radial glow, a soft navy shadow,
// and framer-motion hover/tap. tests/swiss-guard.allowlist.json pins that one
// file's exact hit counts, so any increase there, or drift in any other file,
// still fails this ratchet. Shrink the entry if the hero ever adopts tokens;
// do not widen it to cover new files or higher counts without the same
// explicit design decision.
describe('Swiss guard ratchet', () => {
  it('matches tests/swiss-guard.allowlist.json exactly (no new drift, no stale entries)', () => {
    const byFile = scanTree(ROOT);
    const report = formatRatchetReport(
      compareCounts(countHits(byFile), loadAllowlist(ROOT)),
      byFile
    );
    expect(report).toBe('');
  });
});
