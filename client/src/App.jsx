import { useCallback, useState } from 'react'
import { api } from './api.js'
import Catalog from './Catalog.jsx'
import Listing from './Listing.jsx'
import LoginForm from './LoginForm.jsx'
import Icon from './Icon.jsx'

// The page: the header with login, the catalog or one listing below. The tokens live in memory: a reload logs out.
export default function App() {
  const [session, setSession] = useState(null)
  const [loginOpen, setLoginOpen] = useState(false)
  const [listingId, setListingId] = useState(null)

  const token = session?.access
  // Every request of the page goes through call(): it adds the token; a 401 with a token means it expired - log out.
  const call = useCallback(
    async (path, options) => {
      try {
        return await api(path, { ...options, token })
      } catch (err) {
        if (err.status === 401 && token) setSession(null)
        throw err
      }
    },
    [token],
  )

  function login(tokens) {
    setSession(tokens)
    setLoginOpen(false)
  }

  async function logout() {
    // The refresh token goes to the blacklist; the page forgets both tokens even if the API did not answer.
    await call('auth/logout/', { method: 'POST', body: { refresh: session.refresh } }).catch(() => {})
    setSession(null)
  }

  return (
    <>
      <header className="top">
        <button type="button" className="logo" onClick={() => setListingId(null)}>
          <Icon name="logo" size={26} />
          Аренда
        </button>
        <div className="account">
          {session ? (
            <>
              <span className="muted">{session.email}</span>
              <button type="button" className="outline pill" onClick={logout}>
                Выйти
              </button>
            </>
          ) : (
            <button type="button" className="outline pill" onClick={() => setLoginOpen(!loginOpen)}>
              <Icon name="user" />
              Войти
            </button>
          )}
          {loginOpen && !session && <LoginForm call={call} onLogin={login} />}
        </div>
      </header>
      <main>
        {/* the catalog stays mounted while a listing is open: back to the results keeps the filters and the page */}
        <div hidden={listingId !== null}>
          <Catalog call={call} onOpen={setListingId} />
        </div>
        {listingId && (
          <Listing id={listingId} call={call} loggedIn={Boolean(session)} onBack={() => setListingId(null)} />
        )}
      </main>
    </>
  )
}
