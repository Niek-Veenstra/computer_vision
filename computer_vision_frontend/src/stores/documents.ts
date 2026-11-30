import { defineStore } from 'pinia'
import { onScopeDispose, ref, watch } from 'vue'
import type { UseFetchReturn } from '@vueuse/core'
import type { JSONContent } from '@tiptap/vue-3'
import type { PortalDocument } from '@/domain/document'
import { ApiError } from '@/fetch/instance'
import { onServerEvent } from '@/services/server-events'
import { useTokenStore } from '@/stores/token'
import {
  createDocument,
  deleteDocument,
  getDocument,
  listDocuments,
  updateDocument,
} from '@/fetch/documents'

type Changes = { title?: string; content?: JSONContent }
type SaveState = 'saving' | 'saved' | 'error' | 'conflict'

async function executeDocumentFetch<T>(request: UseFetchReturn<T>): Promise<T> {
  await request.execute()
  if (request.error.value) throw request.error.value
  if (request.data.value === null) throw new Error('The document response was empty.')
  return request.data.value
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong. Try again.'
}

export const useDocumentsStore = defineStore('documents', () => {
  const documents = ref<PortalDocument[]>([])
  const loading = ref(false)
  const creating = ref(false)
  const deleting = ref(new Set<string>())
  const loadError = ref('')
  const createError = ref('')
  const saveState = ref<Record<string, SaveState>>({})
  const saveErrors = ref<Record<string, string>>({})

  const pending = new Map<string, Changes>()
  const timers = new Map<string, ReturnType<typeof setTimeout>>()
  const saving = new Set<string>()
  const removedDuringList = new Set<string>()
  const remoteUpdates = new Map<string, PortalDocument>()
  let listRequest: Promise<void> | null = null


  const markerVersions = new Map<string, number>()
  const refreshing = new Set<string>()
  const tokenStore = useTokenStore()

  const stopEvents = onServerEvent((event) => {
    if (event.type !== 'document.marker.updated') return
    const { documentId, markerId, version } = event.data
    if (typeof documentId !== 'string' || typeof markerId !== 'string' ||
        typeof version !== 'number' || !Number.isSafeInteger(version)) return
    markerVersions.set(documentId, Math.max(markerVersions.get(documentId) ?? 0, version))
    void refreshMarkers(documentId)
  })
  onScopeDispose(stopEvents)
  watch(() => tokenStore.token, () => markerVersions.clear(), { flush: 'sync' })

  async function refreshMarkers(id: string) {
    const requiredVersion = markerVersions.get(id)
    const current = documents.value.find((item) => item.id === id)
    if (!requiredVersion || !current || deleting.value.has(id) || saving.has(id) || refreshing.has(id)) return
    if (current.version >= requiredVersion) {
      markerVersions.delete(id)
      return
    }
    const token = tokenStore.token
    refreshing.add(id)
    let retryAfterSave = false
    try {
      const latest = await executeDocumentFetch(getDocument(id))
      const document = documents.value.find((item) => item.id === id)
      if (token !== tokenStore.token || !document || deleting.value.has(id)) return
      if (saving.has(id)) {
        retryAfterSave = true
        return
      }
      if (latest.version <= document.version) return
      if (pending.has(id) || saveState.value[id] === 'conflict') {
        clearTimeout(timers.get(id))
        timers.delete(id)
        saveState.value[id] = 'conflict'
        saveErrors.value[id] = 'A scanner updated this document. Your local edits have been kept. Copy them before reloading the latest version.'
        return
      }
      upsert(latest)
      saveState.value[id] = 'saved'
      saveErrors.value[id] = ''
      if (latest.version >= (markerVersions.get(id) ?? 0)) markerVersions.delete(id)
    } catch (error) {
      if (token === tokenStore.token && documents.value.some((item) => item.id === id)) {
        saveErrors.value[id] = 'Could not refresh scanner results. ' + errorMessage(error)
        saveState.value[id] = 'conflict'
      }
    } finally {
      refreshing.delete(id)
      if (token === tokenStore.token && saveState.value[id] !== 'conflict' &&
          (retryAfterSave || (markerVersions.get(id) ?? 0) > requiredVersion)) {
        void refreshMarkers(id)
      }
    }
  }

  function upsert(document: PortalDocument) {
    const index = documents.value.findIndex((item) => item.id === document.id)
    if (index === -1) documents.value.unshift(document)
    else documents.value[index] = document
    if (!saveState.value[document.id]) saveState.value[document.id] = 'saved'
  }

  function load() {
    if (listRequest) return listRequest
    loading.value = true
    loadError.value = ''
    listRequest = executeDocumentFetch(listDocuments())
      .then((result) => {
        const visibleDocuments = result.filter((document) => !removedDuringList.has(document.id))
        const localEdits = documents.value.filter(
          (document) => pending.has(document.id) || saving.has(document.id),
        )
        const editedById = new Map(localEdits.map((document) => [document.id, document]))
        const returnedIds = new Set(visibleDocuments.map((document) => document.id))
        documents.value = [
          ...result.map((document) => editedById.get(document.id) ?? document),
          ...localEdits.filter((document) => !returnedIds.has(document.id)),
        ]
        for (const document of visibleDocuments) {
          if (!saveState.value[document.id]) saveState.value[document.id] = 'saved'
          void refreshMarkers(document.id)
        }
      })
      .catch((error: unknown) => {
        loadError.value = errorMessage(error)
      })
      .finally(() => {
        removedDuringList.clear()
        loading.value = false
        listRequest = null
      })
    return listRequest
  }

  async function loadOne(id: string) {
    const cached = documents.value.find((item) => item.id === id)
    if (cached) {
      await refreshMarkers(id)
      return documents.value.find((item) => item.id === id) ?? cached
    }
    loadError.value = ''
    try {
      const document = await executeDocumentFetch(getDocument(id))
      upsert(document)
      await refreshMarkers(id)
      return documents.value.find((item) => item.id === id) ?? document
    } catch (error) {
      loadError.value = errorMessage(error)
      return null
    }
  }

  function receiveLiveDocument(document: PortalDocument) {
    const { id, version } = document
    const current = documents.value.find((item) => item.id === id)
    if (current && current.version >= version) return
    if (pending.has(id) || saving.has(id)) {
      const deferred = remoteUpdates.get(id)
      if (!deferred || version > deferred.version) remoteUpdates.set(id, document)
      return
    }
    upsert(document)
  }

  async function create() {
    if (creating.value) return null
    creating.value = true
    createError.value = ''
    try {
      const document = await executeDocumentFetch(
        createDocument('Untitled document', {
          type: 'doc',
          content: [{ type: 'paragraph' }],
        }),
      )
      upsert(document)
      saveState.value[document.id] = 'saved'
      return document
    } catch (error) {
      createError.value = errorMessage(error)
      return null
    } finally {
      creating.value = false
    }
  }

  async function remove(id: string) {
    if (deleting.value.has(id)) return false
    deleting.value.add(id)
    try {
      const request = deleteDocument(id)
      await request.execute()
      const error = request.error.value
      if (error && !(error instanceof ApiError && error.status === 404)) throw error

      if (listRequest) removedDuringList.add(id)
      const timer = timers.get(id)
      if (timer) clearTimeout(timer)
      timers.delete(id)
      pending.delete(id)
      documents.value = documents.value.filter((document) => document.id !== id)
      delete saveState.value[id]
      delete saveErrors.value[id]
      return true
    } finally {
      deleting.value.delete(id)
      if (saveState.value[id] === 'saving' && pending.has(id)) void saveNow(id)
    }
  }

  function update(id: string, changes: Changes) {
    const document = documents.value.find((item) => item.id === id)
    if (!document) return
    const normalized = {
      ...changes,
      ...(changes.title !== undefined && { title: changes.title.trim() || 'Untitled document' }),
    }
    Object.assign(document, normalized)
    pending.set(id, { ...pending.get(id), ...normalized })
    if (saveState.value[id] === 'conflict') return
    saveState.value[id] = 'saving'
    const timer = timers.get(id)
    if (timer) clearTimeout(timer)
    timers.set(
      id,
      setTimeout(() => void saveNow(id), 700),
    )
  }

  async function saveNow(id: string) {
    const timer = timers.get(id)
    if (timer) clearTimeout(timer)
    timers.delete(id)
    if (deleting.value.has(id) || saving.has(id) || saveState.value[id] === 'conflict') return

    const changes = pending.get(id)
    const document = documents.value.find((item) => item.id === id)
    if (!changes || !document) return
    pending.delete(id)
    saving.add(id)
    saveState.value[id] = 'saving'
    try {
      const saved = await executeDocumentFetch(updateDocument(id, document.version, changes))
      const current = documents.value.find((item) => item.id === id)
      if (!current) return
      current.version = saved.version
      current.updatedAt = saved.updatedAt
      current.updatedById = saved.updatedById
      if (!pending.has(id)) Object.assign(current, saved)
      saveErrors.value[id] = ''
      saveState.value[id] = pending.has(id) ? 'saving' : 'saved'
    } catch (error) {
      if (!documents.value.some((item) => item.id === id)) return
      pending.set(id, { ...changes, ...pending.get(id) })
      const conflict = error instanceof ApiError && error.status === 409
      saveState.value[id] = conflict ? 'conflict' : 'error'
      saveErrors.value[id] = conflict
        ? 'This document changed on the server. Your edits are still on this page. Copy them before reloading the latest version.'
        : errorMessage(error)
    } finally {
      saving.delete(id)
      const deferred = remoteUpdates.get(id)
      if (deferred && !pending.has(id)) {
        remoteUpdates.delete(id)
        receiveLiveDocument(deferred)
      }
      if (saveState.value[id] === 'saving' && pending.has(id)) void saveNow(id)
    }
  }

  function retrySave(id: string) {
    if (saveState.value[id] !== 'error') return
    saveState.value[id] = 'saving'
    void saveNow(id)
  }

  async function reloadOne(id: string) {
    if (deleting.value.has(id) || saving.has(id)) return
    try {
      const document = await executeDocumentFetch(getDocument(id))
      pending.delete(id)
      const timer = timers.get(id)
      if (timer) clearTimeout(timer)
      timers.delete(id)
      upsert(document)
      saveErrors.value[id] = ''
      saveState.value[id] = 'saved'
      return document
    } catch (error) {
      if (documents.value.some((item) => item.id === id)) {
        saveErrors.value[id] = errorMessage(error)
      }
      return null
    }
  }

  return {
    documents,
    loading,
    creating,
    deleting,
    loadError,
    createError,
    saveState,
    saveErrors,
    load,
    loadOne,
    create,
    remove,
    update,
    saveNow,
    retrySave,
    reloadOne,
    receiveLiveDocument,
  }
})
