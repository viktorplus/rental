import { useEffect } from 'react'
import { Link, useSearchParams } from 'react-router'
import ErrorMessage from './ErrorMessage.jsx'
import { useAction, useApp } from './hooks.js'

// The link of the mail: the token goes to auth/confirm-email/ once the page opens; the way on is the login.
export default function ConfirmEmail() {
  const { t, call } = useApp()
  const [params] = useSearchParams()
  const token = params.get('token')
  const confirm = useAction(() => call('auth/confirm-email/', { method: 'POST', body: { token } }))

  // oxlint-disable-next-line react/exhaustive-deps
  useEffect(() => void (token && confirm.run()), [token])

  return (
    <section className="page panel narrow">
      <h2>{t.auth.confirmEmail}</h2>
      {!token && <p className="error">{t.auth.noToken}</p>}
      {token && !confirm.done && !confirm.error && <p className="muted">{t.loading}</p>}
      {confirm.done && <p className="notice">{t.auth.emailConfirmed}</p>}
      <ErrorMessage error={confirm.error} />
      <Link to="/login" className="outline">
        {t.menu.login}
      </Link>
    </section>
  )
}
