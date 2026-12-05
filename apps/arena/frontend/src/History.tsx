import { useEffect, useState } from 'react'
import { api, type RunSummary } from './api'
import { secs, usd, when } from './format'

export default function History({ onOpen }: { onOpen: (id: string) => void }) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .runs()
      .then(setRuns)
      .catch((e: Error) => setError(e.message))
  }, [])

  if (error) return <div className="error">{error}</div>
  if (!runs) return <p className="muted">Loading…</p>
  if (runs.length === 0)
    return <p className="empty">No runs yet. Run a query on the Compare tab.</p>

  return (
    <section>
      <table className="table">
        <thead>
          <tr>
            <th>When</th>
            <th>Query</th>
            <th>Category</th>
            <th>Source</th>
            <th className="num">Answered</th>
            <th className="num">Failed</th>
            <th className="num">Slowest</th>
            <th className="num">Cost</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.id} className="clickable" onClick={() => onOpen(r.id)}>
              <td className="muted nowrap">{when(r.created_at)}</td>
              <td>
                <a
                  href={`#/compare/${r.id}`}
                  onClick={(e) => e.stopPropagation()}
                >
                  {r.query}
                </a>
              </td>
              <td>{r.category ?? '—'}</td>
              <td>{r.source}</td>
              <td className="num">{r.ok}</td>
              <td className={r.failures ? 'num bad' : 'num'}>{r.failures}</td>
              <td className="num">{secs(r.slowest_s)}</td>
              <td className="num">{usd(r.cost_usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
