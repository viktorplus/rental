import { Link, useLocation, useNavigate } from 'react-router'
import { Field } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { useAction, useApp } from './hooks.js'

// Registration auth/register/: the API answers one sentence, the same for a free and a taken email; then comes the login.
export default function RegisterForm() {
  const { t, call } = useApp()
  const { state } = useLocation()
  const navigate = useNavigate()
  const form = useAction(async (fields) => {
    const isLandlord = fields.is_landlord === 'on'
    const answer = await call('auth/register/', { method: 'POST', body: { ...fields, is_landlord: isLandlord } })
    navigate('/login', { state: { from: state?.from, email: fields.email, registered: answer.detail, isLandlord } })
  })

  return (
    <form className="page panel narrow" onSubmit={form.submit}>
      <h2>{t.auth.register}</h2>
      <Field name="first_name" autoComplete="given-name" required />
      <Field name="last_name" autoComplete="family-name" required />
      <Field name="email" type="email" autoComplete="email" required />
      <Field name="password" type="password" autoComplete="new-password" required />
      <Field name="password2" type="password" autoComplete="new-password" required />
      <Field name="is_landlord" className="check" type="checkbox" />
      <ErrorMessage error={form.error} />
      <button type="submit" className="primary" disabled={form.busy}>
        {t.auth.createAccount}
      </button>
      <p className="muted">
        {t.auth.hasAccount}{' '}
        <Link to="/login" state={{ from: state?.from }}>
          {t.menu.login}
        </Link>
      </p>
    </form>
  )
}
