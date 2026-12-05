<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" @click="openCreate">登记{{ meta.entity }}</button>
        <button class="btn" data-testid="export" @click="exportRows">导出{{ meta.name }}清单</button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <div class="timeline-container">
      <h3>{{ meta.name }}时间线</h3>
      <div class="timeline">
        <div v-for="(row, idx) in sortedRows" :key="String(row.id)" class="timeline-item"
             :class="{ 'timeline-abnormal': row.abnormal }">
          <div class="timeline-marker">{{ idx + 1 }}</div>
          <div class="timeline-content">
            <div class="timeline-header">
              <span class="timeline-date">{{ row[dateField] || row.date || '—' }}</span>
              <span class="timeline-status" :class="'status-' + row.status">{{ row.status }}</span>
            </div>
            <div class="timeline-details">
              <span v-for="field in displayFields" :key="field" class="timeline-tag">
                <strong>{{ field }}:</strong> {{ row[field] || '—' }}
              </span>
            </div>
            <div class="timeline-actions">
              <button v-for="action in meta.actions" :key="action" class="link"
                      :data-testid="`action-${row.id}-${action}`"
                      @click="runAction(action, row)">{{ action }}</button>
              <button v-if="meta.key === 'harvest'" class="link"
                      :data-testid="`source-check-${row.id}`"
                      @click="openSourceCheck(row)">来源核对</button>
              <button v-if="meta.key === 'harvest'" class="link"
                      @click="navigateTo('aquafarm', row['养殖区'])">
                → 养殖区
              </button>
              <button v-if="meta.key === 'disease_ctrl'" class="link"
                      @click="navigateTo('aquafarm', row['养殖区'])">
                → 养殖区
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div v-if="sourceEntryId" class="source-panel" data-testid="harvest-source-check-result">
      <h3>来源核对 · 收获批次 {{ sourceEntryId }}</h3>
      <div v-if="sourceCheck">
        <p>
          <span class="source-tag">检疫号 {{ sourceCheck.quarantine_no }}</span>
          <span class="source-tag">来源状态 {{ sourceCheck.source_state }}</span>
          <span class="source-tag">正式确认 {{ sourceCheck.can_confirm ? '可办' : '不可办' }}</span>
          <span class="source-tag">可确认方 {{ sourceCheck.eligible_parties.join('、') || '—' }}</span>
        </p>
        <p v-if="sourceCheck.blocker" class="error-text" data-testid="source-check-blocker">{{ sourceCheck.blocker }}</p>
        <p v-if="sourceCheck.source_snapshot" data-testid="source-check-snapshot">
          当前凭据：{{ sourceCheck.source_snapshot.苗场全称 }}（{{ sourceCheck.source_snapshot.登记编号 }}）
        </p>
        <p v-if="sourceCheck.original_source" data-testid="source-check-original">
          原先选用：{{ sourceCheck.original_source.苗场全称 }}（{{ sourceCheck.original_source.登记编号 }}）
        </p>
        <p class="page-desc">归属争议解决方：{{ sourceCheck.resolver }}</p>
        <p v-if="sourceCheck.todo" class="source-todo" data-testid="source-check-todo">复核待办：{{ sourceCheck.todo }}</p>
      </div>
      <p v-else class="empty-state">{{ sourceCheckMessage || '正在读取来源核对…' }}</p>
      <div class="source-actions">
        <label class="filter-item">
          <span>经办人</span>
          <input v-model="sourceActor" data-testid="source-actor" placeholder="如 陈海生" />
        </label>
        <label class="filter-item">
          <span>经办方</span>
          <select v-model="sourceRole" data-testid="source-role">
            <option value="收获经办">收获经办</option>
            <option value="码头验收员">码头验收员</option>
            <option value="苗场管理员">苗场管理员</option>
          </select>
        </label>
        <label class="filter-item">
          <span>正式苗场登记编号</span>
          <input v-model="sourceRegistry" data-testid="source-registry" placeholder="如 REG-N-016" />
        </label>
        <label class="filter-item">
          <span>检疫号</span>
          <input v-model="sourceCert" data-testid="source-cert" placeholder="如 Q16" />
        </label>
      </div>
      <div class="page-actions">
        <button v-for="action in sourceActions" :key="action" class="btn"
                type="button" :data-testid="`source-action-${action}`"
                @click="applySourceAction(action)">{{ action }}</button>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="source-check-refresh" @click="refreshSourceRow">刷新来源查询</button>
        <button class="btn ghost" type="button" @click="closeSourceCheck">关闭</button>
        <button class="btn ghost" type="button" data-testid="source-offline-sign"
                @click="applySourceAction('离线核对来源', { offline: true })">离线签下来源核对</button>
        <button class="btn ghost" type="button" data-testid="source-mark-hatchery"
                @click="applySourceAction('更正来源归属', { mode: '标记待苗场盖章核验' })">
          更正并标记待苗场盖章核验
        </button>
      </div>
      <p v-if="sourceMessage" class="error-text" data-testid="source-message">{{ sourceMessage }}</p>
      <p v-if="refreshMessage" class="page-desc" data-testid="source-refresh-message">{{ refreshMessage }}</p>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`"
                 :required="['收获日期','养殖区','出塘规格','养殖区','病症描述','用药名称'].includes(field)" />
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
import { useRouter } from 'vue-router'

import {
  createEntry, downloadEntries, listEntries,
  moduleMeta, runAction as applyAction,
} from '@/api/backend-service'
import { fetchJson } from '@/api/client'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const router = useRouter()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

const sourceEntryId = ref<number | null>(null)
const sourceActor = ref('陈海生')
const sourceRole = ref('收获经办')
const sourceRegistry = ref('')
const sourceCert = ref('')
const sourceMessage = ref('')
const sourceActions = [
  '确认出塘来源',
  '上传来源证据',
  '更正来源归属',
  '苗场回交凭据',
  '核验苗场凭据',
  '续办原确认',
]
const sourceCheckMessage = ref('')
const refreshMessage = ref('')
const sourceCheck = ref<null | {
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

async function openSourceCheck(row: EntryRow) {
  sourceEntryId.value = Number(row.id)
  sourceCheck.value = null
  await loadSourceCheckData()
}

async function loadSourceCheckData() {
  sourceCheckMessage.value = ''
  if (!sourceEntryId.value) return
  try {
    const payload = await fetchJson<{ ok: boolean; check?: typeof sourceCheck.value; message?: string }>(
      `/api/cross/harvest/${sourceEntryId.value}/source-check`,
    )
    if (!payload.ok) throw new Error(payload.message ?? '收获批次不存在')
    sourceCheck.value = payload.check ?? null
  } catch (error) {
    sourceCheck.value = null
    sourceCheckMessage.value = error instanceof Error ? error.message : '来源核验读取失败'
  }
}

async function refreshSourceRow() {
  refreshMessage.value = ''
  if (!sourceEntryId.value) return
  try {
    const payload = await fetchJson<{ ok: boolean; locked?: boolean; message?: string }>(
      `/api/cross/harvest/${sourceEntryId.value}/source-refresh`,
    )
    refreshMessage.value = `${payload.message ?? ''}${payload.locked ? '（已固化）' : ''}`
    await loadSourceCheckData()
  } catch (error) {
    refreshMessage.value = error instanceof Error ? error.message : '刷新来源失败'
  }
}

async function applySourceAction(action: string, extra: Record<string, unknown> = {}) {
  sourceMessage.value = ''
  if (!sourceEntryId.value) {
    sourceMessage.value = '请先选择收获批次'
    return
  }
  try {
    const payload = {
      action,
      actor: sourceActor.value,
      role: sourceRole.value,
      registry_no: sourceRegistry.value || undefined,
      quarantine_no: sourceCert.value || undefined,
      offline: action === '离线核对来源' ? true : undefined,
      ...extra,
    }
    const result = await applyAction('harvest', sourceEntryId.value, action, payload)
    if (!result.ok) throw new Error(result.message)
    await loadSourceCheckData()
  } catch (error) {
    sourceMessage.value = error instanceof Error ? error.message : '来源动作失败'
  }
}

function closeSourceCheck() {
  sourceEntryId.value = null
  sourceCheck.value = null
  refreshMessage.value = ''
  sourceMessage.value = ''
}

const dateField = computed(() => meta.fields.find(f => f.includes('日期') || f.includes('时间')) || meta.fields[0])
const displayFields = computed(() => meta.fields.slice(1, 5))

const sortedRows = computed(() =>
  [...rows.value].sort((a, b) => {
    const da = String(a[dateField.value] || '')
    const db = String(b[dateField.value] || '')
    return db.localeCompare(da)
  })
)

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter(r => r.status === meta.statuses[1]).length },
  { label: meta.metrics[2], value: rows.value.filter(r => r.status === '已确认').length },
])

function navigateTo(moduleKey: string, zoneId?: string) {
  const path = zoneId ? `/${moduleKey}?zone=${zoneId}` : `/${moduleKey}`
  router.push(path)
}

async function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map(f => [f, '']))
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
  } finally { creating.value = false }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function exportRows() {
  errorMessage.value = ''
  try { await downloadEntries(meta.key, {}) }
  catch (error) { errorMessage.value = error instanceof Error ? error.message : '导出失败' }
}

let reqNo = 0
async function reload() {
  const cur = ++reqNo
  errorMessage.value = ''
  try {
    const result = await listEntries(meta.key)
    if (cur !== reqNo) return
    rows.value = result.items
    total.value = result.total
  } catch (error) {
    if (cur === reqNo) errorMessage.value = error instanceof Error ? error.message : '读取失败'
  }
}

onMounted(reload)
</script>