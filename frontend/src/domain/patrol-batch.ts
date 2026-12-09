import type { EntryRow } from '@/data/types'

// 巡检路线「批量登记廊道待办」领域规则（纯计算，不碰存储）。
// 术语约定：
// - 原路线号 routeNo：巡检路线原单上的登记编号，如 RT-B051 / RT-B052。
// - 廊道原号 corridorNo：廊道段落原号，如 S-A / S-X / S-B。
// - 巡查时段 period：模拟巡查时段，如 T01 / T02；跨时段结果不得互相顶替。
// - 廊道上报号 reportNo：廊道实际上报台账里的原号，如 CR-T01-RT-B051-S-X。

export const STORE_KEYS = {
  batch: 'patrolBatch',
  todo: 'patrolTodo',
  report: 'corridorReport',
  coverage: 'patrolCoverage',
  state: 'patrolState',
} as const

export const DEFAULT_PERIOD = 'T01'
export const TODO_OPEN_STATUS = '待办理'
export const BATCH_REGISTERED_STATUS = '已登记'
export const COVERAGE_CONFIRMED_STATUS = '已确认'

// 台账里这些状态都算「实际已上报」，可作为覆盖依据。
export const REPORTED_STATUSES = new Set(['已上报', '已确认'])

export type PatrolBatchRecord = EntryRow & {
  batchNo: string
  signature: string
  period: string
  routeIdsJson: string
  routeNosJson: string
  routeNosText: string
  todoNosJson: string
  todoCount: number
  status: string
  operator: string
  createdAt: string
}

export type PatrolTodoRecord = EntryRow & {
  todoNo: string
  dedupKey: string
  batchNo: string
  period: string
  routeId: number
  routeNo: string
  routeName: string
  corridorNo: string
  status: string
  createdAt: string
}

export type CorridorReportRecord = EntryRow & {
  reportNo: string
  corridorNo: string
  period: string
  routeNo: string
  routeName: string
  party: string
  reporter: string
  reportedAt: string
  status: string
  source: string
  note: string
}

export type PatrolCoverageRecord = EntryRow & {
  coverageKey: string
  routeId: number
  routeNo: string
  routeName: string
  period: string
  batchNo: string
  corridorNosText: string
  reportNosText: string
  itemsJson: string
  confirmedAt: string
  status: string
}

export type CoverageItem = {
  corridorNo: string
  kind: '公共段' | '独有段'
  satisfied: boolean
  basis: string
  reportNo: string
  sourceRouteNo: string
  sourceParty: string
  message: string
  otherPeriodHints: string[]
}

export type CoverageEvaluation = {
  routeId: number
  routeNo: string
  routeName: string
  period: string
  items: CoverageItem[]
  blockers: string[]
  allSatisfied: boolean
}

export function routeNoOf(route: EntryRow): string {
  return String(route['登记编号'] ?? route['路线编号'] ?? route.id ?? '').trim()
}

export function routeNameOf(route: EntryRow): string {
  return String(route['路线名称'] ?? '').trim()
}

export function periodOf(row: EntryRow | undefined, fallback = DEFAULT_PERIOD): string {
  const value = row?.['currentPeriod']
  return typeof value === 'string' && value.trim() ? value.trim() : fallback
}

/** 从路线行解析它覆盖的廊道原号，兼容「S-A、S-X」「S-A, S-X」等写法。 */
export function parseCorridorNos(route: EntryRow): string[] {
  const texts: string[] = []
  const explicit = route['廊道原号']
  if (typeof explicit === 'string' && explicit.trim()) texts.push(explicit)
  const covered = String(route['覆盖区段'] ?? '')
  if (covered.trim()) texts.push(covered)

  const found = new Set<string>()
  for (const text of texts) {
    // 廊道原号形如 S-A / S-X1 / CW-01；统一连字符与大写。
    const matches = text.match(/[A-Za-z]{1,6}[-–—][A-Za-z0-9]{1,8}/g)
    if (matches) {
      for (const match of matches) {
        found.add(match.replace(/[–—]/g, '-').toUpperCase())
      }
    }
  }
  if (found.size === 0) {
    covered
      .split(/[、,，;；/|\s]+/)
      .map((token) => token.trim().toUpperCase())
      .filter(Boolean)
      .forEach((token) => found.add(token))
  }
  return [...found]
}

/** 统计每条廊道被哪些原路线覆盖：被两条及以上路线覆盖即公共段，否则为独有段。 */
export function corridorKindMap(
  routes: EntryRow[],
): Map<string, { kind: '公共段' | '独有段'; routeNos: string[] }> {
  const owners = new Map<string, Set<string>>()
  for (const route of routes) {
    const routeNo = routeNoOf(route)
    if (!routeNo) continue
    for (const corridorNo of parseCorridorNos(route)) {
      if (!owners.has(corridorNo)) owners.set(corridorNo, new Set())
      owners.get(corridorNo)!.add(routeNo)
    }
  }
  const result = new Map<string, { kind: '公共段' | '独有段'; routeNos: string[] }>()
  for (const [corridorNo, routeSet] of owners) {
    const routeNos = [...routeSet]
    result.set(corridorNo, { kind: routeNos.length > 1 ? '公共段' : '独有段', routeNos })
  }
  return result
}

export function batchSignature(period: string, routeNos: string[]): string {
  return `BATCH|${period.trim()}|${[...routeNos].map((item) => item.trim()).sort().join('+')}`
}

export function todoDedupKey(period: string, routeNo: string, corridorNo: string): string {
  return `TODO|${period.trim()}|${routeNo.trim()}|${corridorNo.trim()}`
}

export function todoNoOf(period: string, routeNo: string, corridorNo: string): string {
  return `TD-${period.trim()}-${routeNo.trim()}-${corridorNo.trim()}`
}

export function batchNoOf(period: string, sequence: number): string {
  return `PB-${period.trim()}-${String(sequence).padStart(3, '0')}`
}

export function parseJsonArray(value: unknown): string[] {
  if (Array.isArray(value)) return value.map((item) => String(item))
  if (typeof value !== 'string' || !value.trim()) return []
  try {
    const parsed = JSON.parse(value)
    return Array.isArray(parsed) ? parsed.map((item) => String(item)) : []
  } catch {
    return []
  }
}

export function maxRowId(rows: EntryRow[]): number {
  return rows.reduce((max, row) => Math.max(max, Number(row.id) || 0), 0)
}

function pickLatestReport(reports: CorridorReportRecord[]): CorridorReportRecord | undefined {
  return [...reports].sort((a, b) => (Number(b.id) || 0) - (Number(a.id) || 0))[0]
}

function isCoBatch(
  batches: PatrolBatchRecord[],
  period: string,
  routeNoA: string,
  routeNoB: string,
): boolean {
  return batches.some((batch) => {
    if (batch.period !== period) return false
    const routeNos = parseJsonArray(batch.routeNosJson)
    return routeNos.includes(routeNoA) && routeNos.includes(routeNoB)
  })
}

/**
 * 评估一条原路线在指定时段的覆盖依据。
 * 规则：
 * 1. 只认同一时段 T01 的实际上报；T02 等同名记录不能顶替。
 * 2. 独有段必须由本路线自己上报，不能用公共段或他人结果补。
 * 3. 公共段若本路线无上报，可采用「本批」内同时段伙伴路线的同廊道上报，并记录来源原号。
 */
export function evaluateRouteCoverage(
  route: EntryRow,
  period: string,
  routes: EntryRow[],
  reports: CorridorReportRecord[],
  batches: PatrolBatchRecord[],
): CoverageEvaluation {
  const routeId = Number(route.id) || 0
  const routeNo = routeNoOf(route)
  const routeName = routeNameOf(route)
  const kindMap = corridorKindMap(routes)
  const p = period.trim()

  const items: CoverageItem[] = parseCorridorNos(route).map((corridorNo) => {
    const kindInfo = kindMap.get(corridorNo)
    const kind: '公共段' | '独有段' = kindInfo?.kind ?? '独有段'

    const ownReports = reports.filter(
      (report) =>
        report.corridorNo === corridorNo &&
        report.period === p &&
        report.routeNo === routeNo &&
        REPORTED_STATUSES.has(String(report.status)),
    )
    const own = pickLatestReport(ownReports)
    if (own) {
      return {
        corridorNo,
        kind,
        satisfied: true,
        basis: '本路线在本时段实际上报',
        reportNo: own.reportNo,
        sourceRouteNo: routeNo,
        sourceParty: String(own.party ?? ''),
        message: `采用本路线上报号 ${own.reportNo}`,
        otherPeriodHints: [],
      }
    }

    const samePeriodShared = reports.filter(
      (report) =>
        report.corridorNo === corridorNo &&
        report.period === p &&
        report.routeNo !== routeNo &&
        REPORTED_STATUSES.has(String(report.status)),
    )
    const adopted = samePeriodShared.find((report) =>
      isCoBatch(batches, p, routeNo, String(report.routeNo)),
    )
    if (adopted && kind === '公共段') {
      return {
        corridorNo,
        kind,
        satisfied: true,
        basis: '采用本批同段公共结果',
        reportNo: adopted.reportNo,
        sourceRouteNo: String(adopted.routeNo),
        sourceParty: String(adopted.party ?? ''),
        message: `首次确认采用本批 ${adopted.sourceRouteNo ?? adopted.routeNo} 的公共段上报号 ${adopted.reportNo}`,
        otherPeriodHints: [],
      }
    }

    const otherPeriod = reports.filter(
      (report) => report.corridorNo === corridorNo && report.period !== p,
    )
    const hints = otherPeriod.map(
      (report) => `${report.period} 时段有同名廊道已上报 ${report.reportNo}`,
    )
    let message: string
    if (kind === '独有段') {
      message = `独有廊道 ${corridorNo} 必须由本路线 ${routeNo} 在 ${p} 实际办理上报，不能用公共段或其他时段结果补`
    } else if (samePeriodShared.length > 0) {
      message = `公共廊道 ${corridorNo} 在 ${p} 有其他路线上报，但与本路线不在同一登记批次，不能直接采用`
    } else {
      message = `廊道 ${corridorNo} 在巡查时段 ${p} 尚未办理上报`
    }
    if (hints.length > 0) {
      message += `；${hints.join('；')}，另一时段结果不能顶替本批`
    }
    return {
      corridorNo,
      kind,
      satisfied: false,
      basis: '',
      reportNo: '',
      sourceRouteNo: '',
      sourceParty: '',
      message,
      otherPeriodHints: hints,
    }
  })

  const blockers = items.filter((item) => !item.satisfied).map((item) => item.message)
  return { routeId, routeNo, routeName, period: p, items, blockers, allSatisfied: blockers.length === 0 }
}

export function findBatchForRoute(
  batches: PatrolBatchRecord[],
  period: string,
  routeNo: string,
): PatrolBatchRecord | undefined {
  return [...batches]
    .reverse()
    .find(
      (batch) =>
        batch.period === period && parseJsonArray(batch.routeNosJson).includes(routeNo),
    )
}

export function formatCoverageMessage(evaluation: CoverageEvaluation): string {
  const used = evaluation.items
    .filter((item) => item.satisfied)
    .map((item) => `${item.corridorNo}←${item.reportNo}（${item.basis}${
      item.sourceRouteNo && item.sourceRouteNo !== evaluation.routeNo
        ? `，来源 ${item.sourceRouteNo}`
        : ''
    }）`)
  return `路线 ${evaluation.routeNo}（${evaluation.routeName}）已核对 ${evaluation.period} 覆盖依据并在原路线单独确认：${used.join('；')}`
}
