import { Link, useLocation } from 'react-router'
import { Field } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { useAction, useApp } from './hooks.js'

// Login by email and password: auth/login/ gives the pair of tokens. The registration sends here with its answer.
export default function LoginForm({ inDialog = false }) {
  const { t, call, login } = useApp()
  const { state } = useLocation()
  const form = useAction(async (body) => login(await call('auth/login/', { method: 'POST', body })))

  return (
    <form className="page panel narrow" onSubmit={form.submit}>
      <h2>{t.auth.login}</h2>
      {!inDialog && state?.registered && (
        <div className="notice">
          <strong>{t.auth.checkMail}</strong>
          <p>{state.registered}</p>
        </div>
      )}
      {!inDialog && state?.isLandlord && <p className="notice">{t.profile.verification}</p>}
      <Field name="email" type="email" autoComplete="email" defaultValue={state?.email} required />
      <Field name="password" type="password" autoComplete="current-password" required />
      <ErrorMessage error={form.error} />
      <button type="submit" className="primary" disabled={form.busy}>
        {t.menu.login}
      </button>
      <p className="muted">
        {/* in the dialog a new tab: the screen under it keeps what was typed */}
        <Link to="/forgot-password" {...(inDialog && { target: '_blank', rel: 'noreferrer' })}>
          {t.auth.forgot}
        </Link>
      </p>
      {!inDialog && (
        <p className="muted">
          {t.auth.noAccount}{' '}
          <Link to="/register" state={{ from: state?.from }}>
            {t.auth.createAccount}
          </Link>
        </p>
      )}
    </form>
  )
}
