const api = import.meta.env.VITE_API_BASE_URL || ''

export async function request<T = any>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = typeof FormData !== 'undefined' && init?.body instanceof FormData
  const headers = { ...(isFormData ? {} : { 'Content-Type': 'application/json' }), ...(init?.headers || {}) }
  const response = await fetch(`${api}${path}`, { ...init, headers })
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(body.detail || '请求失败')
  return body as T
}

export { api }
