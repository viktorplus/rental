import { useEffect, useState } from 'react'
import ErrorMessage from './ErrorMessage.jsx'

// The listing card listings/{pk}/: the address, the rating, photos if the API sends them, the reviews and booking.
export default function Listing({ id, call, loggedIn, onBack }) {
  const [listing, setListing] = useState(null)
  const [reviews, setReviews] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    call(`listings/${id}/`).then(setListing, setError)
    call(`listings/${id}/reviews/`).then(setReviews, setError)
  }, [call, id])

  return (
    <section>
      <button type="button" onClick={onBack}>
        ← к выдаче
      </button>
      <ErrorMessage error={error} />
      {listing && (
        <article>
          <h2>{listing.title}</h2>
          <p>
            {listing.address.street} {listing.address.house_number}, {listing.address.postal_code}{' '}
            {listing.address.city}, {listing.address.land}
          </p>
          <p>
            Комнат: {listing.rooms}, гостей до {listing.max_guests}, цена ночи: {listing.price}
          </p>
          <p>{listing.description}</p>
          {/* photos come only with the photo upload of the API; without it the card has no such field */}
          {listing.photos?.length > 0 && (
            <div className="photos">
              {listing.photos.map((photo) => (
                <img key={photo.id} src={photo.url} alt="" />
              ))}
            </div>
          )}
          <p>
            Рейтинг: {listing.rating.median ?? 'нет оценок'}, отзывов: {listing.rating.count}
          </p>
          {loggedIn ? <BookingForm listing={listing} call={call} /> : <p>Войди, чтобы забронировать.</p>}
        </article>
      )}
      {reviews && (
        <>
          <h3>Отзывы ({reviews.count})</h3>
          {reviews.count === 0 && <p>Отзывов пока нет</p>}
          <ul>
            {reviews.results.map((review) => (
              <li key={review.id}>
                {review.author}, оценка {review.rating}: {review.comment}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

// A booking request bookings/: the dates and the number of guests; the answer is the new booking or the API error.
function BookingForm({ listing, call }) {
  const [form, setForm] = useState({ start_date: '', end_date: '', guests: 1 })
  const [booking, setBooking] = useState(null)
  const [error, setError] = useState(null)

  const change = (event) => setForm({ ...form, [event.target.name]: event.target.value })

  async function submit(event) {
    event.preventDefault()
    setError(null)
    setBooking(null)
    try {
      setBooking(await call('bookings/', { method: 'POST', body: { listing: listing.id, ...form } }))
    } catch (err) {
      setError(err)
    }
  }

  return (
    <form className="booking" onSubmit={submit}>
      <h3>Бронь</h3>
      <label>
        заезд <input name="start_date" type="date" value={form.start_date} onChange={change} required />
      </label>
      <label>
        выезд <input name="end_date" type="date" value={form.end_date} onChange={change} required />
      </label>
      <label>
        гостей <input name="guests" type="number" min="1" value={form.guests} onChange={change} required />
      </label>
      <button type="submit">Забронировать</button>
      <ErrorMessage error={error} />
      {booking && (
        <p>
          Заявка отправлена: статус {booking.status}, ночей {booking.nights}, сумма {booking.total_price}
        </p>
      )}
    </form>
  )
}
