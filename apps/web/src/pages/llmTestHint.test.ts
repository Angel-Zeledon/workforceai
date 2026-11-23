import { describe, expect, it } from 'vitest';
import { llmFixKind } from './llmTestHint';

describe('llmFixKind', () => {
  it.each([
    ['Error code: 401 - invalid x-api-key', 'auth'],
    ['Incorrect API key provided: sk-abc', 'auth'],
    ['Error code: 404 - model: claude-x not found', 'model'],
    ['Connection error: [Errno 11001] getaddrinfo failed (could not resolve host)', 'network'],
    ['Request timed out', 'network'],
    ['429 rate limit exceeded', 'limit'],
    ['You exceeded your current quota, check billing', 'limit'],
    ['something odd', 'other'],
    [null, 'other'],
  ] as const)('%s -> %s', (text, kind) => {
    expect(llmFixKind(text)).toBe(kind);
  });
});
