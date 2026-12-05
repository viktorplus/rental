import { Link, useSearchParams } from 'react-router'
import { Field } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { useAction, useApp } from './hooks.js'

// The link of the mail: the token and the new password pair go to auth/password-reset/confirm/; then the login.
export default function NewPassword() {
  const { t, call } = useApp()
  const [params] = useSearchParams()
  const token = params.get('token')
  const form = useAction((fields) => call('auth/password-reset/confirm/', { method: 'POST', body: { ...fields, token } }))

  if (form.done) {
    return (
      <section className="page panel narrow">
        <h2>{t.auth.newPassword}</h2>
        <p className="notice">{t.auth.passwordChanged}</p>
        <Link to="/login" className="outline">
          {t.menu.login}
        </Link>
      </section>
    )
  }
  return (
    <form className="page panel narrow" onSubmit={form.submit}>
      <h2>{t.auth.newPassword}</h2>
      {!token && <p className="error">{t.auth.noToken}</p>}
      <Field name="password" type="password" autoComplete="new-password" required />
      <Field name="password2" type="password" autoComplete="new-password" required />
      <ErrorMessage error={form.error} />
      <button type="submit" className="primary" disabled={form.busy || !token}>
        {t.save}
      </button>
    </form>
  )
}
