import { Link, useSearchParams } from 'react-router'
import { Field } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { useAction, useApp } from './hooks.js'

// The link of the mail: the token and the password of the registration go to auth/confirm-email/; then the login.
// The password proves that the person who opens the link is the one who registered with it.
export default function ConfirmEmail() {
  const { t, call } = useApp()
  const [params] = useSearchParams()
  const token = params.get('token')
  const form = useAction((fields) => call('auth/confirm-email/', { method: 'POST', body: { ...fields, token } }))

  if (form.done) {
    return (
      <section className="page panel narrow">
        <h2>{t.auth.confirmEmail}</h2>
        <p className="notice">{t.auth.emailConfirmed}</p>
        <Link to="/login" className="outline">
          {t.menu.login}
        </Link>
      </section>
    )
  }
  return (
    <form className="page panel narrow" onSubmit={form.submit}>
      <h2>{t.auth.confirmEmail}</h2>
      {!token && <p className="error">{t.auth.noToken}</p>}
      <p className="muted">{t.auth.confirmHint}</p>
      <Field name="password" type="password" autoComplete="current-password" required />
      <ErrorMessage error={form.error} />
      <button type="submit" className="primary" disabled={form.busy || !token}>
        {t.auth.confirm}
      </button>
    </form>
  )
}
