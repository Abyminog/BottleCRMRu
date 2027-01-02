export function closedAccess() {
  return ['1', 'true'].includes((process.env.CLOSED_ACCESS ?? '').trim().toLowerCase());
}
