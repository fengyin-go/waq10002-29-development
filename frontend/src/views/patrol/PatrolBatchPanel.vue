<template>
  <div class="patrol-batch-panel" data-testid="patrol-batch-panel">
    <section class="patrol-card batch-bar-card">
      <div class="batch-bar">
        <label class="batch-period-field">
          <span>本次巡查时段</span>
          <input
            v-model="patrolSelection.period"
            data-testid="batch-period"
            placeholder="如 T01"
            @change="onPeriodChange"
          />
        </label>
        <div class="batch-selection">
          <span class="batch-selected-count" data-testid="batch-selected-count">
            已选 {{ patrolSelection.selectedIds.length }} 条原路线
          </span>
          <button
            class="btn primary"
            data-testid="batch-register-btn"
            type="button"
            :disabled="registering || patrolSelection.selectedIds.length === 0"
            @click="onRegister"
          >
            {{ registering ? '登记中…' : '批量登记廊道待办' }}
          </button>
        </div>
      </div>
      <p v-if="batchMessage" class="batch-message" :class="batchMessage.ok ? 'is-ok' : 'is-error'" data-testid="batch-message" role="status">
        {{ batchMessage.text }}
      </p>
      <p class="batch-hint">
        勾选两条及以上原路线后一次成组登记：每条路线按其覆盖的廊道原号生成当前时段待办；同一批重复提交只生效一次。
        登记待办只生成任务，不会把任何区段标成已上报；廊道实际上报统一落入下方巡检台账。
      </p>
    </section>

    <section class="patrol-card">
      <div class="patrol-card-head">
        <h3>廊道待办（按原号）</h3>
        <span class="patrol-count">共 {{ todos.length }} 条</span>
      </div>
      <div class="table-scroll">
        <table class="data-table" data-testid="todo-table">
          <thead>
            <tr>
              <th>待办原号</th>
              <th>巡查时段</th>
              <th>原路线</th>
              <th>廊道原号</th>
              <th>待办状态</th>
              <th>本路线上报依据</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="todo in todos"
              :key="String(todo.id)"
              :data-testid="`todo-row-${todo.id}`"
              :data-period="todo.period"
              :data-route-no="todo.routeNo"
              :data-corridor-no="todo.corridorNo"
            >
              <td class="mono">{{ todo.todoNo }}</td>
              <td>{{ todo.period }}</td>
              <td>{{ todo.routeNo }}<span v-if="todo.routeName" class="cell-sub">（{{ todo.routeName }}）</span></td>
              <td><strong>{{ todo.corridorNo }}</strong></td>
              <td><span class="badge badge-open">{{ todo.status }}</span></td>
              <td>
                <span v-if="ownReport(todo)" class="report-link">
                  {{ ownReport(todo)?.reportNo }}
                </span>
                <span v-else class="text-muted">未办理</span>
              </td>
              <td class="row-actions">
                <button
                  class="link"
                  type="button"
                  :data-testid="`todo-report-${todo.id}`"
                  @click="openReportDialogFromTodo(todo)"
                >
                  办理上报
                </button>
              </td>
            </tr>
            <tr v-if="!todos.length">
              <td colspan="7" class="empty-state">尚未登记廊道待办：在上方勾选原路线后点击「批量登记廊道待办」</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="patrol-card">
      <div class="patrol-card-head">
        <h3>原批登记记录</h3>
        <span class="patrol-count">共 {{ batches.length }} 个原批</span>
      </div>
      <div class="table-scroll">
        <table class="data-table" data-testid="batch-table">
          <thead>
            <tr>
              <th>批次原号</th>
              <th>巡查时段</th>
              <th>勾选的原路线</th>
              <th>待办数</th>
              <th>登记时间</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="batch in batches" :key="batch.batchNo">
              <tr :data-testid="`batch-row-${batch.batchNo}`">
                <td class="mono"><strong>{{ batch.batchNo }}</strong></td>
                <td>{{ batch.period }}</td>
                <td>{{ batch.routeNosText }}</td>
                <td>{{ batch.todoCount }}</td>
                <td class="mono">{{ batch.createdAt }}</td>
                <td><span class="badge badge-done">{{ batch.status }}</span></td>
                <td class="row-actions">
                  <button
                    class="link"
                    type="button"
                    :data-testid="`batch-view-${batch.batchNo}`"
                    @click="toggleBatchDetail(batch.batchNo)"
                  >
                    {{ expandedBatchNo === batch.batchNo ? '收起原批' : '查看原批' }}
                  </button>
                </td>
              </tr>
              <tr v-if="expandedBatchNo === batch.batchNo" :data-testid="`batch-detail-${batch.batchNo}`" class="batch-detail-row">
                <td colspan="7">
                  <div class="batch-detail">
                    <p class="batch-detail-title">原批 {{ batch.batchNo }} 的廊道待办原号（查看原批不会改变任何路线确认状态）：</p>
                    <ul class="batch-todo-list">
                      <li v-for="todoNo in parseJsonArray(batch.todoNosJson)" :key="todoNo" class="mono">{{ todoNo }}</li>
                    </ul>
                  </div>
                </td>
              </tr>
            </template>
            <tr v-if="!batches.length">
              <td colspan="7" class="empty-state">还没有成组提交的原批</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="patrol-card">
      <div class="patrol-card-head">
        <h3>廊道上报台账（实际结果落账）</h3>
        <button class="btn" data-testid="report-create-open" type="button" @click="openReportDialogBlank">
          登记廊道上报
        </button>
      </div>
      <p v-if="panelMessage" class="batch-message" :class="panelMessage.ok ? 'is-ok' : 'is-error'" data-testid="panel-message" role="status">
        {{ panelMessage.text }}
      </p>
      <div class="table-scroll">
        <table class="data-table" data-testid="report-table">
          <thead>
            <tr>
              <th>廊道上报号</th>
              <th>廊道原号</th>
              <th>时段</th>
              <th>所属原路线</th>
              <th>方/经办人</th>
              <th>上报时刻</th>
              <th>台账状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="report in reports" :key="String(report.id)" :data-testid="`report-row-${report.reportNo}`">
              <td class="mono"><strong>{{ report.reportNo }}</strong></td>
              <td>{{ report.corridorNo }}</td>
              <td>{{ report.period }}</td>
              <td>{{ report.routeNo }}<span v-if="report.routeName" class="cell-sub">（{{ report.routeName }}）</span></td>
              <td>{{ report.party }}<span v-if="report.reporter" class="cell-sub"> / {{ report.reporter }}</span></td>
              <td class="mono">{{ report.reportedAt }}</td>
              <td><span class="badge" :class="report.status === '已确认' ? 'badge-done' : 'badge-open'">{{ report.status }}</span></td>
              <td class="row-actions">
                <button
                  v-if="report.status !== '已确认'"
                  class="link"
                  type="button"
                  :data-testid="`report-confirm-${report.reportNo}`"
                  @click="onConfirmReport(report.reportNo)"
                >
                  核对确认
                </button>
                <span v-else class="text-muted">已核对</span>
              </td>
            </tr>
            <tr v-if="!reports.length">
              <td colspan="8" class="empty-state">台账中还没有廊道实际上报记录</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <div v-if="reportModalOpen" class="modal-backdrop" data-testid="report-modal">
      <form class="modal" @submit.prevent="onSubmitReport">
        <h3>登记廊道实际上报</h3>
        <label class="create-field">
          <span>廊道上报号 *</span>
          <input v-model="reportForm.reportNo" data-testid="report-field-reportNo" required />
        </label>
        <label class="create-field">
          <span>廊道原号 *</span>
          <input v-model="reportForm.corridorNo" data-testid="report-field-corridorNo" placeholder="如 S-X" required />
        </label>
        <label class="create-field">
          <span>巡查时段 *</span>
          <input v-model="reportForm.period" data-testid="report-field-period" required />
        </label>
        <label class="create-field">
          <span>所属原路线编号 *</span>
          <input v-model="reportForm.routeNo" data-testid="report-field-routeNo" placeholder="如 RT-B052" required />
        </label>
        <label class="create-field">
          <span>路线名称</span>
          <input v-model="reportForm.routeName" data-testid="report-field-routeName" />
        </label>
        <label class="create-field">
          <span>上报方</span>
          <input v-model="reportForm.party" data-testid="report-field-party" placeholder="如 乙" />
        </label>
        <label class="create-field">
          <span>经办人</span>
          <input v-model="reportForm.reporter" data-testid="report-field-reporter" />
        </label>
        <label class="create-field">
          <span>上报时刻</span>
          <input v-model="reportForm.reportedAt" data-testid="report-field-reportedAt" />
        </label>
        <p v-if="reportError" class="error-text" data-testid="report-error">{{ reportError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="report-cancel" @click="reportModalOpen = false">取消</button>
          <button class="btn primary" data-testid="report-submit" type="submit" :disabled="reportSaving">
            {{ reportSaving ? '提交中…' : '提交上报到台账' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="coverageModalOpen" class="modal-backdrop" data-testid="coverage-modal" @click.self="closeCoverage">
      <div class="modal coverage-modal-body">
        <h3>覆盖依据核对 — {{ coverageRoute?.['登记编号'] }}（{{ coverageRoute?.['路线名称'] }}）</h3>
        <p class="coverage-period">巡查时段：<strong data-testid="coverage-period">{{ coverageEval?.period }}</strong></p>
        <div v-if="coverageEval" class="coverage-items">
          <article
            v-for="item in coverageEval.items"
            :key="item.corridorNo"
            class="coverage-item"
            :class="item.satisfied ? 'is-satisfied' : 'is-blocked'"
            :data-testid="`coverage-item-${item.corridorNo}`"
            :data-satisfied="String(item.satisfied)"
          >
            <div class="coverage-item-head">
              <strong class="mono">{{ item.corridorNo }}</strong>
              <span class="badge" :class="item.kind === '公共段' ? 'badge-shared' : 'badge-unique'">{{ item.kind }}</span>
              <span class="badge" :class="item.satisfied ? 'badge-done' : 'badge-open'">
                {{ item.satisfied ? '依据齐全' : '仍未办理' }}
              </span>
            </div>
            <p v-if="item.satisfied" class="coverage-line">
              实际采用廊道原号 <strong class="mono">{{ item.corridorNo }}</strong>，
              上报号 <strong class="mono" data-testid="coverage-used-report">{{ item.reportNo }}</strong>
              <template v-if="item.sourceRouteNo && item.sourceRouteNo !== coverageEval.routeNo">
                （来自本批 {{ item.sourceRouteNo }}<span v-if="item.sourceParty"> / {{ item.sourceParty }}</span> 的公共段结果）
              </template>
              ；依据类型：{{ item.basis }}。
            </p>
            <p v-else class="coverage-line is-error" data-testid="coverage-blocker">{{ item.message }}</p>
          </article>
        </div>
        <p class="batch-hint">
          这里只做覆盖依据核对与展示，不会自动确认路线。路线负责人核对无误后，仍需在上方原路线行点击「确认记录」单独确认；
          依据不足时确认会被拦下，补办好本时段上报后可从同一原路线继续确认。
        </p>
        <div class="page-actions">
          <button class="btn primary" type="button" data-testid="coverage-close" @click="closeCoverage">关闭</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  confirmCorridorReport,
  evaluatePatrolRoute,
  findTodoOwnReport,
  listCorridorReports,
  listPatrolBatches,
  listPatrolTodos,
  registerPatrolBatch,
  setPatrolPeriod,
  submitCorridorReport,
  type CorridorReportInput,
} from '@/api/local-service'
import type { CorridorReportRecord, CoverageEvaluation, PatrolBatchRecord, PatrolTodoRecord } from '@/domain/patrol-batch'
import { parseJsonArray } from '@/domain/patrol-batch'
import type { EntryRow } from '@/data/types'
import { patrolSelection } from './patrol-selection'

const todos = ref<PatrolTodoRecord[]>([])
const batches = ref<PatrolBatchRecord[]>([])
const reports = ref<CorridorReportRecord[]>([])
const registering = ref(false)
const batchMessage = ref<{ ok: boolean; text: string } | null>(null)
const panelMessage = ref<{ ok: boolean; text: string } | null>(null)
const expandedBatchNo = ref<string | null>(null)

const reportModalOpen = ref(false)
const reportSaving = ref(false)
const reportError = ref('')
const reportForm = ref<CorridorReportInput>({
  reportNo: '',
  corridorNo: '',
  period: patrolSelection.period,
  routeNo: '',
  routeName: '',
  party: '',
  reporter: '经办人',
  reportedAt: '',
  source: '路线待办办理',
  note: '',
})

const coverageModalOpen = ref(false)
const coverageRoute = ref<EntryRow | null>(null)
const coverageEval = ref<CoverageEvaluation | null>(null)

function ownReport(todo: PatrolTodoRecord): CorridorReportRecord | undefined {
  return findTodoOwnReport(todo, reports.value)
}

function onPeriodChange(): void {
  setPatrolPeriod(patrolSelection.period)
}

async function reload(): Promise<void> {
  todos.value = listPatrolTodos()
  batches.value = listPatrolBatches()
  reports.value = listCorridorReports()
}

async function onRegister(): Promise<void> {
  if (patrolSelection.selectedIds.length === 0) return
  registering.value = true
  batchMessage.value = null
  try {
    const result = registerPatrolBatch({
      routeIds: [...patrolSelection.selectedIds],
      period: patrolSelection.period,
      operator: '巡检员',
    })
    batchMessage.value = { ok: result.ok, text: result.message }
    if (result.ok) {
      patrolSelection.period = result.batch?.period ?? patrolSelection.period
      setPatrolPeriod(patrolSelection.period)
    }
    await reload()
  } catch (error) {
    batchMessage.value = {
      ok: false,
      text: error instanceof Error ? error.message : '批量登记失败',
    }
  } finally {
    registering.value = false
  }
}

function toggleBatchDetail(batchNo: string): void {
  expandedBatchNo.value = expandedBatchNo.value === batchNo ? null : batchNo
}

async function onConfirmReport(reportNo: string): Promise<void> {
  panelMessage.value = null
  const result = confirmCorridorReport(reportNo)
  panelMessage.value = { ok: result.ok, text: result.message }
  await reload()
}

function blankReportForm(): CorridorReportInput {
  return {
    reportNo: '',
    corridorNo: '',
    period: patrolSelection.period,
    routeNo: '',
    routeName: '',
    party: '',
    reporter: '经办人',
    reportedAt: '',
    source: '路线待办办理',
    note: '',
  }
}

function openReportDialogBlank(): void {
  reportError.value = ''
  reportForm.value = blankReportForm()
  reportModalOpen.value = true
}

function openReportDialogFromTodo(todo: PatrolTodoRecord): void {
  reportError.value = ''
  reportForm.value = {
    ...blankReportForm(),
    reportNo: `CR-${todo.period}-${todo.routeNo}-${todo.corridorNo}`,
    corridorNo: todo.corridorNo,
    period: todo.period,
    routeNo: todo.routeNo,
    routeName: todo.routeName,
    party: todo.routeNo === 'RT-B052' ? '乙' : todo.routeNo === 'RT-B051' ? '甲' : '',
    source: '路线待办办理',
  }
  reportModalOpen.value = true
}

async function onSubmitReport(): Promise<void> {
  reportSaving.value = true
  reportError.value = ''
  try {
    const result = submitCorridorReport(reportForm.value)
    if (!result.ok) {
      reportError.value = result.message
      return
    }
    reportModalOpen.value = false
    panelMessage.value = { ok: true, text: result.message }
    await reload()
  } catch (error) {
    reportError.value = error instanceof Error ? error.message : '上报失败'
  } finally {
    reportSaving.value = false
  }
}

function openCoverage(route: EntryRow): void {
  coverageRoute.value = route
  coverageEval.value = evaluatePatrolRoute(Number(route.id), patrolSelection.period)
  coverageModalOpen.value = true
}

function closeCoverage(): void {
  coverageModalOpen.value = false
}

defineExpose({ openCoverage, reload })

onMounted(reload)
</script>
