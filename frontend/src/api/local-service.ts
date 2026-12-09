import { MODULE_BY_KEY } from '@/data/modules'
import { allRows, listRows, resetRows, saveRows } from '@/data/local-store'
import type { ActionResult, EntryRow, ModuleMeta, OverviewResult, PageResult } from '@/data/types'
import { domainFor } from '@/domain'
import {
  BATCH_REGISTERED_STATUS,
  COVERAGE_CONFIRMED_STATUS,
  DEFAULT_PERIOD,
  REPORTED_STATUSES,
  STORE_KEYS,
  TODO_OPEN_STATUS,
  batchNoOf,
  batchSignature,
  evaluateRouteCoverage,
  findBatchForRoute,
  formatCoverageMessage,
  maxRowId,
  parseCorridorNos,
  parseJsonArray,
  routeNoOf,
  routeNameOf,
  todoDedupKey,
  todoNoOf,
  type CorridorReportRecord,
  type CoverageEvaluation,
  type PatrolBatchRecord,
  type PatrolCoverageRecord,
  type PatrolTodoRecord,
} from '@/domain/patrol-batch'

// 会写进数据的「往回走」动作：命中就把这条记录标成异常态，看板上能一眼看出来。
const NEGATIVE_ACTIONS = ['撤回', '撤销', '作废', '拒绝', '驳回', '停用', '忽略', '下线', '回滚']

export function moduleMeta(key: string): ModuleMeta {
  const meta = MODULE_BY_KEY.get(key)
  if (!meta) {
    throw new Error(`没有登记名为 ${key} 的业务模块`)
  }
  return meta
}

export function filterRows(rows: EntryRow[], filters: Record<string, string>): EntryRow[] {
  const pairs = Object.entries(filters).filter(([, value]) => value.trim() !== '')
  if (pairs.length === 0) {
    return rows
  }
  return rows.filter((row) =>
    pairs.every(([field, value]) => String(row[field] ?? '').includes(value.trim())),
  )
}

export function listEntries(key: string, filters: Record<string, string> = {}): PageResult {
  const matched = filterRows(listRows(key), filters)
  return { items: matched, total: matched.length, page: 1, size: matched.length }
}

export function createEntry(key: string, values: Record<string, string>): ActionResult {
  const meta = moduleMeta(key)
  const missing = domainFor(key).validate(values)
  if (missing.length) {
    return { ok: false, message: `缺少必填字段：${missing.join('、')}` }
  }
  const rows = listRows(key)
  const id = Math.max(0, ...rows.map((row) => Number(row.id) || 0)) + 1
  const entry: EntryRow = {
    id,
    ...Object.fromEntries(meta.fields.map((field) => [field, values[field]?.trim() ?? ''])),
    status: meta.statuses[0],
    pending: true,
    abnormal: false,
  }
  saveRows(key, [...rows, entry])
  return { ok: true, message: `${meta.entity}已登记` }
}

export function runAction(key: string, id: number, action: string): ActionResult {
  // 巡检路线的「确认记录」必须先核对本时段廊道覆盖依据（含跨路线公共段采用规则），
  // 不能再像通用模块那样无条件把状态改成已确认。
  if (key === 'patrol' && action === '确认记录') {
    return confirmPatrolRoute(id)
  }
  const meta = moduleMeta(key)
  const target = domainFor(key).actionTarget(action)
  if (!target) {
    return { ok: false, message: `${meta.entity}没有登记「${action}」这个动作` }
  }
  const rows = listRows(key)
  const index = rows.findIndex((row) => Number(row.id) === id)
  if (index < 0) {
    return { ok: false, message: `没有找到编号为 ${id} 的${meta.entity}` }
  }
  const hold = meta.hold
  if (hold && action === hold.action) {
    const link = rows[index][hold.match_field]
    if (!link || listRows(hold.source).some(row => row[hold.match_field] === link && row.status === hold.source_status)) {
      return { ok: false, message: hold.message }
    }
  }
  const lastStatus = meta.statuses[meta.statuses.length - 1]
  const updated: EntryRow = {
    ...rows[index],
    status: target,
    pending: target !== lastStatus && target !== '已确认',
    abnormal: NEGATIVE_ACTIONS.some((verb) => action.startsWith(verb)),
  }
  const next = [...rows]
  next[index] = updated
  saveRows(key, next)
  return { ok: true, message: `${meta.entity}已${action}，当前状态「${target}」` }
}

export function resetModule(key: string): PageResult {
  resetRows(key)
  return listEntries(key)
}

function csvCell(value: unknown): string {
  let text = value === null || value === undefined ? '' : String(value)
  if (/^[=+@-]/.test(text)) text = `'${text}`
  return `"${text.replace(/"/g, '""')}"`
}

export function exportEntries(
  key: string,
  filters: Record<string, string> = {},
): { filename: string; content: string } {
  const meta = moduleMeta(key)
  const header = ['id', ...meta.fields, 'status']
  const lines = [header.map(csvCell).join(',')]
  for (const row of filterRows(listRows(key), filters)) {
    lines.push([row.id, ...meta.fields.map((field) => row[field] ?? ''), row.status].map(csvCell).join(','))
  }
  return { filename: `${meta.key}.csv`, content: `\uFEFF${lines.join('\n')}` }
}

export function downloadEntries(key: string, filters: Record<string, string> = {}): void {
  const { filename, content } = exportEntries(key, filters)
  const blob = new Blob([content], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export function loadOverview(): OverviewResult {
  const rows = allRows()
  const modules = [...MODULE_BY_KEY.values()].map((meta) => {
    const entries = rows[meta.key] ?? []
    return {
      name: meta.name,
      created: entries.length,
      pending: entries.filter((row) => row.pending).length,
      abnormal: entries.filter((row) => row.abnormal).length,
    }
  })
  const cards = [
    { label: '业务模块', value: modules.length },
    { label: '登记总量', value: modules.reduce((sum, item) => sum + item.created, 0) },
    { label: '待处理', value: modules.reduce((sum, item) => sum + item.pending, 0) },
    { label: '异常量', value: modules.reduce((sum, item) => sum + item.abnormal, 0) },
  ]
  return { cards, modules }
}


export function getOverview() {
  const all = allRows()
  const segments = all['segment'] || []
  const findings = all['finding'] || []
  const repairs = all['repair'] || []
  const pendingFindings = findings.filter(f => f.pending).length
  const pendingRepairs = repairs.filter(r => r.pending).length
  return {
    totalSegments: segments.length,
    confirmedSegments: segments.filter(s => s.status === '已确认').length,
    pendingFindings,
    pendingRepairs,
  }
}

// ============ 巡检路线：批量登记廊道待办 / 廊道上报台账 / 覆盖依据确认 ============

export interface PatrolBatchInput {
  routeIds?: number[]
  routeNos?: string[]
  period?: string
  operator?: string
}

export interface PatrolBatchResult extends ActionResult {
  duplicated?: boolean
  batch?: PatrolBatchRecord
  todos?: PatrolTodoRecord[]
}

export interface PatrolConfirmResult extends ActionResult {
  evaluation?: CoverageEvaluation
  coverage?: PatrolCoverageRecord
}

export interface CorridorReportInput {
  reportNo: string
  corridorNo: string
  period?: string
  routeNo: string
  routeName?: string
  party?: string
  reporter?: string
  reportedAt?: string
  source?: string
  note?: string
}

function nowStamp(): string {
  const date = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

/** 当前模拟巡查时段，存在 patrolState 分片里，缺省 T01。 */
export function getPatrolPeriod(): string {
  const state = listRows(STORE_KEYS.state)[0]
  const value = state?.['currentPeriod']
  return typeof value === 'string' && value.trim() ? value.trim() : DEFAULT_PERIOD
}

export function setPatrolPeriod(period: string): void {
  const nextPeriod = period.trim() || DEFAULT_PERIOD
  const rows = listRows(STORE_KEYS.state)
  const existing = rows[0]
  const stateRow: EntryRow = existing
    ? { ...existing, currentPeriod: nextPeriod }
    : { id: 1, status: '', pending: false, abnormal: false, currentPeriod: nextPeriod }
  saveRows(STORE_KEYS.state, [stateRow])
}

export function listPatrolTodos(period?: string): PatrolTodoRecord[] {
  const rows = listRows(STORE_KEYS.todo) as PatrolTodoRecord[]
  const target = period?.trim()
  return target ? rows.filter((row) => row.period === target) : rows
}

export function listPatrolBatches(): PatrolBatchRecord[] {
  return listRows(STORE_KEYS.batch) as PatrolBatchRecord[]
}

export function listCorridorReports(period?: string): CorridorReportRecord[] {
  const rows = listRows(STORE_KEYS.report) as CorridorReportRecord[]
  const target = period?.trim()
  return target ? rows.filter((row) => row.period === target) : rows
}

export function listPatrolCoverage(period?: string): PatrolCoverageRecord[] {
  const rows = listRows(STORE_KEYS.coverage) as PatrolCoverageRecord[]
  const target = period?.trim()
  return target ? rows.filter((row) => row.period === target) : rows
}

/** 某条待办对应「本路线自己」的实际廊道上报（派生显示用，不写状态）。 */
export function findTodoOwnReport(
  todo: PatrolTodoRecord,
  reports: CorridorReportRecord[] = listCorridorReports(),
): CorridorReportRecord | undefined {
  return [...reports]
    .reverse()
    .find(
      (report) =>
        report.corridorNo === todo.corridorNo &&
        report.period === todo.period &&
        report.routeNo === todo.routeNo &&
        REPORTED_STATUSES.has(String(report.status)),
    )
}

/**
 * 勾选多条原路线，一次生成各自在本次巡查时段的廊道待办。
 * 同一时段 + 同一组原路线的重复提交只生效一次（批次签名去重）；
 * 待办本身再按 时段|路线|廊道 做唯一键去重。登记待办绝不改写廊道上报台账。
 */
export function registerPatrolBatch(input: PatrolBatchInput): PatrolBatchResult {
  const period = (input.period?.trim() || getPatrolPeriod() || DEFAULT_PERIOD).trim()
  setPatrolPeriod(period)

  const routes = listRows('patrol')
  const wantedIds = new Set((input.routeIds ?? []).map(Number))
  const wantedNos = new Set((input.routeNos ?? []).map((value) => value.trim()))
  const selected = routes
    .filter((route) => wantedIds.has(Number(route.id)) || wantedNos.has(routeNoOf(route)))
    .sort((a, b) => Number(a.id) - Number(b.id))

  if (selected.length === 0) {
    return { ok: false, message: '请先勾选至少一条巡检原路线' }
  }

  const routeNos = selected.map((route) => routeNoOf(route))
  const signature = batchSignature(period, routeNos)
  const batches = listRows(STORE_KEYS.batch) as PatrolBatchRecord[]
  const existingBatch = batches.find((batch) => batch.signature === signature)
  if (existingBatch) {
    const todos = (listRows(STORE_KEYS.todo) as PatrolTodoRecord[]).filter(
      (todo) => todo.batchNo === existingBatch.batchNo,
    )
    return {
      ok: true,
      duplicated: true,
      batch: existingBatch,
      todos,
      message: `本批 ${existingBatch.batchNo} 已登记过：重复提交只生效一次，未新增廊道待办`,
    }
  }

  const todosAll = listRows(STORE_KEYS.todo) as PatrolTodoRecord[]
  let todoId = maxRowId(todosAll)
  const batchNo = batchNoOf(period, batches.length + 1)
  const createdAt = nowStamp()
  const plannedTodoNos: string[] = []
  const newTodos: PatrolTodoRecord[] = []
  const pendingKeys = new Set<string>()

  for (const route of selected) {
    const routeId = Number(route.id) || 0
    const routeNo = routeNoOf(route)
    const routeName = routeNameOf(route)
    for (const corridorNo of parseCorridorNos(route)) {
      const todoNo = todoNoOf(period, routeNo, corridorNo)
      plannedTodoNos.push(todoNo)
      const dedupKey = todoDedupKey(period, routeNo, corridorNo)
      const exists =
        todosAll.some((todo) => todo.dedupKey === dedupKey) || pendingKeys.has(dedupKey)
      if (exists) continue
      pendingKeys.add(dedupKey)
      todoId += 1
      newTodos.push({
        id: todoId,
        status: TODO_OPEN_STATUS,
        pending: true,
        abnormal: false,
        todoNo,
        dedupKey,
        batchNo,
        period,
        routeId,
        routeNo,
        routeName,
        corridorNo,
        createdAt,
      })
    }
  }

  const batch: PatrolBatchRecord = {
    id: maxRowId(batches) + 1,
    status: BATCH_REGISTERED_STATUS,
    pending: false,
    abnormal: false,
    batchNo,
    signature,
    period,
    routeIdsJson: JSON.stringify(selected.map((route) => Number(route.id) || 0)),
    routeNosJson: JSON.stringify(routeNos),
    routeNosText: routeNos.join('、'),
    todoNosJson: JSON.stringify(plannedTodoNos),
    todoCount: plannedTodoNos.length,
    operator: input.operator?.trim() || '巡检员',
    createdAt,
  }

  // 两个小分片各自落盘，批量点击路径不触碰清管归档等大模块。
  saveRows(STORE_KEYS.todo, [...todosAll, ...newTodos])
  saveRows(STORE_KEYS.batch, [...batches, batch])

  const plannedSet = new Set(plannedTodoNos)
  const resultingTodos = [...todosAll, ...newTodos].filter((todo) => plannedSet.has(todo.todoNo))
  return {
    ok: true,
    duplicated: false,
    batch,
    todos: resultingTodos,
    message: `已为 ${routeNos.length} 条原路线（${routeNos.join('、')}）在巡查时段 ${period} 一次登记 ${plannedTodoNos.length} 条廊道待办（批次 ${batchNo}）。待办只是任务登记，未办理区段不会被标成已上报`,
  }
}

/** 廊道实际上报：结果落到廊道上报台账（corridorReport 分片）。 */
export function submitCorridorReport(
  input: CorridorReportInput,
): ActionResult & { report?: CorridorReportRecord } {
  const reportNo = input.reportNo.trim()
  const corridorNo = input.corridorNo.trim().toUpperCase()
  const routeNo = input.routeNo.trim()
  if (!reportNo || !corridorNo || !routeNo) {
    return { ok: false, message: '廊道上报缺少上报号、廊道原号或所属原路线' }
  }
  const period = (input.period?.trim() || getPatrolPeriod()).trim()
  const reports = listRows(STORE_KEYS.report) as CorridorReportRecord[]
  if (reports.some((report) => report.reportNo === reportNo)) {
    return { ok: false, message: `廊道上报号 ${reportNo} 已存在，不能重复上报` }
  }
  const report: CorridorReportRecord = {
    id: maxRowId(reports) + 1,
    status: '已上报',
    pending: false,
    abnormal: false,
    reportNo,
    corridorNo,
    period,
    routeNo,
    routeName: input.routeName?.trim() ?? '',
    party: input.party?.trim() ?? '',
    reporter: input.reporter?.trim() || '经办人',
    reportedAt: input.reportedAt?.trim() || nowStamp(),
    source: input.source?.trim() || '路线待办办理',
    note: input.note?.trim() ?? '',
  }
  saveRows(STORE_KEYS.report, [...reports, report])
  return {
    ok: true,
    report,
    message: `廊道 ${corridorNo} 在 ${period} 的实际上报已落入巡检台账（上报号 ${reportNo}）`,
  }
}

/** 台账侧核对确认一条廊道上报；不会自动确认任何巡检路线。 */
export function confirmCorridorReport(reportNo: string): ActionResult {
  const reports = listRows(STORE_KEYS.report) as CorridorReportRecord[]
  const index = reports.findIndex((report) => report.reportNo === reportNo)
  if (index < 0) {
    return { ok: false, message: `没有找到廊道上报号 ${reportNo}` }
  }
  const next = [...reports]
  next[index] = { ...reports[index], status: '已确认', pending: false }
  saveRows(STORE_KEYS.report, next)
  return {
    ok: true,
    message: `廊道上报 ${reportNo} 已在巡检台账核对确认；巡检路线仍须路线负责人在原路线单独确认`,
  }
}

/** 实时评估某条原路线在指定时段的覆盖依据（供「覆盖依据」核对弹窗使用）。 */
export function evaluatePatrolRoute(routeId: number, period?: string): CoverageEvaluation | null {
  const route = listRows('patrol').find((row) => Number(row.id) === Number(routeId))
  if (!route) return null
  const targetPeriod = (period?.trim() || getPatrolPeriod()).trim()
  return evaluateRouteCoverage(
    route,
    targetPeriod,
    listRows('patrol'),
    listCorridorReports(),
    listPatrolBatches(),
  )
}

/**
 * 路线负责人在原路线上单独点击「确认记录」：
 * 覆盖依据齐全才置为已确认，并把实际采用的廊道原号/甲方上报号落进覆盖记录与原路线行；
 * 依据不足则保持原状态并返回逐条原因（含跨时段记录不能顶替的说明）。
 */
export function confirmPatrolRoute(routeId: number, period?: string): PatrolConfirmResult {
  const routes = listRows('patrol')
  const routeIndex = routes.findIndex((row) => Number(row.id) === Number(routeId))
  if (routeIndex < 0) {
    return { ok: false, message: `没有找到编号为 ${routeId} 的巡检路线` }
  }
  const route = routes[routeIndex]
  const targetPeriod = (period?.trim() || getPatrolPeriod()).trim()
  const evaluation = evaluateRouteCoverage(
    route,
    targetPeriod,
    routes,
    listCorridorReports(),
    listPatrolBatches(),
  )

  if (!evaluation.allSatisfied) {
    return {
      ok: false,
      evaluation,
      message: `路线 ${evaluation.routeNo} 在巡查时段 ${targetPeriod} 仍待确认：${evaluation.blockers.join('；')}`,
    }
  }

  const batch = findBatchForRoute(listPatrolBatches(), targetPeriod, evaluation.routeNo)
  const coverageRows = listRows(STORE_KEYS.coverage) as PatrolCoverageRecord[]
  const coverageKey = `${evaluation.routeNo}|${targetPeriod}`
  const existingIndex = coverageRows.findIndex((row) => row.coverageKey === coverageKey)
  const coverage: PatrolCoverageRecord = {
    id: existingIndex >= 0 ? Number(coverageRows[existingIndex].id) || existingIndex + 1 : maxRowId(coverageRows) + 1,
    status: COVERAGE_CONFIRMED_STATUS,
    pending: false,
    abnormal: false,
    coverageKey,
    routeId: evaluation.routeId,
    routeNo: evaluation.routeNo,
    routeName: evaluation.routeName,
    period: targetPeriod,
    batchNo: batch?.batchNo ?? '',
    corridorNosText: evaluation.items.map((item) => item.corridorNo).join('、'),
    reportNosText: evaluation.items.map((item) => item.reportNo).join('、'),
    itemsJson: JSON.stringify(evaluation.items),
    confirmedAt: nowStamp(),
  }
  const nextCoverage = [...coverageRows]
  if (existingIndex >= 0) nextCoverage[existingIndex] = coverage
  else nextCoverage.push(coverage)
  saveRows(STORE_KEYS.coverage, nextCoverage)

  // 原路线单上留存实际用到的廊道原号与上报号，重开后仍可核对。
  const updatedRoute: EntryRow = {
    ...route,
    status: '已确认',
    pending: false,
    abnormal: route.abnormal ?? false,
    '确认时段': targetPeriod,
    '覆盖依据批次': batch?.batchNo ?? '',
    '采用廊道原号': coverage.corridorNosText,
    '采用上报号': coverage.reportNosText,
  }
  const nextRoutes = [...routes]
  nextRoutes[routeIndex] = updatedRoute
  saveRows('patrol', nextRoutes)

  return { ok: true, evaluation, coverage, message: formatCoverageMessage(evaluation) }
}
