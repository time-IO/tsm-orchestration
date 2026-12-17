import { describe, expect, it } from 'vitest';
import { toUtcDatetime } from '@/utils/utcDatetime';

describe('toUtcDatetime', () => {
  it('interprets timezone-less picker values as UTC', () => {
    expect(toUtcDatetime('2026-12-08 00:00:00')).toBe('2026-12-08T00:00:00.000Z');
    expect(toUtcDatetime('2026-07-08T12:34:56')).toBe('2026-07-08T12:34:56.000Z');
  });

  it('preserves explicit timezone instants', () => {
    expect(toUtcDatetime('2026-12-08T00:00:00Z')).toBe('2026-12-08T00:00:00.000Z');
    expect(toUtcDatetime('2026-12-08T00:00:00+01:00')).toBe('2026-12-07T23:00:00.000Z');
  });

  it('rejects invalid input', () => {
    expect(() => toUtcDatetime('not a date')).toThrow(RangeError);
  });
});
