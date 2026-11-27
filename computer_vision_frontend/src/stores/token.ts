import { defineStore } from 'pinia'
import { useUserStore } from '@/stores/user'

export const useTokenStore = defineStore('token', {
  state: () => ({
    token: null as string | null,
  }),
  getters: {
    userId(state): string | null {
      const token = state.token ?? localStorage.getItem('token')
      if (!token) return null
      try {
        const payload = token.split('.')[1]
        if (!payload) return null
        const base64 = payload.replace(/-/g, '+').replace(/_/g, '/')
        const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, '=')
        const decoded: unknown = JSON.parse(atob(padded))
        if (
          typeof decoded === 'object' &&
          decoded !== null &&
          'sub' in decoded &&
          typeof decoded.sub === 'string'
        ) {
          return decoded.sub
        }
      } catch {
        return null
      }
      return null
    },
  },
  actions: {
    setToken(token: string | null) {
      if (this.token !== token) useUserStore().setUser(null)
      this.token = token
      if (token) {
        localStorage.setItem('token', token)
      } else {
        localStorage.removeItem('token')
      }
    },
    loadTokenFromStorage() {
      const t = localStorage.getItem('token')
      if (t) this.token = t
    },
  },
})
