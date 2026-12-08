/**
 * Serialize date-filter input as UTC. Timezone-less picker values are UTC,
 * not browser-local time; explicit offsets retain their original instant.
 */
export function toUtcDatetime(value: string): string {
  const timestamp = value.trim().replace(' ', 'T');
  const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(timestamp);
  return new Date(hasTimezone ? timestamp : `${timestamp}Z`).toISOString();
}
