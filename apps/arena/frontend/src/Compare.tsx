import { useEffect, useState, type FormEvent } from 'react'
import {
  api,
  CATEGORIES,
  providerColor,
  providerName,
  PROVIDERS,
  type Column,
  type Run,
} from './api'
import { secs, usd, when } from './format'

interface Props {
  runId: string | null
  onRun: (id: string) => void
}

const STATUS_TEXT: Record<Column['status'], string> = {
  ok: 'OK',
  error: 'Failed',
  skipped: 'Skipped',
  unavailable: 'No key',
}

export default function Compare({ runId, onRun }: Props) {
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('')
  const [run, setRun] = useState<Run | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!runId || run?.id === runId) return
    api
      .run(runId)
      .then((r) => {
        setRun(r)
        setQuery(r.query)
        setCategory(r.category ?? '')
      })
      .catch((e: Error) => setError(e.message))
  }, [runId, run?.id])

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!query.trim() || loading) return
    setLoading(true)
    setError(null)
    try {
      const r = await api.createRun(query.trim(), category || null)
      setRun(r)
      onRun(r.id)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  const fastest = run
    ? Math.min(
        ...run.columns
          .filter((c) => c.status === 'ok' && c.latency_s != null)
          .map((c) => c.latency_s as number),
      )
    : null

  return (
    <section>
      <form className="searchbar" onSubmit={submit}>
        <input
          className="query"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search every provider at once…"
          aria-label="Query"
          autoFocus
        />
        <select
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          aria-label="Category"
        >
          <option value="">No category</option>
          {CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <button className="primary" disabled={loading || !query.trim()}>
          {loading ? 'Searching…' : 'Run'}
        </button>
      </form>

      {error && <div className="error">{error}</div>}

      {!run && !loading && (
        <p className="empty">
          Each query goes to every provider in parallel. Results, latency, cost and
          failures are recorded for the dashboard.
        </p>
      )}

      {run && (
        <>
          <div className="runmeta">
            <strong>{run.query}</strong>
            {run.category && <span className="chip">{run.category}</span>}
            <span className="muted">{when(run.created_at)}</span>
            <span className="muted">
              total {usd(run.columns.reduce((s, c) => s + (c.cost_usd ?? 0), 0))}
            </span>
          </div>
          <div className={loading ? 'columns stale' : 'columns'}>
            {[...run.columns]
              .sort(
                (a, b) =>
                  PROVIDERS.indexOf(a.provider as (typeof PROVIDERS)[number]) -
                  PROVIDERS.indexOf(b.provider as (typeof PROVIDERS)[number]),
              )
              .map((c) => (
              <ProviderColumn
                key={c.provider}
                column={c}
                fastest={c.latency_s != null && c.latency_s === fastest}
              />
            ))}
          </div>
        </>
      )}
    </section>
  )
}

function ProviderColumn({ column: c, fastest }: { column: Column; fastest: boolean }) {
  return (
    <article className="col" aria-label={providerName(c.provider)}>
      <header className="colhead">
        <div className="colname">
          <span className="swatch" style={{ background: providerColor(c.provider) }} />
          {providerName(c.provider)}
          <span className={`status status-${c.status}`}>{STATUS_TEXT[c.status]}</span>
        </div>
        <dl className="metrics">
          <div>
            <dt>Latency</dt>
            <dd>
              {secs(c.latency_s)}
              {fastest && <span className="tag">fastest</span>}
            </dd>
          </div>
          <div>
            <dt>Cost</dt>
            <dd title={c.cost_exact === false ? 'Estimated from the pricing table' : ''}>
              {usd(c.cost_usd)}
              {c.cost_exact === false && c.cost_usd != null && '*'}
            </dd>
          </div>
          <div>
            <dt>Results</dt>
            <dd>{c.status === 'ok' ? c.result_count : '—'}</dd>
          </div>
        </dl>
      </header>
      {c.status !== 'ok' ? (
        <div className="colerror">
          <div className="errclass">
            {c.error_class ?? STATUS_TEXT[c.status]}
            {c.http_status != null && ` (HTTP ${c.http_status})`}
          </div>
          {c.error_message && <div className="errmsg">{c.error_message}</div>}
        </div>
      ) : c.results.length === 0 ? (
        <div className="colerror">No results returned.</div>
      ) : (
        <ol className="results">
          {c.results.map((r) => (
            <li key={r.rank}>
              <a href={r.url} target="_blank" rel="noreferrer" className="rtitle">
                {r.title || r.url}
              </a>
              <div className="rdomain">
                {r.domain}
                {r.published_date && ` · ${r.published_date.slice(0, 10)}`}
              </div>
              {r.snippet && <p className="rsnippet">{r.snippet}</p>}
            </li>
          ))}
        </ol>
      )}
    </article>
  )
}
