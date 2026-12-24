// Praveen Kumar Jayswal
/**
 * Where the community and support links point. Plain links only: nothing here is fetched at
 * runtime (no star counts, no avatars), so the app stays local-first.
 */
export const COMMUNITY_LINKS = {
  follow: 'https://github.com/Praveen-kumar625',
  star: 'https://github.com/Praveen-kumar625/AURORA',
  sponsor: 'https://github.com/sponsors/Praveen-kumar625',
  contributors: 'https://github.com/Praveen-kumar625/AURORA/graphs/contributors',
  discord: 'https://dsc.gg/AURORA',
} as const;

export type CommunityLinkId = keyof typeof COMMUNITY_LINKS;
