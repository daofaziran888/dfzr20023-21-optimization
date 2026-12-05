<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div v-if="meta.key === 'hatchery'" class="source-panel" data-testid="hatchery-search">
      <h3>来源苗场查询</h3>
      <p class="page-desc">按苗场全称或检疫号定位苗批；两个简称相同的苗场按登记编号并列显示，不合并检疫号。</p>
      <form class="filter-bar" @submit.prevent="searchHatcheries">
        <label class="filter-item">
          <span>苗场全称 / 检疫号</span>
          <input v-model="sourceQuery" data-testid="hatchery-query" placeholder="如 海蓝 / Q16" />
        </label>
        <label class="filter-item">
          <span>登记编号</span>
          <input v-model="sourceRegistry" data-testid="hatchery-registry" placeholder="如 REG-N-016" />
        </label>
        <button class="btn" data-testid="hatchery-search-submit" type="submit">定位苗批</button>
      </form>
      <ul v-if="sourceResults.length" class="source-results" data-testid="hatchery-results">
        <li v-for="item in sourceResults" :key="item.registry_no" class="source-result"
            :data-testid="`hatchery-result-${item.registry_no}`">
          <strong>{{ item.full_name }}</strong>
          <span class="source-tag">登记编号 {{ item.registry_no }}</span>
          <span class="source-tag">简称 {{ item.short_name }}</span>
          <span class="source-tag">检疫号 {{ item.quarantine_numbers.join('、') || '—' }}</span>
          <span class="source-tag">{{ item.files_complete ? '盖章文件齐全' : '盖章文件待补' }}</span>
        </li>
      </ul>
      <p v-else-if="sourceSearched" class="empty-state" data-testid="hatchery-empty">没有匹配的苗场，请改用全称或检疫号</p>
      <p v-if="sourceMessage" class="error-text" data-testid="hatchery-message">{{ sourceMessage }}</p>
    </div>

    <div v-if="meta.key === 'harvest'" class="source-panel" data-testid="harvest-source-panel">
      <h3>出塘来源核对</h3>
      <p class="page-desc">收获批次消费出塘来源凭据确认来源；归属不符则拒绝确认，尚未核对的批次不能直接用争议来源完成。</p>
      <div class="filter-bar">
        <label class="filter-item">
          <span>收获批次编号</span>
          <input v-model="sourceEntryId" data-testid="harvest-entry-id" placeholder="如 6" />
        </label>
        <button class="btn" data-testid="harvest-source-check" type="button" @click="loadSourceCheck">查看确认资格</button>
        <button class="btn ghost" data-testid="harvest-source-refresh" type="button" @click="refreshSourceResult">刷新来源查询</button>
      </div>
      <div v-if="sourceCheck" class="source-check" data-testid="harvest-source-check-result">
        <p>
          <span class="source-tag">检疫号 {{ sourceCheck.quarantine_no }}</span>
          <span class="source-tag">来源状态 {{ sourceCheck.source_state }}</span>
          <span class="source-tag">正式确认 {{ sourceCheck.can_confirm ? '可办' : '不可办' }}</span>
          <span class="source-tag">可确认方 {{ sourceCheck.eligible_parties.join('、') || '—' }}</span>
        </p>
        <p v-if="sourceCheck.blocker" class="error-text" data-testid="harvest-source-blocker">{{ sourceCheck.blocker }}</p>
        <p v-if="sourceCheck.source_snapshot">
          当前凭据：{{ sourceCheck.source_snapshot.苗场全称 }}（{{ sourceCheck.source_snapshot.登记编号 }}）
        </p>
        <p v-if="sourceCheck.original_source" class="source-original">
          原先选用：{{ sourceCheck.original_source.苗场全称 }}（{{ sourceCheck.original_source.登记编号 }}）
        </p>
        <p class="page-desc">归属争议解决方：{{ sourceCheck.resolver }}</p>
        <p v-if="sourceCheck.todo" class="source-todo" data-testid="harvest-source-todo">复核待办：{{ sourceCheck.todo }}</p>
        <p class="page-desc" data-testid="harvest-source-message">当前阻塞：{{ sourceCheck.blocker || '无，可办理正式确认' }}</p>
      </div>
      <p v-if="refreshMessage" class="page-desc" data-testid="harvest-refresh-message">{{ refreshMessage }}</p>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { fetchJson, request } from '@/api/client'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const sourceQuery = ref('')
const sourceRegistry = ref('')
const sourceResults = ref<Array<{
  id: number
  registry_no: string
  full_name: string
  short_name: string
  quarantine_numbers: string[]
  files_complete: boolean
}>>([])
const sourceSearched = ref(false)
const sourceMessage = ref('')
const sourceEntryId = ref('')
const sourceCheck = ref<null | {
  entry_id: number
  quarantine_no: string
  source_state: string
  can_confirm: boolean
  blocker: string
  eligible_parties: string[]
  resolver: string
  todo: string
  source_snapshot: Record<string, unknown> | null
  original_source: Record<string, unknown> | null
}>(null)
const refreshMessage = ref('')

async function searchHatcheries() {
  sourceMessage.value = ''
  try {
    const query = new URLSearchParams({ query: sourceQuery.value, registry_no: sourceRegistry.value })
    const response = await request(`/api/cross/hatchery/search?${query}`)
    const payload = await response.json()
    sourceResults.value = payload.items ?? []
    sourceSearched.value = true
    if (!payload.total) sourceMessage.value = '没有匹配的苗场'
  } catch (error) {
    sourceMessage.value = error instanceof Error ? error.message : '苗场查询失败'
  }
}

async function loadSourceCheck() {
  sourceMessage.value = ''
  const id = Number(sourceEntryId.value)
  if (!id) {
    sourceMessage.value = '请填写收获批次编号'
    return
  }
  try {
    const payload = await fetchJson<{ ok: boolean; check?: typeof sourceCheck.value; message?: string }>(
      `/api/cross/harvest/${id}/source-check`,
    )
    if (!payload.ok) throw new Error(payload.message ?? '收获批次不存在')
    sourceCheck.value = payload.check ?? null
  } catch (error) {
    sourceCheck.value = null
    sourceMessage.value = error instanceof Error ? error.message : '来源核验读取失败'
  }
}

async function refreshSourceResult() {
  refreshMessage.value = ''
  const id = Number(sourceEntryId.value)
  if (!id) {
    refreshMessage.value = '请填写收获批次编号'
    return
  }
  try {
    const payload = await fetchJson<{ ok: boolean; locked?: boolean; message?: string }>(
      `/api/cross/harvest/${id}/source-refresh`,
    )
    refreshMessage.value = `${payload.message ?? ''}${payload.locked ? '（已固化）' : ''}`
    await loadSourceCheck()
  } catch (error) {
    refreshMessage.value = error instanceof Error ? error.message : '刷新来源失败'
  }
}
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = computed<string[]>(() => {
  if (meta.key === 'hatchery') return ['苗场全称', '苗场简称', '检疫编号']
  if (meta.key === 'fry_batch') return ['来源苗场', '检疫编号', '来源苗场登记编号']
  if (meta.key === 'harvest') return ['检疫编号', '来源苗场', '来源苗场登记编号']
  return meta.fields.slice(0, 3)
})
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const extra =
      meta.key === 'hatchery'
        ? {
            actor: String(row['管理人'] || '苗场管理员'),
            role: '苗场管理员',
            ...(action === '更正简称归属'
              ? { 苗场简称: prompt('更正后的苗场简称', String(row['苗场简称'] || '')) || undefined }
              : {}),
          }
        : {}
    const result = await applyAction(meta.key, Number(row.id), action, extra)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
