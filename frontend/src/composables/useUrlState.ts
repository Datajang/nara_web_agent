// 검색 조건 ↔ URL 쿼리 (SPEC §7.3 URL 동기화, §7.11-4). 조건에 개인정보가 없어 공유해도 안전하다.
import type { LocationQuery, LocationQueryRaw } from 'vue-router'
import type { SearchQuery } from '@/api/types'

export type Match = 'all' | 'any'
export type Source = 'all' | 'regular' | 'prespec'
export type Status = 'open' | 'closed' | 'failed' | 'all'
export const STATUSES = ['open', 'closed', 'failed', 'all'] as const
export type Sort = 'notice_desc' | 'deadline_asc' | 'budget_desc'
export type Period = 7 | 14 | 30 | 60 | 90 | 'custom'

export interface SearchState {
  keywords: string[]
  title: string // 공고명 일부·전체 (띄어쓰기 무시)
  match: Match
  source: Source
  period: Period
  from: string
  to: string
  status: Status
  budgetMin: string // 만원
  budgetMax: string
  org: string
  sort: Sort
  view: 'cards' | 'table'
}

export const PERIODS = [7, 14, 30, 60, 90] as const
export const PAGE = 50
/** 최소 예산 기본값(만원): 1억 원 이상. 사용자가 비우면 금액 제한 없이 찾는다. */
export const DEFAULT_BUDGET_MIN = '10000'

export function defaultState(): SearchState {
  return {
    keywords: [],
    title: '',
    match: 'all',
    source: 'all',
    period: 14,
    from: '',
    to: '',
    status: 'open',
    budgetMin: DEFAULT_BUDGET_MIN,
    budgetMax: '',
    org: '',
    sort: 'notice_desc',
    view: 'cards',
  }
}

const one = (v: LocationQuery[string] | undefined) => (Array.isArray(v) ? v[0] : v) ?? ''
function pick<T extends string>(v: string, allowed: readonly T[], dflt: T): T {
  return (allowed as readonly string[]).includes(v) ? (v as T) : dflt
}

export function parseSearch(q: LocationQuery): SearchState {
  const s = defaultState()
  const kw = one(q.q)
  s.keywords = kw ? [...new Set(kw.split(',').map((k) => k.trim()).filter(Boolean))].slice(0, 10) : []
  s.title = one(q.title).slice(0, 200)
  s.match = pick(one(q.match), ['all', 'any'], 'all')
  s.source = pick(one(q.source), ['all', 'regular', 'prespec'], 'all')
  s.status = pick(one(q.status), STATUSES, 'open')
  s.sort = pick(one(q.sort), ['notice_desc', 'deadline_asc', 'budget_desc'], 'notice_desc')
  s.view = pick(one(q.view), ['cards', 'table'], 'cards')
  const from = one(q.from)
  const to = one(q.to)
  const days = Number(one(q.days))
  if (from && to) {
    s.period = 'custom'
    s.from = from
    s.to = to
  } else if ((PERIODS as readonly number[]).includes(days)) {
    s.period = days as Period
  }
  // bmin이 없으면 기본 1억, 비어 있으면(bmin=) 사용자가 지운 것이므로 제한 없음
  if ('bmin' in q) s.budgetMin = one(q.bmin).replace(/\D/g, '')
  s.budgetMax = one(q.bmax).replace(/\D/g, '')
  s.org = one(q.org).slice(0, 100)
  return s
}

/** 기본값과 같은 항목은 URL에 쓰지 않는다. */
export function toQuery(s: SearchState): LocationQueryRaw {
  const d = defaultState()
  const q: LocationQueryRaw = {}
  if (s.keywords.length) q.q = s.keywords.join(',')
  if (s.title.trim()) q.title = s.title.trim()
  if (s.match !== d.match) q.match = s.match
  if (s.source !== d.source) q.source = s.source
  if (s.period === 'custom' && s.from && s.to) {
    q.from = s.from
    q.to = s.to
  } else if (s.period !== 'custom' && s.period !== d.period) q.days = String(s.period)
  if (s.status !== d.status) q.status = s.status
  if (s.budgetMin !== d.budgetMin) q.bmin = s.budgetMin
  if (s.budgetMax) q.bmax = s.budgetMax
  if (s.org.trim()) q.org = s.org.trim()
  if (s.sort !== d.sort) q.sort = s.sort
  if (s.view !== d.view) q.view = s.view
  return q
}

/** 직접 선택 기간은 길이 제한이 없고, 시작일이 종료일보다 늦을 때만 보내기 전에 알린다 (2026-12-14).
 * 날짜는 YYYY-MM-DD라 문자열 비교가 곧 날짜 비교다. */
export function rangeReversed(s: SearchState): boolean {
  return s.period === 'custom' && !!s.from && !!s.to && s.from > s.to
}

export function toRequest(s: SearchState): Partial<SearchQuery> {
  const body: Partial<SearchQuery> = {
    keywords: s.keywords,
    match: s.match,
    source: s.source,
    status: s.status,
    sort: s.sort,
    limit: PAGE,
  }
  if (s.period === 'custom' && s.from && s.to) {
    body.from = s.from
    body.to = s.to
  } else {
    body.days = s.period === 'custom' ? 14 : s.period
  }
  if (Number(s.budgetMin) > 0) body.budget_min = Number(s.budgetMin) * 10_000
  if (s.budgetMax) body.budget_max = Number(s.budgetMax) * 10_000
  if (s.org.trim()) body.org = s.org.trim()
  if (s.title.trim()) body.title = s.title.trim()
  return body
}

/** 저장된 검색 조건(search_runs.query)에서 화면 조건을 만든다. */
export function fromRunQuery(query: Record<string, unknown>): SearchState {
  const s = defaultState()
  const kw = query.keywords
  if (Array.isArray(kw)) s.keywords = kw.map(String)
  if (query.match === 'any') s.match = 'any'
  if (query.source === 'regular' || query.source === 'prespec') s.source = query.source
  if (typeof query.status === 'string') s.status = pick(query.status, STATUSES, 'open')
  if (typeof query.sort === 'string') s.sort = pick(query.sort, ['notice_desc', 'deadline_asc', 'budget_desc'], 'notice_desc')
  if (typeof query.from === 'string' && typeof query.to === 'string') {
    s.period = 'custom'
    s.from = query.from
    s.to = query.to
  } else if ((PERIODS as readonly number[]).includes(Number(query.days))) {
    s.period = Number(query.days) as Period
  }
  s.budgetMin = '' // 저장된 조건에 없으면 당시처럼 제한 없음
  if (typeof query.budget_min === 'number') s.budgetMin = String(Math.round(query.budget_min / 10_000))
  if (typeof query.budget_max === 'number') s.budgetMax = String(Math.round(query.budget_max / 10_000))
  if (typeof query.org === 'string') s.org = query.org
  if (typeof query.title === 'string') s.title = query.title
  return s
}
