<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { NButton, NDrawer, NDrawerContent, NInput, NModal, NSelect, NTag, useMessage } from 'naive-ui'
import { ArrowUp, BookOpen, Check, Copy, Cpu, ExternalLink, Layers3, LoaderCircle, MessageSquare, PanelLeftClose, PanelLeftOpen, Plus, RefreshCw, Settings2, Square, Trash2 } from 'lucide-vue-next'
import { api, streamAnswer, type Conversation, type Evidence, type Message, type ServiceStatus } from './api'
import { renderMarkdown } from './markdown'

const theme = defineModel<'system' | 'light' | 'dark'>('theme', { required: true })
const drawerWidth = Math.min(520, window.innerWidth - 20)
const toast = useMessage()
const sidebarOpen = ref(false)
const settingsOpen = ref(false)
const evidenceOpen = ref(false)
const selectedEvidence = ref<Evidence | null>(null)
const evidenceList = ref<Evidence[]>([])
const conversations = ref<Conversation[]>([])
const selectedId = ref<string | null>(null)
const messages = ref<Message[]>([])
const status = ref<ServiceStatus | null>(null)
const serviceError = ref('')
const draft = ref('')
const busy = ref(false)
const loading = ref(false)
const savingSettings = ref(false)
const controller = ref<AbortController | null>(null)
const scrollArea = ref<HTMLElement | null>(null)
const input = ref<HTMLTextAreaElement | null>(null)
const version = ref('')
const extensions = ref('')
const settingsVersion = ref('')
const settingsExtensions = ref('')
const current = computed(() => conversations.value.find(c => c.id === selectedId.value))
const versions = [ { label: '未指定 · 回答标注适用条件', value: '' },
  ...['1.0', '1.1', '1.2', '1.3', '1.4'].map(v => ({ label: `Vulkan ${v}`, value: v })) ]
const themes = [{ label: '跟随系统', value: 'system' }, { label: '浅色', value: 'light' }, { label: '深色', value: 'dark' }]
const greetings = ['理解规则，继续开发。', '从一个问题开始。', '厘清细节，继续向前。', '让思路更清晰。', '今天，想弄懂什么？']
const greeting = ref(greetings[Math.floor(Math.random() * greetings.length)])
const examples = ['pipeline barrier 中 stage 与 access mask 如何选择？', '什么时候可以安全销毁一个 buffer？', '帮我解释一段 validation 报错']
const statusLabels: Record<string, string> = {
  retrieving: '正在检索资料', generating: '正在生成', complete: '完成 · 引用可定位',
  citation_failed: '引用校验失败', failed: '生成失败', cancelled: '已停止',
  interrupted: '回答中断', needs_information: '需要补充信息',
}

async function refreshStatus() {
  try { status.value = await api<ServiceStatus>('/status'); serviceError.value = '' }
  catch { serviceError.value = '暂时无法连接后端，请检查服务是否启动。' }
}
async function refreshConversations() {
  conversations.value = await api<Conversation[]>('/conversations')
}
async function openConversation(id: string) {
  if (busy.value) return
  loading.value = true
  try {
    const list = await api<Message[]>(`/conversations/${id}/messages`)
    selectedId.value = id
    messages.value = list
    evidenceOpen.value = false
    await scrollBottom()
  } catch (e) { notify(e) }
  finally { loading.value = false }
}
function newConversation() {
  if (busy.value) return
  greeting.value = greetings[Math.floor(Math.random() * greetings.length)]
  selectedId.value = null
  messages.value = []
  draft.value = ''
  evidenceOpen.value = false
  input.value?.focus()
}
async function removeConversation(id: string) {
  if (busy.value || !window.confirm('删除这个会话及其问答记录？')) return
  try {
    await api(`/conversations/${id}`, { method: 'DELETE' })
    if (selectedId.value === id) newConversation()
    await refreshConversations()
  } catch (e) { notify(e) }
}
function notify(e: unknown) { toast.error(e instanceof Error ? e.message : '操作失败，请重试') }
async function scrollBottom() {
  await nextTick()
  if (scrollArea.value) scrollArea.value.scrollTop = scrollArea.value.scrollHeight
}
function nearBottom() {
  const el = scrollArea.value
  return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 140
}
function showEvidence(message: Message, number?: number) {
  evidenceList.value = message.evidence
  selectedEvidence.value = message.evidence.find(e => e.number === number) || message.evidence[0] || null
  evidenceOpen.value = true
}
function citationClick(event: MouseEvent, message: Message) {
  const button = (event.target as HTMLElement).closest('[data-citation]') as HTMLElement | null
  if (button) showEvidence(message, Number(button.dataset.citation))
}
async function copy(text: string) {
  try { await navigator.clipboard.writeText(text); toast.success('已复制') }
  catch { toast.error('复制失败，请手动选择文本') }
}
async function send(userId?: string) {
  if (busy.value || (!userId && !draft.value.trim())) return
  busy.value = true
  const question = draft.value.trim()
  let assistant: Message | undefined
  let activeId: string | null = null
  try {
    if (!selectedId.value) {
      const conversation = await api<Conversation>('/conversations', { method: 'POST', body: JSON.stringify({
        target_version: version.value, extensions: splitExtensions(extensions.value),
      }) })
      conversations.value.unshift(conversation)
      selectedId.value = conversation.id
    }
    activeId = selectedId.value
    if (!userId) {
      messages.value.push({ id: 'pending-user', parent_id: null, role: 'user', content: question, status: 'complete', evidence: [], details: {} })
      draft.value = ''
    }
    assistant = { id: 'pending-answer', parent_id: userId || null, role: 'assistant', content: '', status: 'retrieving', evidence: [], details: {} }
    messages.value.push(assistant)
    // Use the reactive proxy when mutating during streaming.
    assistant = messages.value[messages.value.length - 1]
    await scrollBottom()
    controller.value = new AbortController()
    const path = userId ? `/conversations/${activeId}/regenerate/${userId}` : `/conversations/${activeId}/messages`
    await streamAnswer(path, userId ? undefined : { content: question }, controller.value.signal, (kind, data) => {
      if (!assistant) return
      const follow = nearBottom()
      if (kind === 'message') assistant.id = data.id
      if (kind === 'status') assistant.status = data.status
      if (kind === 'evidence') { assistant.evidence = data.evidence; assistant.details = data.details }
      if (kind === 'delta') assistant.content += data.text
      if (kind === 'done') { assistant.status = data.status; assistant.details = data.details || assistant.details }
      if (kind === 'error') { assistant.status = 'failed'; assistant.details.error = data.message }
      if (follow) void scrollBottom()
    })
  } catch (e) {
    if (assistant) {
      assistant.status = controller.value?.signal.aborted ? 'cancelled' : 'interrupted'
      if (!controller.value?.signal.aborted) assistant.details.error = e instanceof Error ? e.message : '连接中断'
    }
    if (!controller.value?.signal.aborted) notify(e)
  } finally {
    controller.value = null
    busy.value = false
    if (activeId) {
      try {
        const list = await api<Message[]>(`/conversations/${activeId}/messages`)
        // Preserve the locally explicit interruption if the backend is still settling cancellation.
        if (!list.some(m => ['retrieving', 'generating'].includes(m.status))) messages.value = list
        await refreshConversations()
      } catch { /* Keep the visible partial response when reconnecting fails. */ }
    }
  }
}
async function stop() {
  const last = messages.value[messages.value.length - 1]
  if (last && !last.id.startsWith('pending')) {
    try { await api(`/messages/${last.id}/cancel`, { method: 'POST' }) } catch { /* Abort also disconnects the request. */ }
  }
  controller.value?.abort()
}
function splitExtensions(text: string) { return [...new Set(text.split(/[\s,，]+/).filter(Boolean))] }
function openSettings() {
  settingsVersion.value = current.value?.target_version ?? version.value
  settingsExtensions.value = (current.value?.extensions || splitExtensions(extensions.value)).join('\n')
  settingsOpen.value = true
  void refreshStatus()
}
async function saveSettings() {
  savingSettings.value = true
  try {
    const exts = splitExtensions(settingsExtensions.value)
    if (exts.some(e => !/^VK_[A-Za-z0-9_]{1,150}$/.test(e))) throw new Error('请填写 VK_... 格式的扩展名')
    if (current.value) {
      const updated = await api<Conversation>(`/conversations/${current.value.id}`, {
        method: 'PATCH', body: JSON.stringify({ title: current.value.title, target_version: settingsVersion.value, extensions: exts }),
      })
      conversations.value = conversations.value.map(c => c.id === updated.id ? updated : c)
    } else { version.value = settingsVersion.value; extensions.value = exts.join('\n') }
    settingsOpen.value = false
  } catch (e) { notify(e) }
  finally { savingSettings.value = false }
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); void send() }
}
function conditionLabel(e: Evidence) {
  if (e.source === 'guide') return 'Guide · 解释与实践参考'
  const exts = e.conditions.extensions as string[] | undefined
  if (e.conditions.reference_only) return `Vulkan ${e.conditions.version} · 已发布扩展参考变体（${exts?.length || 0} 项）；请核对项目启用条件`
  return `Vulkan ${e.conditions.version || '未指定'}${exts?.length ? ' · ' + exts.join(', ') : ' · 核心规范'}`
}
onMounted(async () => {
  await refreshStatus()
  try { await refreshConversations() } catch (e) { notify(e) }
})
</script>

<template>
  <div class="workspace" :class="{ 'sidebar-hidden': !sidebarOpen }">
    <aside class="sidebar" aria-label="历史会话">
      <div class="sidebar-brand"><Layers3 :size="23" /><span>Vulkan<span class="brand-caption">开发问答</span></span>
        <button class="icon-button sidebar-toggle" aria-label="收起会话列表" @click="sidebarOpen = false"><PanelLeftClose :size="18" /></button>
      </div>
      <NButton class="new-conversation" :disabled="busy" @click="newConversation"><template #icon><Plus :size="17" /></template>新建会话</NButton>
      <div class="section-label">会话</div>
      <div class="conversation-list">
        <div v-for="c in conversations" :key="c.id" class="conversation-row" :class="{ selected: selectedId === c.id }">
          <button class="conversation-link" :disabled="busy || loading" @click="openConversation(c.id)"><MessageSquare :size="15" /><span>{{ c.title }}</span></button>
          <button class="icon-button delete-conversation" :disabled="busy" aria-label="删除会话" @click="removeConversation(c.id)"><Trash2 :size="14" /></button>
        </div>
        <p v-if="!conversations.length" class="no-history">你的问答会保存在这里。</p>
      </div>
      <div class="sidebar-footer"><span class="status-dot" :class="{ ready: status?.knowledge.ready }"></span><span>{{ status?.knowledge.ready ? '本地资料已就绪' : '等待导入本地资料' }}</span><button class="icon-button" aria-label="刷新服务状态" @click="refreshStatus"><RefreshCw :size="14" /></button></div>
    </aside>

    <main class="main">
      <header class="topbar">
        <div class="topbar-left"><button v-if="!sidebarOpen" class="icon-button" aria-label="展开会话列表" @click="sidebarOpen = true"><PanelLeftOpen :size="19" /></button><span v-if="messages.length" class="page-title">{{ current?.title }}</span></div>
        <div class="topbar-actions"><button class="icon-button" :disabled="busy" aria-label="设置" @click="openSettings"><Settings2 :size="19" /></button></div>
      </header>
      <div v-if="serviceError" class="service-notice" role="alert">{{ serviceError }} <button @click="refreshStatus">重试</button></div>
      <div ref="scrollArea" class="reading-area" :aria-busy="busy || loading">
        <section v-if="!messages.length" class="welcome">
          <div class="welcome-mark"><Layers3 :size="30" :stroke-width="1.35" /></div>
          <h1>{{ greeting }}</h1>
          <div class="suggestions"><button v-for="example in examples" :key="example" @click="draft = example; input?.focus()"><span>{{ example }}</span><ArrowUp :size="14" class="suggestion-arrow" /></button></div>
        </section>
        <div v-else class="message-list">
          <article v-for="m in messages" :key="m.id" class="message" :class="m.role">
            <template v-if="m.role === 'user'"><div class="message-label">你</div><div class="user-text">{{ m.content }}</div></template>
            <template v-else>
              <div class="message-label assistant-label"><Layers3 :size="16" /><span>Vulkan</span><span v-if="['retrieving', 'generating'].includes(m.status)" class="working"><LoaderCircle :size="13" />{{ statusLabels[m.status] }}</span></div>
              <div v-if="m.content" class="prose" @click="citationClick($event, m)" v-html="renderMarkdown(m.content)"></div>
              <div v-else-if="['retrieving', 'generating'].includes(m.status)" class="skeleton"><span></span><span></span></div>
              <p v-if="m.details.target_unspecified && m.content" class="environment-note">目标环境未指定；证据构建条件：Vulkan {{ m.details.profile?.version }}，请核对适用条件。</p>
              <p v-if="m.details.error" class="answer-error" role="alert">{{ m.details.error }}</p>
              <div v-if="!['retrieving', 'generating'].includes(m.status)" class="message-toolbar">
                <span class="completion-status" :class="{ warning: !['complete', 'needs_information'].includes(m.status) }"><Check v-if="m.status === 'complete'" :size="12" />{{ statusLabels[m.status] || m.status }}</span>
                <button v-if="m.evidence.length" class="text-button" @click="showEvidence(m)"><BookOpen :size="13" />{{ m.evidence.length }} 条证据</button>
                <span class="toolbar-spacer"></span>
                <button class="icon-button" aria-label="复制回答" @click="copy(m.content)"><Copy :size="14" /></button>
                <button v-if="m.parent_id" class="icon-button" :disabled="busy" aria-label="重新生成" @click="send(m.parent_id)"><RefreshCw :size="14" /></button>
              </div>
            </template>
          </article>
        </div>
      </div>
      <footer class="composer-area">
        <div v-if="status && (!status.generation.configured || !status.embedding.configured || !status.knowledge.ready)" class="setup-note"><span>{{ !status.generation.configured || !status.embedding.configured ? '请先配置后端模型服务，并导入资料。' : '知识库尚未就绪，请先导入资料。' }}</span></div>
        <form class="composer" @submit.prevent="send()">
          <textarea ref="input" v-model="draft" aria-label="输入 Vulkan 问题" placeholder="询问 Vulkan，或粘贴代码与报错…" maxlength="50000" :disabled="busy" @keydown="keydown"></textarea>
          <div class="composer-bottom"><span>Shift + Enter 换行</span><button v-if="busy" type="button" class="send-button stop-button" aria-label="停止生成" @click="stop"><Square :size="15" fill="currentColor" /></button><button v-else type="submit" class="send-button" aria-label="发送问题" :disabled="!draft.trim()"><ArrowUp :size="20" /></button></div>
        </form>
      </footer>
    </main>

    <NDrawer v-model:show="evidenceOpen" :width="drawerWidth" placement="right">
      <NDrawerContent title="证据原文" closable>
        <div class="evidence-choices"><button v-for="e in evidenceList" :key="e.number" :class="{ active: selectedEvidence?.number === e.number }" @click="selectedEvidence = e">{{ e.number }}</button></div>
        <template v-if="selectedEvidence">
          <NTag size="small" :bordered="false" type="default">{{ selectedEvidence.source === 'spec' ? 'Vulkan 规范' : 'Vulkan Guide' }}</NTag>
          <h2 class="evidence-title">{{ selectedEvidence.title }}</h2>
          <p class="evidence-condition">{{ conditionLabel(selectedEvidence) }}</p>
          <details v-if="(selectedEvidence.conditions.extensions as string[] | undefined)?.length" class="evidence-extensions"><summary>查看变体扩展集合</summary><p>{{ (selectedEvidence.conditions.extensions as string[]).join(', ') }}</p></details>
          <pre class="evidence-text">{{ selectedEvidence.text }}</pre>
          <p v-if="selectedEvidence.continuation" class="muted">这是章节的后续片段，请结合关联证据阅读。</p>
          <dl class="evidence-meta"><dt>源文件</dt><dd>{{ selectedEvidence.path }}</dd><dt>章节锚点</dt><dd>{{ selectedEvidence.anchor || '无显式锚点' }}</dd><dt>固定提交</dt><dd>{{ selectedEvidence.commit }}</dd><dt>许可</dt><dd>© The Khronos Group Inc. · CC-BY-4.0</dd></dl>
          <a v-if="/^https:\/\/docs\.vulkan\.org\//.test(selectedEvidence.official_url)" :href="selectedEvidence.official_url" class="official-link" target="_blank" rel="noopener noreferrer">打开官方页面<ExternalLink :size="14" /></a><p class="muted">官网页面可能更新，当前显示的是回答时保存的本地证据。</p>
        </template>
      </NDrawerContent>
    </NDrawer>

    <NModal v-model:show="settingsOpen" preset="card" title="会话与偏好" class="settings-modal" :style="{ width: '520px', maxWidth: 'calc(100vw - 32px)' }">
      <div class="settings-section"><h3>目标环境</h3><p class="muted">设置后，检索使用匹配的规范变体。修改只影响后续回答。</p><label class="field-label">Vulkan 版本</label><NSelect v-model:value="settingsVersion" :options="versions" /><label class="field-label">已启用扩展</label><NInput v-model:value="settingsExtensions" type="textarea" placeholder="例如 VK_KHR_synchronization2，多个扩展用换行或逗号分隔" :autosize="{ minRows: 2, maxRows: 5 }" /></div>
      <div class="settings-section"><h3>显示</h3><NSelect v-model:value="theme" :options="themes" /></div>
      <div class="settings-section service-status"><h3>服务与资料 <button class="icon-button" aria-label="刷新配置状态" @click="refreshStatus"><RefreshCw :size="14" /></button></h3><div><Cpu :size="15" /><span>生成模型</span><span>{{ status?.generation.configured ? status.generation.model : '未配置' }}</span></div><div><Cpu :size="15" /><span>向量模型</span><span>{{ status?.embedding.configured ? status.embedding.model : '未配置' }}</span></div><div><BookOpen :size="15" /><span>知识库</span><span>{{ status?.knowledge.ready ? `${status.knowledge.chunk_count} 个证据片段` : '未就绪' }}</span></div><template v-if="status?.knowledge.manifest"><p class="muted">规范 {{ status.knowledge.manifest.sources.spec.slice(0, 12) }} · Guide {{ status.knowledge.manifest.sources.guide.slice(0, 12) }}</p><p class="muted">已导入 {{ status.knowledge.manifest.profiles.length }} 个目标环境变体。</p></template><p class="muted">模型凭据在后端配置，页面仅展示状态。</p></div>
      <template #footer><div class="modal-footer"><NButton @click="settingsOpen = false">取消</NButton><NButton type="primary" :loading="savingSettings" :disabled="busy" @click="saveSettings">保存设置</NButton></div></template>
    </NModal>
  </div>
</template>
