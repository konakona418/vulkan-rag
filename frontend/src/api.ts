export interface Conversation {
  id: string
  title: string
  target_version: string
  extensions: string[]
  updated_at: string
}

export interface Evidence {
  number: number
  id: string
  title: string
  text: string
  rich_html?: string
  source: 'spec' | 'guide'
  commit: string
  path: string
  anchor: string
  official_url: string
  conditions: Record<string, unknown>
  continuation: boolean
}

export interface Message {
  id: string
  parent_id: string | null
  role: 'user' | 'assistant'
  content: string
  status: string
  evidence: Evidence[]
  details: Record<string, any>
  created_at?: string
}

export interface ServiceStatus {
  generation: { configured: boolean; model: string }
  embedding: { configured: boolean; model: string }
  knowledge: {
    ready: boolean
    chunk_count: number
    build_id: string | null
    manifest: null | {
      sources: { spec: string; guide: string }
      profiles: { id: string; version: string; extensions: string[]; resolved_extensions: string[] }[]
      default_profile: string
    }
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch('/api' + path, {
    ...init, headers: { 'Content-Type': 'application/json', ...init.headers },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(typeof body.detail === 'string' ? body.detail : `请求失败（${response.status}）`)
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

export async function streamAnswer(
  path: string, body: unknown, signal: AbortSignal,
  onEvent: (kind: string, data: any) => void,
) {
  const response = await fetch('/api' + path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body), signal,
  })
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new Error(typeof data.detail === 'string' ? data.detail : `请求失败（${response.status}）`)
  }
  const reader = response.body?.getReader()
  if (!reader) throw new Error('浏览器无法读取流式响应')
  const decoder = new TextDecoder()
  let buffer = ''
  let complete = false
  try {
    while (true) {
      const { done, value } = await reader.read()
      buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, '\n')
      let split: number
      while ((split = buffer.indexOf('\n\n')) >= 0) {
        const frame = buffer.slice(0, split)
        buffer = buffer.slice(split + 2)
        const lines = frame.split('\n')
        const kind = lines.find(l => l.startsWith('event:'))?.slice(6).trim()
        const data = lines.filter(l => l.startsWith('data:')).map(l => l.slice(5).trim()).join('\n')
        if (kind && data) {
          onEvent(kind, JSON.parse(data))
          if (kind === 'done' || kind === 'error') complete = true
        }
      }
      if (done) break
    }
    if (!complete) throw new Error('连接提前中断，回答未完成，可以重试。')
  } finally {
    reader.releaseLock()
  }
}
