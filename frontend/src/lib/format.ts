export const errorText = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong.'

export const when = (seconds: number) =>
  new Date(seconds * 1000).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

const relativeFormat = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
/** "2 minutes ago", "in 29 days". */
export function relative(seconds: number, now = Date.now() / 1000): string {
  const delta = seconds - now
  const [size, unit] = ([[86400, 'day'], [3600, 'hour'], [60, 'minute']] as const).find(([length]) => Math.abs(delta) >= length) ?? [1, 'second']
  return relativeFormat.format(Math.trunc(delta / size), unit)
}
