import { beforeEach, describe, expect, it } from 'vitest'

import {
  confirmCorridorReport,
  confirmPatrolRoute,
  getPatrolPeriod,
  listCorridorReports,
  listPatrolBatches,
  listPatrolCoverage,
  listPatrolTodos,
  registerPatrolBatch,
  runAction,
  submitCorridorReport,
} from '@/api/local-service'
import { listRows, resetStoreCacheForTest, saveRows } from '@/data/local-store'
import {
  STORE_KEYS,
  parseCorridorNos,
  type CorridorReportRecord,
} from '@/domain/patrol-batch'
import type { EntryRow } from '@/data/types'

function routeRow(id: number, no: string, name: string, covers: string, status = '待确认'): EntryRow {
  return {
    id,
    status,
    pending: status !== '已确认',
    abnormal: false,
    路线名称: name,
    覆盖区段: covers,
    巡检频次: '每日一次',
    登记编号: no,
    负责人: `${name}负责人`,
    生效版本: 'V2026-T01',
    附注: `${name}原单 ${no}`,
  }
}

function reportRow(
  id: number,
  reportNo: string,
  corridorNo: string,
  period: string,
  routeNo: string,
  party: string,
  status: string = '已上报',
): CorridorReportRecord {
  return {
    id,
    status,
    pending: false,
    abnormal: false,
    reportNo,
    corridorNo,
    period,
    routeNo,
    routeName: routeNo === 'RT-B051' ? '甲路线' : routeNo === 'RT-B052' ? '乙路线' : '其他路线',
    party,
    reporter: '经办人',
    reportedAt: '2026-12-09 09:12',
    source: '经办人上报',
    note: '合成试验档记录',
  }
}

const ROUTES: EntryRow[] = [
  routeRow(1, 'RT-B051', '甲路线', 'S-A、S-X'),
  routeRow(2, 'RT-B052', '乙路线', 'S-X、S-B'),
]

// 主试验档（采用分支）：甲的 S-A、乙的 S-B、甲的 S-X（T01）已上报；T02 另有同名 S-X 已确认。
function adoptReports(): CorridorReportRecord[] {
  return [
    reportRow(1, 'CR-T01-RT-B051-S-A', 'S-A', 'T01', 'RT-B051', '甲'),
    reportRow(2, 'CR-T01-RT-B052-S-B', 'S-B', 'T01', 'RT-B052', '乙'),
    reportRow(3, 'CR-T01-RT-B051-S-X', 'S-X', 'T01', 'RT-B051', '甲'),
    reportRow(4, 'CR-T02-RT-B051-S-X', 'S-X', 'T02', 'RT-B051', '甲', '已确认'),
  ]
}

// 严格分支试验档：本批没有甲的 T01 S-X，只有 T02 的同名记录。
function strictReports(): CorridorReportRecord[] {
  return [
    reportRow(1, 'CR-T01-RT-B051-S-A', 'S-A', 'T01', 'RT-B051', '甲'),
    reportRow(2, 'CR-T01-RT-B052-S-B', 'S-B', 'T01', 'RT-B052', '乙'),
    reportRow(3, 'CR-T02-RT-B051-S-X', 'S-X', 'T02', 'RT-B051', '甲', '已确认'),
  ]
}

function seedArchive(reports: CorridorReportRecord[], routes: EntryRow[] = ROUTES): void {
  resetStoreCacheForTest()
  saveRows('patrol', routes)
  saveRows(STORE_KEYS.state, [
    { id: 1, status: '', pending: false, abnormal: false, currentPeriod: 'T01' },
  ])
  saveRows(STORE_KEYS.report, reports)
  saveRows(STORE_KEYS.batch, [])
  saveRows(STORE_KEYS.todo, [])
  saveRows(STORE_KEYS.coverage, [])
}

describe('巡检路线批量登记廊道待办', () => {
  beforeEach(() => {
    seedArchive(adoptReports())
  })

  it('解析廊道原号并识别公共段/独有段', () => {
    expect(parseCorridorNos(routeRow(1, 'RT-B051', '甲', 'S-A、S-X'))).toEqual(['S-A', 'S-X'])
    expect(parseCorridorNos(routeRow(2, 'RT-B052', '乙', 'S-X, S-B'))).toEqual(['S-X', 'S-B'])
  })

  it('勾选两条原路线一次生成各自 T01 待办，原号齐全且唯一', () => {
    const result = registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    expect(result.ok).toBe(true)
    expect(result.duplicated).toBe(false)
    expect(result.batch?.batchNo).toBe('PB-T01-001')
    expect(result.batch?.routeNosJson).toBe(JSON.stringify(['RT-B051', 'RT-B052']))

    const todos = listPatrolTodos('T01')
    expect(todos).toHaveLength(4)
    const keys = todos.map((todo) => `${todo.period}|${todo.routeNo}|${todo.corridorNo}`).sort()
    expect(keys).toEqual([
      'T01|RT-B051|S-A',
      'T01|RT-B051|S-X',
      'T01|RT-B052|S-B',
      'T01|RT-B052|S-X',
    ])
    expect(todos.every((todo) => todo.status === '待办理')).toBe(true)
    expect(getPatrolPeriod()).toBe('T01')
  })

  it('同一批重复提交只生效一次', () => {
    const first = registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    expect(first.ok).toBe(true)
    const second = registerPatrolBatch({ routeIds: [2, 1], period: 'T01' })
    expect(second.ok).toBe(true)
    expect(second.duplicated).toBe(true)
    expect(second.batch?.batchNo).toBe('PB-T01-001')
    expect(listPatrolBatches()).toHaveLength(1)
    expect(listPatrolTodos()).toHaveLength(4)

    // 再点一次同样的成组提交（模拟按钮重复点击）
    const third = registerPatrolBatch({ routeNos: ['RT-B051', 'RT-B052'], period: 'T01' })
    expect(third.duplicated).toBe(true)
    expect(listPatrolBatches()).toHaveLength(1)
    expect(listPatrolTodos()).toHaveLength(4)
  })

  it('登记待办不会改动廊道上报台账，也不会把路线标成已确认', () => {
    const reportsBefore = listCorridorReports().length
    registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    expect(listCorridorReports()).toHaveLength(reportsBefore)
    // 重新读取 patrol 分片：两条原路线仍为待确认
    const routes = listRows('patrol')
    expect(routes.map((row) => row.status)).toEqual(['待确认', '待确认'])
  })

  it('采用本批甲的 T01 公共段结果后，乙路线确认成功并留存甲方上报号与自有独有段', () => {
    registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    const result = confirmPatrolRoute(2, 'T01')
    expect(result.ok).toBe(true)
    expect(result.message).toContain('CR-T01-RT-B051-S-X')
    expect(result.message).toContain('CR-T01-RT-B052-S-B')

    const sx = result.evaluation?.items.find((item) => item.corridorNo === 'S-X')
    expect(sx?.satisfied).toBe(true)
    expect(sx?.kind).toBe('公共段')
    expect(sx?.basis).toBe('采用本批同段公共结果')
    expect(sx?.reportNo).toBe('CR-T01-RT-B051-S-X')
    expect(sx?.sourceRouteNo).toBe('RT-B051')

    const sb = result.evaluation?.items.find((item) => item.corridorNo === 'S-B')
    expect(sb?.satisfied).toBe(true)
    expect(sb?.kind).toBe('独有段')
    expect(sb?.reportNo).toBe('CR-T01-RT-B052-S-B')
    expect(sb?.sourceRouteNo).toBe('RT-B052')

    const coverage = listPatrolCoverage('T01')
    expect(coverage).toHaveLength(1)
    expect(coverage[0].routeNo).toBe('RT-B052')
    expect(coverage[0].reportNosText).toContain('CR-T01-RT-B051-S-X')
    expect(coverage[0].reportNosText).toContain('CR-T01-RT-B052-S-B')

    const yi = listRows('patrol').find((row) => Number(row.id) === 2)
    expect(yi?.status).toBe('已确认')
    expect(String(yi?.['采用上报号'])).toContain('CR-T01-RT-B051-S-X')
  })

  it('甲路线用自己的 T01 上报确认，证据为自有 S-A 与 S-X 上报号', () => {
    registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    const result = confirmPatrolRoute(1, 'T01')
    expect(result.ok).toBe(true)
    const used = result.evaluation?.items.map((item) => item.reportNo).sort()
    expect(used).toEqual(['CR-T01-RT-B051-S-A', 'CR-T01-RT-B051-S-X'])
  })
})

describe('严格分支：乙自身 S-X 未办理时首次确认被拦下，补办后可从同一原路线继续', () => {
  beforeEach(() => {
    seedArchive(strictReports())
  })

  it('T02 同名已确认记录不能顶替 T01；首次确认保持待确认并说明 S-X 未办理', () => {
    registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    const result = confirmPatrolRoute(2, 'T01')
    expect(result.ok).toBe(false)
    expect(result.message).toContain('S-X')
    expect(result.message).toContain('T01')
    expect(result.message).toContain('未办理')
    expect(result.message).toContain('不能顶替')
    expect(result.evaluation?.allSatisfied).toBe(false)
    const sx = result.evaluation?.items.find((item) => item.corridorNo === 'S-X')
    expect(sx?.satisfied).toBe(false)
    expect(sx?.otherPeriodHints.map((hint) => hint).join(' ')).toContain('CR-T02-RT-B051-S-X')

    const yi = listRows('patrol').find((row) => Number(row.id) === 2)
    expect(yi?.status).toBe('待确认')
    expect(listPatrolCoverage()).toHaveLength(0)
  })

  it('乙实际上报 S-X 后，可从同一原路线再次确认成功且只使用本批 T01 结果', () => {
    registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    const blocked = confirmPatrolRoute(2, 'T01')
    expect(blocked.ok).toBe(false)

    const submitted = submitCorridorReport({
      reportNo: 'CR-T01-RT-B052-S-X',
      corridorNo: 'S-X',
      period: 'T01',
      routeNo: 'RT-B052',
      routeName: '乙路线',
      party: '乙',
      reporter: '经办人',
    })
    expect(submitted.ok).toBe(true)

    const again = confirmPatrolRoute(2, 'T01')
    expect(again.ok).toBe(true)
    const sx = again.evaluation?.items.find((item) => item.corridorNo === 'S-X')
    expect(sx?.satisfied).toBe(true)
    expect(sx?.basis).toBe('本路线在本时段实际上报')
    expect(sx?.reportNo).toBe('CR-T01-RT-B052-S-X')
    expect(again.coverage?.reportNosText).not.toContain('CR-T02')

    expect(listRows('patrol').find((row) => Number(row.id) === 2)?.status).toBe('已确认')
  })

  it('独有段不能用其他路线的同时段上报或公共段来补', () => {
    const uniqueRoute: EntryRow[] = [routeRow(9, 'RT-B099', '独段路线', 'S-Q')]
    seedArchive(
      [reportRow(1, 'CR-T01-RT-B100-S-Q', 'S-Q', 'T01', 'RT-B100', '外队')],
      uniqueRoute,
    )
    registerPatrolBatch({ routeIds: [9], period: 'T01' })
    const result = confirmPatrolRoute(9, 'T01')
    expect(result.ok).toBe(false)
    expect(result.message).toContain('独有廊道 S-Q')
    expect(result.message).toContain('必须由本路线')
  })
})

describe('跨模块隔离：查看原批 / 办理甲的上报都不能自动确认乙', () => {
  beforeEach(() => {
    seedArchive(adoptReports())
  })

  it('台账核对确认甲的 S-X 上报后，乙路线仍为待确认', () => {
    registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    const confirmedReport = confirmCorridorReport('CR-T01-RT-B051-S-X')
    expect(confirmedReport.ok).toBe(true)
    expect(listCorridorReports().find((r) => r.reportNo === 'CR-T01-RT-B051-S-X')?.status).toBe('已确认')

    // 查看原批只是读操作
    const batches = listPatrolBatches()
    expect(batches[0].batchNo).toBe('PB-T01-001')

    const routes = listRows('patrol')
    expect(routes.find((row) => Number(row.id) === 2)?.status).toBe('待确认')
    expect(routes.find((row) => Number(row.id) === 1)?.status).toBe('待确认')
    expect(listPatrolCoverage()).toHaveLength(0)
  })

  it('通用 runAction 的 patrol 确认记录同样走覆盖校验并落证据', () => {
    registerPatrolBatch({ routeIds: [1, 2], period: 'T01' })
    const result = runAction('patrol', 2, '确认记录')
    expect(result.ok).toBe(true)
    expect(result.message).toContain('CR-T01-RT-B051-S-X')
    expect(listPatrolCoverage('T01')).toHaveLength(1)
  })
})
