export type CallStatus = 'ok' | 'error' | 'skipped' | 'unavailable'

export interface ResultItem {
  rank: number
  title: string | null
  url: string
  domain: string | null
  snippet: string | null
  published_date: string | null
  score: number | null
}

export interface Column {
  provider: string
  status: CallStatus
  result_count: number
  latency_s: number | null
  cost_usd: number | null
  cost_exact: boolean | null
  request_id: string | null
  error_class: string | null
  error_message: string | null
  http_status: number | null
  results: ResultItem[]
}

export interface Run {
  id: string
  query: string
  category: string | null
  source: string
  created_at: string
  columns: Column[]
}

export interface RunSummary {
  id: string
  query: string
  category: string | null
  created_at: string
  source: string
  cost_usd: number
  ok: number
  failures: number
  slowest_s: number | null
}

export interface ProviderStats {
  provider: string
  calls: number
  ok: number
  skipped: number
  unavailable: number
  failure_rate: number | null
  errors: Record<string, number>
  latency_p50_s: number | null
  latency_p95_s: number | null
  latency_max_s: number | null
  cost_per_query_usd: number | null
  cost_per_result_usd: number | null
  total_cost_usd: number
  mean_results: number | null
  empty_rate: number | null
  mean_snippet_len: number | null
  dated_share: number | null
  spent_this_month_usd: number
}

export interface Dashboard {
  runs: number
  category: string | null
  source: string | null
  categories: string[]
  providers: ProviderStats[]
  overlap: {
    providers: string[]
    jaccard: Record<string, Record<string, number | null>>
    unique_share: Record<string, number | null>
  }
}

export interface Health {
  providers: Record<string, string | null>
  budget: {
    monthly_usd: number | null
    spent_usd: number
    per_provider_usd: Record<string, number>
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail =
        typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      // keep statusText
    }
    throw new Error(detail || `HTTP ${res.status}`)
  }
  return (await res.json()) as T
}

const qs = (params: Record<string, string | null>) => {
  const entries = Object.entries(params).filter(([, v]) => v)
  return entries.length
    ? `?${new URLSearchParams(entries as [string, string][]).toString()}`
    : ''
}

export const api = {
  health: () => request<Health>('/api/health'),
  createRun: (query: string, category: string | null) =>
    request<Run>('/api/runs', {
      method: 'POST',
      body: JSON.stringify({ query, category }),
    }),
  run: (id: string) => request<Run>(`/api/runs/${id}`),
  runs: () => request<RunSummary[]>('/api/runs?limit=200'),
  dashboard: (category: string | null, source: string | null) =>
    request<Dashboard>(`/api/dashboard${qs({ category, source })}`),
}

// Fixed order = fixed colour slot per provider, so a filter never repaints one.
export const PROVIDERS = ['tavily', 'exa', 'parallel', 'you', 'firecrawl'] as const

export const PROVIDER_NAMES: Record<string, string> = {
  tavily: 'Tavily',
  exa: 'Exa',
  parallel: 'Parallel',
  you: 'You.com',
  firecrawl: 'Firecrawl',
}

export const providerName = (p: string | null | undefined) =>
  p ? (PROVIDER_NAMES[p] ?? p) : '—'

export const providerColor = (p: string) => {
  const i = PROVIDERS.indexOf(p as (typeof PROVIDERS)[number])
  return `var(--series-${i >= 0 ? i + 1 : 8})`
}

export const CATEGORIES = [
  'news',
  'technical',
  'local',
  'research',
  'shopping',
  'companies',
  'general',
]
