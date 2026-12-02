// One function for every API call: JSON in and out, the access token in the Authorization header.

const API_ROOT = '/api/v1/'

export class ApiError extends Error {
  constructor(status, body) {
    super(body?.detail ?? `HTTP ${status}`)
    this.status = status
    this.code = body?.code
    this.fields = body?.fields
  }
}

// path is relative to /api/v1/ ("listings/"); params become the query string, empty values are left out.
export async function api(path, { method = 'GET', params, body, token } = {}) {
  const query = new URLSearchParams(
    Object.entries(params ?? {}).filter(([, value]) => value !== '' && value != null),
  )
  const url = API_ROOT + path + (query.size ? `?${query}` : '')
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (token) headers.Authorization = `Bearer ${token}`
  // credentials: 'omit' - fetch neither sends nor accepts cookies: login is only the Bearer header, the token lives in page memory.
  const response = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'omit',
  })
  const data = response.status === 204 ? null : await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(response.status, data)
  return data
}
