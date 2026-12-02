import { useCallback, useState } from 'react'
import { api } from './api.js'
import Catalog from './Catalog.jsx'
import Listing from './Listing.jsx'
import LoginForm from './LoginForm.jsx'

// The page: login at the top, the catalog or one listing below. The tokens live in memory: a reload logs out.
export default function App() {
  const [session, setSession] = useState(null)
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

  async function logout() {
    // The refresh token goes to the blacklist; the page forgets both tokens even if the API did not answer.
    await call('auth/logout/', { method: 'POST', body: { refresh: session.refresh } }).catch(() => {})
    setSession(null)
  }

  return (
    <main>
      <header>
        <h1>Аренда жилья</h1>
        {session ? (
          <p>
            {session.email}{' '}
            <button type="button" onClick={logout}>
              Выйти
            </button>
          </p>
        ) : (
          <LoginForm call={call} onLogin={setSession} />
        )}
      </header>
      {/* the catalog stays mounted while a listing is open: back to the results keeps the filters and the page */}
      <div hidden={listingId !== null}>
        <Catalog call={call} onOpen={setListingId} />
      </div>
      {listingId && <Listing id={listingId} call={call} loggedIn={Boolean(session)} onBack={() => setListingId(null)} />}
    </main>
  )
}
