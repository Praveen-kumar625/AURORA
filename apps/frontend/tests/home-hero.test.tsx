// Praveen Kumar Jayswal
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import Hero from '@/components/home/hero';

vi.mock('@/lib/i18n', () => ({ useTranslations: () => ({ t: (key: string) => key }) }));

const css = fs.readFileSync(
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../app/(default)/css/globals.css'),
  'utf8'
);

// Praveen's ivory/navy hero intentionally sits outside the Swiss home frame:
// GSAP stages the heading lines, pill CTAs, and quiet community links, with
// data-hero-fade hooks as the reduced-motion fallback. The matching Swiss
// exception is pinned, count for count, in tests/swiss-guard.allowlist.json.
describe('Hero entrance', () => {
  it('stages the heading lines, CTA buttons, and community links for GSAP', () => {
    const { container } = render(<Hero />);
    const lines = container.querySelectorAll('[data-hero-line]');
    expect([...lines].map((line) => line.textContent)).toEqual([
      'home.brandLine1',
      'Resume',
      'Hunter',
    ]);
    expect(screen.getByRole('heading', { level: 1 })).toHaveAttribute('data-hero-fade');
    expect(container.querySelectorAll('[data-hero-button]')).toHaveLength(2);
    expect(container.querySelectorAll('[data-hero-link]')).toHaveLength(3);
    // Heading + 2 buttons + 3 community entries fade under reduced motion.
    expect(container.querySelectorAll('[data-hero-fade]')).toHaveLength(6);
    for (const link of screen.getAllByRole('link')) {
      expect(link.className).not.toContain('hero-enter');
    }
  });

  it('links GitHub to the repo in a new tab and Launch App to the dashboard', () => {
    render(<Hero />);
    const github = screen.getByRole('link', { name: 'GitHub' });
    expect(github).toHaveAttribute('href', 'https://github.com/Praveen-kumar625/AURORA');
    expect(github).toHaveAttribute('target', '_blank');
    expect(github).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByRole('link', { name: 'home.launchApp' })).toHaveAttribute(
      'href',
      '/dashboard'
    );
    expect(screen.queryByRole('link', { name: 'home.docs' })).toBeNull();
  });

  it('adds a quiet row of community links under the buttons, with Launch App still the only primary', () => {
    render(<Hero />);
    const launch = screen.getByRole('link', { name: 'home.launchApp' });
    const follow = screen.getByRole('link', { name: 'community.follow' });
    expect(follow).toHaveAttribute('href', 'https://github.com/Praveen-kumar625');
    expect(screen.getByRole('link', { name: 'community.sponsor' })).toHaveAttribute(
      'href',
      'https://github.com/sponsors/Praveen-kumar625'
    );
    expect(screen.getByRole('link', { name: 'community.discord' })).toHaveAttribute(
      'href',
      'https://dsc.gg/AURORA'
    );
    expect(screen.getByText('Praveen Kumar Jayswal')).toBeInTheDocument();
    // The row follows the button row, and its links are quiet text, not a button fill.
    expect(launch.parentElement!.compareDocumentPosition(follow)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING
    );
    expect(follow).toHaveClass('text-[#5B6B7F]');
    expect(follow).not.toHaveClass('bg-[#0A2540]', 'rounded-full');
    expect(launch).toHaveClass('bg-[#0A2540]', 'text-[#FAF7F0]', 'rounded-full');
  });

  it('sits on ivory with navy text and the golden sunrise arc', () => {
    const { container } = render(<Hero />);
    expect(container.firstChild).toHaveClass(
      'relative',
      'isolate',
      'bg-[#FAF7F0]',
      'text-[#0A2540]'
    );
    expect(container.firstChild).not.toHaveClass('bg-canvas', 'bg-blueprint');
    expect(container.querySelector('svg path')).toHaveAttribute('stroke', '#C9A86A');
  });

  it('gives the primary CTA its soft navy shadow, not the Swiss hero-frame shadow', () => {
    const { container } = render(<Hero />);
    const launch = screen.getByRole('link', { name: 'home.launchApp' });
    expect(launch.className).toContain('shadow-[0_18px_40px_-18px_rgba(10,37,64,0.45)]');
    expect(container.querySelector('.shadow-sw-xl')).toBeNull();
  });

  it('no longer pulls in tw-animate-css', () => {
    expect(css).not.toContain('tw-animate-css');
  });
});
