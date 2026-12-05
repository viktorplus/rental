import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { ConfirmButton, Field, LoadStatus, Pages } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { today } from './format.js'
import { useAction, useApp, useLoad, useLoadAll } from './hooks.js'

const RATINGS = [5, 4, 3, 2, 1]

// My bookings as a tenant (bookings/) or the requests for my listings (bookings/incoming/).
export default function Bookings({ incoming }) {
  const { t, call } = useApp()
  const [query, setQuery] = useSearchParams()
  const filters = Object.fromEntries(query)
  const load = useLoad(call, incoming ? 'bookings/incoming/' : 'bookings/', { params: filters })
  const bookings = load.data

  // Another state or listing shows another list: it starts from the first page.
  const apply = (change) =>
    setQuery(Object.entries({ ...filters, ...change, page: '' }).filter(([, value]) => value !== ''))

  return (
    <section className="page">
      <h2>{incoming ? t.menu.requests : t.menu.bookings}</h2>
      <div className="types">
        {Object.entries(t.bookings.states).map(([state, label]) => (
          <button
            key={state}
            type="button"
            className={(filters.state ?? '') === state ? 'type active' : 'type'}
            onClick={() => apply({ state })}
          >
            {label}
          </button>
        ))}
      </div>
      {incoming && <ListingFilter value={filters.listing ?? ''} onChange={(listing) => apply({ listing })} />}
      <LoadStatus load={load} />
      {bookings?.count === 0 && (
        <p className="empty">
          {!incoming ? t.bookings.empty : filters.listing ? t.bookings.listingEmpty : t.bookings.requestsEmpty}
        </p>
      )}
      {bookings?.count > 0 && (
        <>
          <ul className="list">
            {bookings.results.map((booking) => (
              <Booking key={booking.id} booking={booking} incoming={incoming} onChange={load.reload} />
            ))}
          </ul>
          <Pages data={bookings} page={Number(filters.page ?? 1)} onPage={(page) => setQuery({ ...filters, page })} />
        </>
      )}
    </section>
  )
}

// The listings of the landlord: the requests for one of them or for all.
function ListingFilter({ value, onChange }) {
  const { t, call } = useApp()
  const load = useLoadAll(call, 'listings/my/')
  if (!load.data) return <ErrorMessage error={load.error} />
  return (
    <Field name="listing">
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">{t.catalog.all}</option>
        {/* the address of the page can name a deleted listing or another landlord's one: the API shows no requests */}
        {value && !load.data.some(({ id }) => id === value) && (
          <option value={value}>{t.bookings.unknownListing}</option>
        )}
        {load.data.map(({ id, title, address }) => (
          <option key={id} value={id}>
            {title} · {address.street} {address.house_number}
            {address.apartment && `/${address.apartment}`}
          </option>
        ))}
      </select>
    </Field>
  )
}

// One booking with the actions that fit its status and side; the API decides whether an action is still allowed.
function Booking({ booking, incoming, onChange }) {
  const { t, call, day, money } = useApp()
  const [cancelling, setCancelling] = useState(false)

  const post = (action, body) => call(`bookings/${booking.id}/${action}/`, { method: 'POST', body })
  const answer = useAction(async (action) => {
    await post(action)
    onChange()
  })
  const cancel = useAction(async (reason) => {
    await post('cancel', reason)
    setCancelling(false)
    onChange()
  })

  const isOver = booking.end_date <= today()
  const canAnswer = incoming && booking.status === 'pending'
  const canCancel = !isOver && (booking.status === 'confirmed' || (!incoming && booking.status === 'pending'))

  return (
    <li className="panel">
      <div className="card-row">
        <Link to={`/listings/${booking.listing}`}>
          <strong>{booking.listing_title}</strong>
        </Link>
        <span className={`status ${booking.status}`}>{t.bookings.status[booking.status]}</span>
      </div>
      <p>
        {day(booking.start_date)} — {day(booking.end_date)} · {t.bookings.nights(booking.nights)} ·{' '}
        {t.bookings.guests(booking.guests)} · <strong>{money(booking.total_price)}</strong>
      </p>
      {incoming && booking.tenant_name && <p>{t.bookings.tenant(booking.tenant_name)}</p>}
      {booking.cancellation_reason && <p className="muted">{t.bookings.reason(booking.cancellation_reason)}</p>}

      {canAnswer && (
        <div className="actions">
          <button type="button" className="primary" disabled={answer.busy} onClick={() => answer.run('confirm')}>
            {t.bookings.confirm}
          </button>
          <ConfirmButton disabled={answer.busy} onConfirm={() => answer.run('reject')}>
            {t.bookings.reject}
          </ConfirmButton>
        </div>
      )}
      <ErrorMessage error={answer.error} />

      {canCancel && !cancelling && (
        <div className="actions">
          <button type="button" className="outline danger" onClick={() => setCancelling(true)}>
            {t.bookings.cancel}
          </button>
        </div>
      )}
      {canCancel && cancelling && (
        <form className="form" onSubmit={cancel.submit}>
          {/* the landlord must give a reason, the tenant may */}
          <Field name="reason" className="field wide" required={incoming} />
          <ErrorMessage error={cancel.error} />
          <div className="actions">
            <button type="submit" className="outline danger" disabled={cancel.busy}>
              {t.bookings.cancel}
            </button>
            <button type="button" className="outline" onClick={() => setCancelling(false)}>
              {t.back}
            </button>
          </div>
        </form>
      )}

      {(booking.review || booking.can_review) && <Review booking={booking} onChange={onChange} />}
    </li>
  )
}

// The review of a stay that is over: write it (reviews/), then change or delete it (reviews/{pk}/).
function Review({ booking, onChange }) {
  const { t, call } = useApp()
  const [editing, setEditing] = useState(false)
  const { review } = booking

  const save = useAction(async (body) => {
    if (review) {
      await call(`reviews/${review.id}/`, { method: 'PATCH', body })
    } else {
      await call('reviews/', { method: 'POST', body: { ...body, booking: booking.id } })
    }
    setEditing(false)
    onChange()
  })
  const remove = useAction(async () => {
    await call(`reviews/${review.id}/`, { method: 'DELETE' })
    onChange()
  })

  if (editing) {
    return (
      <form className="form" onSubmit={save.submit}>
        <Field name="rating">
          <select name="rating" defaultValue={review?.rating}>
            {RATINGS.map((rating) => (
              <option key={rating} value={rating}>
                {'★'.repeat(rating)}
              </option>
            ))}
          </select>
        </Field>
        <Field name="comment" className="field wide">
          <textarea name="comment" rows="3" defaultValue={review?.comment} />
        </Field>
        <p className="muted wide">{t.review.hint}</p>
        <ErrorMessage error={save.error} />
        <div className="actions">
          <button type="submit" className="primary" disabled={save.busy}>
            {t.save}
          </button>
          <button type="button" className="outline" onClick={() => setEditing(false)}>
            {t.back}
          </button>
        </div>
      </form>
    )
  }
  if (!review) {
    return (
      <div className="actions">
        <button type="button" className="outline" onClick={() => setEditing(true)}>
          {t.review.write}
        </button>
      </div>
    )
  }
  return (
    <>
      <p>
        <strong>
          {t.review.mine}: {'★'.repeat(review.rating)}
        </strong>
        <br />
        {review.comment}
      </p>
      <div className="actions">
        {!review.edited_at && (
          <button type="button" className="outline" onClick={() => setEditing(true)}>
            {t.edit}
          </button>
        )}
        <ConfirmButton disabled={remove.busy} onConfirm={() => remove.run()}>
          {t.delete}
        </ConfirmButton>
      </div>
      <ErrorMessage error={remove.error} />
    </>
  )
}
