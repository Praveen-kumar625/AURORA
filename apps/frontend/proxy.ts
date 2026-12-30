// Praveen Kumar Jayswal
/**
 * Optional HTTP Basic gate for the whole UI (single-user deployments).
 *
 * AURORA has no user accounts. On a public host anyone with the URL can open
 * the app, read resumes and spend the saved LLM key. Set AURORA_UI_USER and
 * AURORA_UI_PASSWORD on the frontend server to require those credentials for
 * every page and API call. Unset (the default) the gate is off, so local
 * development and existing deployments are unchanged until the operator
 * opts in. Pair it with AURORA_ACCESS_TOKEN on the backend so the API cannot
 * be reached directly either. The PDF renderer presents the same credentials
 * when it loads print pages (see apps/backend/app/pdf.py).
 */
import { NextResponse, type NextRequest } from 'next/server';

function timingSafeEqual(a: string, b: string): boolean {
  let diff = a.length ^ b.length;
  const length = Math.max(a.length, b.length);
  for (let i = 0; i < length; i++) {
    diff |= (a.charCodeAt(i) || 0) ^ (b.charCodeAt(i) || 0);
  }
  return diff === 0;
}

export function isAuthorized(request: NextRequest): boolean {
  const user = process.env.AURORA_UI_USER;
  const password = process.env.AURORA_UI_PASSWORD;
  if (!user || !password) return true;
  const header = request.headers.get('authorization') ?? '';
  if (!header.toLowerCase().startsWith('basic ')) return false;
  let decoded: string;
  try {
    decoded = atob(header.slice(6).trim());
  } catch {
    return false;
  }
  const separator = decoded.indexOf(':');
  if (separator < 0) return false;
  return (
    timingSafeEqual(decoded.slice(0, separator), user) &&
    timingSafeEqual(decoded.slice(separator + 1), password)
  );
}

export function proxy(request: NextRequest) {
  if (isAuthorized(request)) return NextResponse.next();
  return new NextResponse('Authentication required.', {
    status: 401,
    headers: { 'WWW-Authenticate': 'Basic realm="AURORA", charset="UTF-8"' },
  });
}

export const config = {
  // Everything except Next's own static assets and the favicon; pages, API
  // proxy calls and print routes are all gated.
  matcher: ['/((?!_next/static|_next/image|favicon.ico).*)'],
};
