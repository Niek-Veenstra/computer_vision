import { ref, watch } from 'vue'
import router from '@/router'
import { useTokenStore } from '@/stores/token'

export interface ServerEvent {
  type: string
  data: Record<string, unknown>
}

const listeners = new Set<(event: ServerEvent) => void>()
export const eventConnectionStatus = ref<'disconnected' | 'connecting' | 'connected'>('disconnected')

export function onServerEvent(listener: (event: ServerEvent) => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

function dispatch(frame: string) {
  const lines = frame.split('\n')
  // Named events are transport messages (connected and heartbeat).
  if (lines.some((line) => line.startsWith('event:'))) return
  const data = lines.filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).replace(/^ /, '')).join('\n')
  if (!data) return
  let event: ServerEvent
  try {
    const value: unknown = JSON.parse(data)
    if (typeof value !== 'object' || value === null ||
        !('type' in value) || typeof value.type !== 'string' ||
        !('data' in value) || typeof value.data !== 'object' ||
        value.data === null || Array.isArray(value.data)) return
    event = value as ServerEvent
  } catch {
    return
  }
  for (const listener of listeners) {
    try {
      listener(event)
    } catch (error) {
      console.error('Server event listener failed', error)
    }
  }
}

async function readStream(response: Response, signal: AbortSignal) {
  if (!response.body) throw new Error('Missing event stream')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      buffer = buffer.replace(/\r\n/g, '\n')
      let boundary = buffer.indexOf('\n\n')
      while (boundary !== -1) {
        if (signal.aborted) return
        dispatch(buffer.slice(0, boundary))
        buffer = buffer.slice(boundary + 2)
        boundary = buffer.indexOf('\n\n')
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

/** Call once from the app root; cleanup also handles token changes and logout. */
export function startServerEvents() {
  const tokens = useTokenStore()
  return watch(
    () => tokens.token,
    (token, _previous, onCleanup) => {
      eventConnectionStatus.value = 'disconnected'
      if (!token) return
      const controller = new AbortController()
      let retryTimer: ReturnType<typeof setTimeout> | undefined
      let delay = 1000
      onCleanup(() => {
        controller.abort()
        clearTimeout(retryTimer)
        eventConnectionStatus.value = 'disconnected'
      })

      async function connect() {
        if (controller.signal.aborted) return
        eventConnectionStatus.value = 'connecting'
        try {
          const baseUrl = (import.meta.env.VITE_API_URL || 'http://localhost:3000').replace(/\/$/, '')
          const response = await fetch(`${baseUrl}/events`, {
            headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
            signal: controller.signal,
            cache: 'no-store',
          })
          if (controller.signal.aborted) {
            await response.body?.cancel()
            return
          }
          if (response.status === 401 || response.status === 403) {
            await response.body?.cancel()
            tokens.setToken(null)
            const current = router.currentRoute.value
            if (current.name !== 'login' && current.name !== 'register') {
              void router.replace({ name: 'login', query: { redirect: current.fullPath } })
            }
            return
          }
          if (!response.ok || !response.headers.get('content-type')?.includes('text/event-stream')) {
            await response.body?.cancel()
            throw new Error('Event stream unavailable')
          }
          eventConnectionStatus.value = 'connected'
          const connectedAt = Date.now()
          await readStream(response, controller.signal)
          if (Date.now() - connectedAt >= 15000) delay = 1000
        } catch {
          // Network failures retry below; aborts belong to logout or a new token.
        }
        if (controller.signal.aborted) return
        eventConnectionStatus.value = 'disconnected'
        retryTimer = setTimeout(() => { void connect() }, delay)
        delay = Math.min(delay * 2, 30000)
      }
      void connect()
    },
    { immediate: true, flush: 'sync' },
  )
}

