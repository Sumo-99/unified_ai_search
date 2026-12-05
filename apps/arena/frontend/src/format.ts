export const usd = (v: number | null | undefined, digits = 4) =>
  v == null ? '—' : `$${v.toFixed(digits)}`

export const secs = (v: number | null | undefined) =>
  v == null ? '—' : `${v.toFixed(2)} s`

export const pct = (v: number | null | undefined) =>
  v == null ? '—' : `${Math.round(v * 100)}%`

export const num = (v: number | null | undefined, digits = 1) =>
  v == null ? '—' : v.toFixed(digits)

export const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
