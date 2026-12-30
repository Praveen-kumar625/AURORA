// Praveen Kumar Jayswal
import sanitize from 'sanitize-html';

/**
 * Whitelist of allowed HTML tags for rich text content
 */
const ALLOWED_TAGS = ['strong', 'em', 'u', 'a'];

/**
 * Sanitizes HTML content with a strict whitelist.
 * Only allows bold, italic, underline, and link formatting.
 *
 * sanitize-html parses without jsdom. The previous isomorphic-dompurify
 * server build required jsdom, whose html-encoding-sniffer dependency
 * requires the ESM-only @exodus/bytes package from CommonJS. Vercel runs
 * the route with require(ESM) disabled, so importing it made
 * /resumes/[id] fail with ERR_REQUIRE_ESM before the page could render.
 *
 * @param dirty - The unsanitized HTML string
 * @returns Sanitized HTML string safe for rendering
 */
export function sanitizeHtml(dirty: string): string {
  return sanitize(dirty, {
    allowedTags: ALLOWED_TAGS,
    allowedAttributes: {
      a: ['href', 'target', 'rel'],
    },
    allowedSchemes: ['http', 'https', 'mailto', 'tel'],
    allowProtocolRelative: false,
  });
}
