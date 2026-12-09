import { reactive } from 'vue'

import { getPatrolPeriod } from '@/api/local-service'

// 巡检路线表格勾选状态与当前巡查时段，在 WorkbenchView 表格与批量登记面板之间共享。
export const patrolSelection = reactive({
  selectedIds: [] as number[],
  period: getPatrolPeriod(),
})

export function toggleRouteSelection(routeId: number, checked: boolean): void {
  const current = new Set(patrolSelection.selectedIds)
  if (checked) current.add(routeId)
  else current.delete(routeId)
  patrolSelection.selectedIds = [...current].sort((a, b) => a - b)
}

export function isRouteSelected(routeId: number): boolean {
  return patrolSelection.selectedIds.includes(routeId)
}

export function clearRouteSelection(): void {
  patrolSelection.selectedIds = []
}
