import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, Navigate, Outlet, Route, Routes, useLocation, useNavigationType } from 'react-router'
import { api } from './api.js'
import Bookings from './Bookings.jsx'
import Catalog from './Catalog.jsx'
import ConfirmEmail from './ConfirmEmail.jsx'
import { LoadStatus, NotFound } from './controls.jsx'
import { formats } from './format.js'
import { AppContext, useApp, useLoad } from './hooks.js'
import { DICTIONARIES, readLanguage, saveLanguage } from './i18n/index.js'
import ForgotPassword from './ForgotPassword.jsx'
import Icon from './Icon.jsx'
import Listing from './Listing.jsx'
import ListingEditor from './ListingEditor.jsx'
import LoginForm from './LoginForm.jsx'
import MyListings from './MyListings.jsx'
import NewPassword from './NewPassword.jsx'
import Profile from './Profile.jsx'
import RegisterForm from './RegisterForm.jsx'
import { clearSession, readSession, saveSession, sessionApi } from './session.js'

// The page: the language, the session, the header with the menu and the screens below.
export default function App() {
  const [language, setLanguage] = useState(readLanguage)
  const [loggedIn, setLoggedIn] = useState(() => readSession() !== null)
  const [expired, setExpired] = useState(false)
  const location = useLocation()
  const navigationType = useNavigationType()
  const t = DICTIONARIES[language]

  // Every request of the page goes through call(). A new language or login makes a new call(), and the screens load
  // their data again: texts of the API come in the language of the page.
  const call = useCallback(
    (path, options) =>
      sessionApi(path, { language, ...options }, () => {
        setLoggedIn(false)
        setExpired(true)
      }),
    // oxlint-disable-next-line react/exhaustive-deps
    [language, loggedIn],
  )
  const loadedMe = useLoad(call, loggedIn ? 'auth/me/' : null)
  // An expired login keeps the screen under the login dialog: the last profile stays until the new login loads its own,
  // so the screen is not replaced by the loading status and keeps its forms. A logout or a closed dialog forgets it.
  const [lastMe, setLastMe] = useState(null)
  if (loadedMe.data && loadedMe.data !== lastMe) setLastMe(loadedMe.data)
  const keepLast = lastMe !== null && !loadedMe.data && (expired || loggedIn)
  const me = useMemo(() => (keepLast ? { ...loadedMe, data: lastMe } : loadedMe), [keepLast, loadedMe, lastMe])

  useEffect(() => {
    document.documentElement.lang = language
    document.title = t.title
  }, [language, t])

  // A new screen starts at its top; back returns to the old place by itself.
  useEffect(() => {
    if (navigationType === 'PUSH') window.scrollTo(0, 0)
  }, [location.key, navigationType])

  function changeLanguage(event) {
    saveLanguage(event.target.value)
    setLanguage(event.target.value)
  }

  function login(tokens) {
    saveSession(tokens)
    setExpired(false)
    setLoggedIn(true)
  }

  function logout() {
    // The refresh token goes to the blacklist; the page forgets both tokens even if the API does not answer.
    api('auth/logout/', { method: 'POST', body: { refresh: readSession().refresh } }).catch(() => {})
    clearSession()
    setLoggedIn(false)
    setLastMe(null)
  }

  const app = useMemo(
    () => ({ t, language, ...formats(language), call, loggedIn, expired, me, login }),
    [t, language, call, loggedIn, expired, me],
  )

  return (
    <AppContext value={app}>
      <header className="top">
        <Link to="/" className="logo">
          <Icon name="logo" size={26} />
          {t.brand}
        </Link>
        <div className="account">
          <select className="language" aria-label={t.language} value={language} onChange={changeLanguage}>
            {Object.keys(DICTIONARIES).map((value) => (
              <option key={value} value={value}>
                {value.toUpperCase()}
              </option>
            ))}
          </select>
          {loggedIn ? (
            <Menu onLogout={logout} />
          ) : (
            <Link to="/login" className="outline pill">
              <Icon name="user" />
              {t.menu.login}
            </Link>
          )}
        </div>
      </header>
      <main>
        {expired && !loggedIn && location.pathname !== '/login' && (
          <div className="overlay">
            <div role="dialog" aria-modal="true" aria-label={t.auth.login} className="dialog">
              <p className="notice expired" role="alert">
                {t.sessionExpired}
                <button
                  type="button"
                  onClick={() => {
                    setExpired(false)
                    setLastMe(null)
                  }}
                >
                  {t.close}
                </button>
              </p>
              <LoginForm inDialog />
            </div>
          </div>
        )}
        <Routes>
          <Route path="/" element={<Catalog />} />
          {/* the key: a listing loaded for its owner is not shown after the logout */}
          <Route path="/listings/:id" element={<Listing key={loggedIn || expired} />} />
          <Route path="/login" element={loggedIn ? <Navigate to={location.state?.from ?? '/'} replace /> : <LoginForm />} />
          <Route path="/register" element={<RegisterForm />} />
          <Route path="/confirm-email" element={<ConfirmEmail />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/new-password" element={<NewPassword />} />
          <Route element={<LoggedIn />}>
            <Route path="/profile" element={<Profile />} />
            <Route path="/bookings" element={<Bookings key="mine" />} />
            <Route element={<LandlordOnly />}>
              <Route path="/requests" element={<Bookings key="incoming" incoming />} />
              <Route path="/my-listings" element={<MyListings />} />
              <Route path="/my-listings/new" element={<ListingEditor key="new" />} />
              <Route path="/my-listings/:id" element={<ListingEditor key="edit" />} />
            </Route>
          </Route>
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </AppContext>
  )
}

// The menu of a logged-in visitor: a popover, the browser closes it on Esc and on a click outside.
function Menu({ onLogout }) {
  const { t, me } = useApp()
  const isLandlord = me.data?.is_landlord
  return (
    <>
      <button type="button" className="outline pill" popoverTarget="menu">
        <Icon name="user" />
        {me.data?.first_name ?? t.menu.open}
      </button>
      <nav id="menu" popover="auto" onClick={(event) => event.currentTarget.hidePopover()}>
        <span className="muted">{me.data?.email}</span>
        <Link to="/profile">{t.menu.profile}</Link>
        <Link to="/bookings">{t.menu.bookings}</Link>
        {isLandlord && <Link to="/my-listings">{t.menu.listings}</Link>}
        {isLandlord && <Link to="/requests">{t.menu.requests}</Link>}
        <button type="button" onClick={onLogout}>
          {t.menu.logout}
        </button>
      </nav>
    </>
  )
}

// Screens for a logged-in visitor: a guest gets the login form at the same address, then the screen itself.
function LoggedIn() {
  const { loggedIn, expired, me } = useApp()
  // After an expired login the screen stays (the login dialog lies over it): its forms keep what was typed.
  if (!loggedIn && !expired) return <LoginForm />
  return me.data ? <Outlet /> : <LoadStatus load={me} />
}

// The way to the landlord role is offered only to whom auth/become-landlord/ lets in (is_tenant); a moderator has none.
function LandlordOnly() {
  const { t, me } = useApp()
  if (me.data.is_landlord) return <Outlet />
  return (
    <section className="page">
      <p className="notice">
        {t.profile.landlordOnly}
        {me.data.is_tenant && ` ${t.profile.becomeInProfile}`}
      </p>
      <Link to={me.data.is_tenant ? '/profile' : '/'} className="outline">
        {me.data.is_tenant ? t.menu.profile : t.toCatalog}
      </Link>
    </section>
  )
}
