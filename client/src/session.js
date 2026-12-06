// The pair of tokens. It lives in sessionStorage: a reload keeps the visitor logged in, a closed tab logs out.
import { api } from './api.js'

const STORAGE_KEY = 'session'

export const readSession = () => JSON.parse(sessionStorage.getItem(STORAGE_KEY))
export const saveSession = (tokens) => sessionStorage.setItem(STORAGE_KEY, JSON.stringify(tokens))
export const clearSession = () => sessionStorage.removeItem(STORAGE_KEY)

let refreshing = null

// Every refresh token works once, so the requests that meet an expired access token share one refresh.
function refresh() {
  refreshing ??= api('auth/refresh/', { method: 'POST', body: { refresh: readSession().refresh } })
    .then((tokens) => {
      // a logout during the refresh stays a logout
      if (readSession()) saveSession(tokens)
    })
    .finally(() => {
      refreshing = null
    })
  return refreshing
}

// api() with the token of the session. An expired token is refreshed and the request is sent once more; when the API
// refuses the refresh, the session is over: it is cleared, onExpired() is called and the error is marked `expired`.
export async function sessionApi(path, options, onExpired) {
  const access = readSession()?.access
  try {
    return await api(path, { ...options, token: access })
  } catch (err) {
    if (err.status !== 401 || !readSession()) throw err
  }
  try {
    if (readSession().access === access) await refresh()
  } catch (err) {
    if (err.status === 401) {
      clearSession()
      onExpired()
      // the login dialog tells about it: the screen under the dialog shows no error of its own
      err.expired = true
    }
    throw err
  }
  return api(path, { ...options, token: readSession()?.access })
}
