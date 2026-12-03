// One function for every API call: JSON (or a FormData with a file) in, JSON out, the access token in the Authorization header.

const API_ROOT = '/api/v1/'

// status 0 means there was no answer at all; detail is the text of the API, missing when the answer is not from the API.
export class ApiError extends Error {
  constructor(status, body) {
    super(body?.detail ?? `HTTP ${status}`)
    this.status = status
    this.detail = body?.detail
    this.code = body?.code
    this.fields = body?.fields
  }
}

// path is relative to /api/v1/ ("listings/"); params become the query string, empty values are left out.
export async function api(path, { method = 'GET', params, body, token, language } = {}) {
  const query = new URLSearchParams(
    Object.entries(params ?? {}).filter(([, value]) => value !== '' && value != null),
  )
  const url = API_ROOT + path + (query.size ? `?${query}` : '')
  const headers = { Accept: 'application/json' }
  // The browser writes the Content-Type of a FormData itself: it holds the boundary of the parts.
  const isJson = body !== undefined && !(body instanceof FormData)
  if (isJson) headers['Content-Type'] = 'application/json'
  if (language) headers['Accept-Language'] = language
  if (token) headers.Authorization = `Bearer ${token}`
  // credentials: 'omit' - fetch neither sends nor accepts cookies: login is only the Bearer header.
  const response = await fetch(url, {
    method,
    headers,
    body: isJson ? JSON.stringify(body) : body,
    credentials: 'omit',
  }).catch(() => {
    throw new ApiError(0)
  })
  const data = response.status === 204 ? null : await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(response.status, data)
  return data
}
