import { type UseFetchOptions } from '@vueuse/core'
import { useFetch } from './instance'
import type { User } from '@/domain/user'

const accountFetchOptions: UseFetchOptions = {
  immediate: false,
  beforeFetch({ options }) {
    const token = localStorage.getItem('token')
    const headers = new Headers(options.headers)
    if (token) headers.set('Authorization', `Bearer ${token}`)
    return { options: { ...options, headers } }
  },
}

type CreateUserRequestBody = {
  firstName: string
  lastName: string
  email: string
  password: string
  birthDate: string
}

export function createUser(
  { firstName, lastName, email, password, birthDate }: CreateUserRequestBody,
  options?: UseFetchOptions,
) {
  return useFetch('/users', options ?? {})
    .post({ firstName, lastName, email, password, birthDate })
    .json()
}

export function getUser(id: string) {
  return useFetch(`/users/${encodeURIComponent(id)}`, {}, accountFetchOptions).get().json<User>()
}

type UpdateUserRequest = {
  firstName?: string
  lastName?: string
  email?: string
  logoDataUrl?: string | null
} & (
  | { password: string; currentPassword: string }
  | { password?: never; currentPassword?: never }
)

export function updateUser(id: string, body: UpdateUserRequest) {
  return useFetch(`/users/${encodeURIComponent(id)}`, {}, accountFetchOptions).patch(body).json<User>()
}
