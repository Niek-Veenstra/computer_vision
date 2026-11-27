import type { PortalDocument } from '@/domain/document'
import { apiBaseUrl, handleUnauthorized } from './instance'

export type DocumentConnection = 'connecting' | 'live' | 'reconnecting' | 'unavailable'

async function readEvents(
  body: ReadableStream<Uint8Array>,
  onDocument: (document: PortalDocument) => void,
) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  let type = ''
  let data: string[] = []
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) return
      buffer += value

      let newline = buffer.indexOf('\n')
      while (newline !== -1) {
        const line = buffer.slice(0, newline).replace(/\r$/, '')
        buffer = buffer.slice(newline + 1)
        if (line === '') {
          if (type === 'document' && data.length) {
            onDocument(JSON.parse(data.join('\n')) as PortalDocument)
          }
          type = ''
          data = []
        } else if (line.startsWith('event:')) {
          type = line.slice(6).trim()
        } else if (line.startsWith('data:')) {
          data.push(line.slice(5).replace(/^ /, ''))
        }
        newline = buffer.indexOf('\n')
      }
    }
  } finally {
    await reader.cancel()
    reader.releaseLock()
  }
}

export function subscribeToDocument(
  id: string,
  onDocument: (document: PortalDocument) => void,
  onConnection: (state: DocumentConnection) => void,
) {
  const controller = new AbortController()
  const url = `${apiBaseUrl.replace(/\/$/, '')}/documents/${encodeURIComponent(id)}/events`
  let retry: ReturnType<typeof setTimeout> | undefined
  let delay = 1000

  async function connect() {
    try {
      const token = localStorage.getItem('token')
      const headers = new Headers({ Accept: 'text/event-stream' })
      if (token) headers.set('Authorization', `Bearer ${token}`)
      const response = await fetch(url, { headers, signal: controller.signal })
      if (controller.signal.aborted) return
      if (response.status === 401) {
        handleUnauthorized()
        return
      }
      if ([403, 404].includes(response.status)) {
        onConnection('unavailable')
        return
      }
      if (
        !response.ok ||
        !response.body ||
        !response.headers.get('Content-Type')?.startsWith('text/event-stream')
      ) {
        await response.body?.cancel()
        throw new Error('Could not open the document event stream.')
      }

      await readEvents(response.body, (document) => {
        if (controller.signal.aborted || document.id !== id) return
        delay = 1000
        onDocument(document)
        onConnection('live')
      })
    } catch {
      // Retry interrupted streams. The next connection starts with a fresh snapshot.
    }
    if (controller.signal.aborted) return
    onConnection('reconnecting')
    retry = setTimeout(() => void connect(), delay)
    delay = Math.min(delay * 2, 15_000)
  }

  onConnection('connecting')
  void connect()
  return () => {
    controller.abort()
    clearTimeout(retry)
  }
}
