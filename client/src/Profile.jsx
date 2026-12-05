import { Link } from 'react-router'
import { Field } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { useAction, useApp } from './hooks.js'

// The profile auth/me/: the name, the roles and the landlord role auth/become-landlord/.
export default function Profile() {
  const { t, call, me } = useApp()
  const profile = me.data
  const form = useAction(async (body) => me.setData(await call('auth/me/', { method: 'PATCH', body })))
  const role = useAction(async () => me.setData(await call('auth/become-landlord/', { method: 'POST' })))

  return (
    <section className="page narrow">
      <h2>{t.profile.title}</h2>
      <p className="muted">{profile.email}</p>
      <form className="panel" onSubmit={form.submit}>
        <Field name="first_name" defaultValue={profile.first_name} required />
        <Field name="last_name" defaultValue={profile.last_name} required />
        <ErrorMessage error={form.error} />
        <button type="submit" className="primary" disabled={form.busy}>
          {t.save}
        </button>
        {form.done && <p className="notice">{t.saved}</p>}
      </form>
      {/* the roles and the landlord role auth/become-landlord/ lets in; a moderator has neither */}
      {(profile.is_landlord || profile.is_tenant) && (
        <div className="panel">
          {/* a superuser has no role group */}
          {profile.groups.length > 0 && (
            <p>
              {t.profile.roles}: {profile.groups.map((group) => t.profile.role[group]).join(', ')}
            </p>
          )}
          {profile.is_landlord ? (
            <>
              {!profile.landlord_verified && <p className="notice">{t.profile.verification}</p>}
              <Link to="/my-listings" className="outline">
                {t.menu.listings}
              </Link>
            </>
          ) : (
            <>
              <p className="muted">{t.profile.becomeLandlordHint}</p>
              <button type="button" className="primary" disabled={role.busy} onClick={() => role.run()}>
                {t.profile.becomeLandlord}
              </button>
            </>
          )}
          <ErrorMessage error={role.error} />
        </div>
      )}
    </section>
  )
}
