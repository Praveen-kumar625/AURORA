// Praveen Kumar Jayswal
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { isAuthorized, proxy } from '../proxy';

function request(authorization?: string): NextRequest {
  return new NextRequest('http://localhost:3000/dashboard', {
    headers: authorization ? { authorization } : {},
  });
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe('optional UI Basic gate', () => {
  it('is off when no credentials are configured', () => {
    expect(isAuthorized(request())).toBe(true);
  });

  it('rejects missing and wrong credentials when configured', () => {
    vi.stubEnv('AURORA_UI_USER', 'praveen');
    vi.stubEnv('AURORA_UI_PASSWORD', 'correct horse');
    expect(isAuthorized(request())).toBe(false);
    expect(isAuthorized(request(`Basic ${btoa('praveen:wrong')}`))).toBe(false);
    expect(proxy(request()).status).toBe(401);
  });

  it('accepts the configured credentials, colon in password included', () => {
    vi.stubEnv('AURORA_UI_USER', 'praveen');
    vi.stubEnv('AURORA_UI_PASSWORD', 'a:b:c');
    expect(isAuthorized(request(`Basic ${btoa('praveen:a:b:c')}`))).toBe(true);
  });
});
