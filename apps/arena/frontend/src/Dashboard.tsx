import { useEffect, useState, type CSSProperties } from 'react'
import {
  api,
  CATEGORIES,
  providerColor,
  providerName,
  PROVIDERS,
  type Dashboard,
  type ProviderStats,
} from './api'
import { num, pct, secs, usd } from './format'

export default function DashboardView() {
  const [category, setCategory] = useState('')
  const [source, setSource] = useState('')
  const [data, setData] = useState<Dashboard | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .dashboard(category || null, source || null)
      .then((d) => {
        setData(d)
        setError(null)
      })
      .catch((e: Error) => setError(e.message))
  }, [category, source])

  const categories = Array.from(new Set([...CATEGORIES, ...(data?.categories ?? [])]))
  const stats = data
    ? PROVIDERS.map((p) => data.providers.find((s) => s.provider === p)).filter(
        (s): s is ProviderStats => s != null,
      )
    : []
  const attempted = stats.reduce((n, s) => n + s.calls, 0)
  const failed = stats.reduce((n, s) => n + (s.calls - s.ok), 0)
  const spend = stats.reduce((n, s) => n + s.total_cost_usd, 0)

  return (
    <section className="dashboard">
      <div className="filters">
        <label>
          Category
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label>
          Source
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">All</option>
            <option value="ui">Compare tab</option>
            <option value="batch">Batch runs</option>
          </select>
        </label>
      </div>

      {error && <div className="error">{error}</div>}
      {data && data.runs === 0 && (
        <p className="empty">
          No runs match these filters yet. Run a query on the Compare tab, or a batch
          with <code>uv run arena-batch queries/sample.csv</code>.
        </p>
      )}

      {data && data.runs > 0 && (
        <>
          <div className="tiles">
            <Tile label="Queries" value={String(data.runs)} />
            <Tile label="Provider calls" value={String(attempted)} />
            <Tile
              label="Failed calls"
              value={pct(attempted ? failed / attempted : null)}
              sub={`${failed} of ${attempted}`}
            />
            <Tile label="Spend" value={usd(spend, 2)} sub="estimated, all time in view" />
          </div>

          <div className="charts">
            <figure className="card">
              <figcaption>
                <h2>Latency</h2>
                <p className="muted">Median (dot) to 95th percentile, successful calls</p>
              </figcaption>
              <RangeChart
                rows={stats.map((s) => ({
                  provider: s.provider,
                  low: s.latency_p50_s,
                  high: s.latency_p95_s,
                }))}
                format={secs}
              />
            </figure>
            <figure className="card">
              <figcaption>
                <h2>Cost per query</h2>
                <p className="muted">Mean USD per successful call, from the pricing table</p>
              </figcaption>
              <BarChart
                rows={stats.map((s) => ({ provider: s.provider, value: s.cost_per_query_usd }))}
                format={(v) => usd(v)}
              />
            </figure>
            <figure className="card">
              <figcaption>
                <h2>Failure rate</h2>
                <p className="muted">Share of attempted calls that raised an error</p>
              </figcaption>
              <BarChart
                rows={stats.map((s) => ({ provider: s.provider, value: s.failure_rate }))}
                format={pct}
                max={1}
              />
            </figure>
          </div>

          <div className="card">
            <h2>Providers</h2>
            <div className="tablewrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Provider</th>
                    <th className="num">Calls</th>
                    <th className="num">Failed</th>
                    <th>Errors</th>
                    <th className="num">p50</th>
                    <th className="num">p95</th>
                    <th className="num">$/query</th>
                    <th className="num">$/result</th>
                    <th className="num">Results</th>
                    <th className="num">Empty</th>
                    <th className="num">Dated</th>
                    <th className="num">Snippet chars</th>
                    <th className="num">Unique URLs</th>
                    <th className="num">Month spend</th>
                  </tr>
                </thead>
                <tbody>
                  {stats.map((s) => (
                    <tr key={s.provider}>
                      <td className="nowrap">
                        <span className="swatch" style={{ background: providerColor(s.provider) }} />
                        {providerName(s.provider)}
                        {s.unavailable > 0 && s.calls === 0 && (
                          <span className="muted"> (no key)</span>
                        )}
                      </td>
                      <td className="num">{s.calls}</td>
                      <td className={s.failure_rate ? 'num bad' : 'num'}>{pct(s.failure_rate)}</td>
                      <td className="small">
                        {Object.entries(s.errors)
                          .map(([k, v]) => `${k} ×${v}`)
                          .join(', ') || '—'}
                        {s.skipped > 0 && (
                          <div className="muted">{s.skipped} skipped by budget</div>
                        )}
                      </td>
                      <td className="num">{secs(s.latency_p50_s)}</td>
                      <td className="num">{secs(s.latency_p95_s)}</td>
                      <td className="num">{usd(s.cost_per_query_usd)}</td>
                      <td className="num">{usd(s.cost_per_result_usd, 5)}</td>
                      <td className="num">{num(s.mean_results)}</td>
                      <td className="num">{pct(s.empty_rate)}</td>
                      <td className="num">{pct(s.dated_share)}</td>
                      <td className="num">{num(s.mean_snippet_len, 0)}</td>
                      <td className="num">{pct(data.overlap.unique_share[s.provider])}</td>
                      <td className="num">{usd(s.spent_this_month_usd, 2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted small">
              Costs are estimates from the SDK pricing table, not invoices. "Dated" is the
              share of results with a publish date. "Unique URLs" is the share of a
              provider's results that no other provider returned for the same query.
            </p>
          </div>

          <div className="card">
            <h2>Result overlap</h2>
            <p className="muted">
              Mean Jaccard overlap of result URLs for the same query. Low overlap means
              the providers find different pages.
            </p>
            <OverlapMatrix overlap={data.overlap} />
          </div>
        </>
      )}
    </section>
  )
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="tile">
      <div className="tilelabel">{label}</div>
      <div className="tilevalue">{value}</div>
      {sub && <div className="muted small">{sub}</div>}
    </div>
  )
}

const ROW = 32
const LABEL_W = 96
const VALUE_W = 72
const WIDTH = 420

function niceMax(v: number) {
  if (v <= 0) return 1
  const p = 10 ** Math.floor(Math.log10(v))
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v) ?? v
}

function BarChart({
  rows,
  format,
  max,
}: {
  rows: { provider: string; value: number | null }[]
  format: (v: number | null) => string
  max?: number
}) {
  const top = max ?? niceMax(Math.max(0, ...rows.map((r) => r.value ?? 0)))
  const plot = WIDTH - LABEL_W - VALUE_W
  const x = (v: number) => (v / top) * plot
  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${rows.length * ROW + 8}`}
      className="chart"
      role="img"
      aria-label={rows.map((r) => `${providerName(r.provider)} ${format(r.value)}`).join(', ')}
    >
      <line x1={LABEL_W} x2={LABEL_W} y1={0} y2={rows.length * ROW} className="axis" />
      {rows.map((r, i) => {
        const y = i * ROW + ROW / 2
        const w = r.value == null ? 0 : Math.max(x(r.value), r.value > 0 ? 2 : 0)
        return (
          <g key={r.provider} className="mark">
            <title>{`${providerName(r.provider)}: ${format(r.value)}`}</title>
            <rect x={0} y={i * ROW} width={WIDTH} height={ROW} className="hit" />
            <text x={LABEL_W - 8} y={y + 4} textAnchor="end" className="label">
              {providerName(r.provider)}
            </text>
            {w > 0 && (
              <rect
                x={LABEL_W}
                y={y - 7}
                width={w}
                height={14}
                rx={4}
                fill={providerColor(r.provider)}
              />
            )}
            <text x={LABEL_W + w + 6} y={y + 4} className="value">
              {r.value == null ? 'no data' : format(r.value)}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

function RangeChart({
  rows,
  format,
}: {
  rows: { provider: string; low: number | null; high: number | null }[]
  format: (v: number | null) => string
}) {
  const top = niceMax(Math.max(0, ...rows.map((r) => r.high ?? r.low ?? 0)))
  const plot = WIDTH - LABEL_W - VALUE_W
  const x = (v: number) => LABEL_W + (v / top) * plot
  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${rows.length * ROW + 8}`}
      className="chart"
      role="img"
      aria-label={rows
        .map((r) => `${providerName(r.provider)} median ${format(r.low)}, p95 ${format(r.high)}`)
        .join(', ')}
    >
      <line x1={LABEL_W} x2={LABEL_W} y1={0} y2={rows.length * ROW} className="axis" />
      {rows.map((r, i) => {
        const y = i * ROW + ROW / 2
        const color = providerColor(r.provider)
        return (
          <g key={r.provider} className="mark">
            <title>{`${providerName(r.provider)}: median ${format(r.low)}, p95 ${format(r.high)}`}</title>
            <rect x={0} y={i * ROW} width={WIDTH} height={ROW} className="hit" />
            <text x={LABEL_W - 8} y={y + 4} textAnchor="end" className="label">
              {providerName(r.provider)}
            </text>
            {r.low != null && r.high != null && (
              <>
                <line x1={x(r.low)} x2={x(r.high)} y1={y} y2={y} stroke={color} strokeWidth={2} />
                <line x1={x(r.high)} x2={x(r.high)} y1={y - 5} y2={y + 5} stroke={color} strokeWidth={2} />
                <circle cx={x(r.low)} cy={y} r={5} fill={color} className="dot" />
              </>
            )}
            <text x={(r.high != null ? x(r.high) : LABEL_W) + 8} y={y + 4} className="value">
              {r.low == null ? 'no data' : format(r.low)}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

function OverlapMatrix({ overlap }: { overlap: Dashboard['overlap'] }) {
  const names = PROVIDERS.filter((p) => overlap.providers.includes(p))
  return (
    <div className="tablewrap">
      <table className="matrix">
        <thead>
          <tr>
            <th />
            {names.map((p) => (
              <th key={p}>{providerName(p)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {names.map((a) => (
            <tr key={a}>
              <th>{providerName(a)}</th>
              {names.map((b) => {
                const v = a === b ? null : overlap.jaccard[a]?.[b]
                return (
                  <td
                    key={b}
                    className={a === b ? 'diag' : v == null ? 'none' : v > 0.5 ? 'hi' : ''}
                    style={
                      v != null
                        ? ({ '--level': Math.round(v * 100) } as CSSProperties)
                        : undefined
                    }
                    title={a === b ? '' : `${providerName(a)} vs ${providerName(b)}: ${pct(v)}`}
                  >
                    {a === b ? '' : pct(v)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
