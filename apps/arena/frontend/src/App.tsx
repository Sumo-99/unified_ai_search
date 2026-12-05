import { useCallback, useEffect, useState } from 'react'
import { api, providerName, type Health } from './api'
import Compare from './Compare'
import DashboardView from './Dashboard'
import History from './History'
import { usd } from './format'

type Tab = 'compare' | 'dashboard' | 'history'

interface Route {
  tab: Tab
  runId: string | null
}

// Hash routes: #/compare, #/compare/<run id>, #/dashboard, #/history
const parse = (hash: string): Route => {
  const [, tab, runId] = hash.replace(/^#/, '').split('/')
  if (tab === 'dashboard' || tab === 'history') return { tab, runId: null }
  return { tab: 'compare', runId: runId || null }
}

export default function App() {
  const [route, setRoute] = useState<Route>(() => parse(window.location.hash))
  const [health, setHealth] = useState<Health | null>(null)

  useEffect(() => {
    const onHash = () => setRoute(parse(window.location.hash))
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  const refreshHealth = useCallback(() => {
    api.health().then(setHealth).catch(() => setHealth(null))
  }, [])
  useEffect(refreshHealth, [refreshHealth])

  const go = (hash: string) => {
    window.location.hash = hash
  }

  const missing = health
    ? Object.entries(health.providers).filter(([, why]) => why)
    : []

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">Search Arena</div>
        <nav className="tabs" aria-label="Views">
          {(['compare', 'dashboard', 'history'] as Tab[]).map((t) => (
            <button
              key={t}
              className={route.tab === t ? 'tab active' : 'tab'}
              aria-current={route.tab === t ? 'page' : undefined}
              onClick={() => go(`/${t}`)}
            >
              {t === 'compare' ? 'Compare' : t === 'dashboard' ? 'Dashboard' : 'History'}
            </button>
          ))}
        </nav>
        {health && (
          <div className="budget" title="Spend recorded this calendar month">
            {usd(health.budget.spent_usd, 2)} spent
            {health.budget.monthly_usd != null &&
              ` of ${usd(health.budget.monthly_usd, 2)} this month`}
          </div>
        )}
      </header>

      {missing.length > 0 && (
        <div className="notice">
          No API key for {missing.map(([p]) => providerName(p)).join(', ')}. Those
          providers are shown as unavailable; set their keys and restart the
          backend.
        </div>
      )}

      <main>
        {route.tab === 'compare' && (
          <Compare
            runId={route.runId}
            onRun={(id) => {
              go(`/compare/${id}`)
              refreshHealth()
            }}
          />
        )}
        {route.tab === 'dashboard' && <DashboardView />}
        {route.tab === 'history' && (
          <History onOpen={(id) => go(`/compare/${id}`)} />
        )}
      </main>
    </div>
  )
}
