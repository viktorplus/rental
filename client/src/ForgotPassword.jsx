import { Link } from 'react-router'
import { Field } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { useAction, useApp } from './hooks.js'

// auth/password-reset/ answers the same for every address: the page never tells whether the email has an account.
export default function ForgotPassword() {
  const { t, call } = useApp()
  const form = useAction((body) => call('auth/password-reset/', { method: 'POST', body }))

  return (
    <form className="page panel narrow" onSubmit={form.submit}>
      <h2>{t.auth.forgotTitle}</h2>
      <p className="muted">{t.auth.forgotHint}</p>
      <Field name="email" type="email" autoComplete="email" required />
      {form.done && <p className="notice">{t.auth.resetSent}</p>}
      <ErrorMessage error={form.error} />
      <button type="submit" className="primary" disabled={form.busy}>
        {t.auth.sendLink}
      </button>
      <p className="muted">
        <Link to="/login">{t.menu.login}</Link>
      </p>
    </form>
  )
}
