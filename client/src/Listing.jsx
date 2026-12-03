import { useEffect, useState } from 'react'
import ErrorMessage from './ErrorMessage.jsx'
import { HOUSING_TYPES, money } from './format.js'
import Icon from './Icon.jsx'

// How many photos the gallery shows: one large and four small; the rest open with "все фото".
const GALLERY_SIZE = 5
// Half the width of the map in degrees of longitude.
const MAP_SPAN = 0.006

const typeName = (value) => HOUSING_TYPES.find(([type]) => type === value)?.[1] ?? value

// The listing card listings/{pk}/: the photos, the address, the rating, the AI score, the reviews and booking.
export default function Listing({ id, call, loggedIn, onBack }) {
  const [listing, setListing] = useState(null)
  const [reviews, setReviews] = useState(null)
  const [allPhotos, setAllPhotos] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    call(`listings/${id}/`).then(setListing, setError)
    call(`listings/${id}/reviews/`).then(setReviews, setError)
  }, [call, id])

  const address = listing?.address
  const photos = listing ? (allPhotos ? listing.photos : listing.photos.slice(0, GALLERY_SIZE)) : []

  return (
    <section className="listing">
      <button type="button" className="back" onClick={onBack}>
        <Icon name="back" size={16} />к выдаче
      </button>
      <ErrorMessage error={error} />
      {listing && (
        <article>
          <h2>{listing.title}</h2>
          <p className="title-meta">
            <Icon name="star" size={14} />
            {listing.rating.median ?? 'нет оценок'} · отзывов: {listing.rating.count} · {address.city}, {address.land}
          </p>

          {photos.length > 0 ? (
            <div className={allPhotos ? 'gallery all' : 'gallery'}>
              {photos.map((photo) => (
                <img key={photo.id} src={photo.url} alt="" />
              ))}
              {!allPhotos && listing.photos.length > GALLERY_SIZE && (
                <button type="button" className="all-photos" onClick={() => setAllPhotos(true)}>
                  Все фото ({listing.photos.length})
                </button>
              )}
            </div>
          ) : (
            <div className="gallery empty-photos">
              <Icon name={listing.housing_type} size={48} />
              <span>Фото пока нет</span>
            </div>
          )}

          <div className="columns">
            <div className="details">
              <div className="summary">
                <h3>{typeName(listing.housing_type)}</h3>
                <p className="muted">
                  комнат: {listing.rooms} · гостей до {listing.max_guests}
                </p>
              </div>
              <ul className="facts">
                {listing.ai_rating && (
                  <li>
                    <Icon name="sparkles" size={24} />
                    <div>
                      <strong>Оценка ИИ по отзывам: {listing.ai_rating.score}</strong>
                      <p className="muted">{listing.ai_rating.summary}</p>
                    </div>
                  </li>
                )}
                <li>
                  <Icon name="pin" size={24} />
                  <div>
                    <strong>
                      {address.street} {address.house_number}, {address.postal_code} {address.city}
                    </strong>
                    <p className="muted">
                      {[address.district, address.land].filter(Boolean).join(', ')}
                    </p>
                  </div>
                </li>
              </ul>
              <p className="description">{listing.description}</p>
              {address.latitude && <AddressMap latitude={address.latitude} longitude={address.longitude} />}

              {reviews && (
                <div className="reviews">
                  <h3>
                    <Icon name="star" size={18} /> Отзывы ({reviews.count})
                  </h3>
                  {reviews.count === 0 && <p className="muted">Отзывов пока нет</p>}
                  <ul>
                    {reviews.results.map((review) => (
                      <li key={review.id}>
                        <strong>
                          {review.author} · ★ {review.rating}
                        </strong>
                        <p>{review.comment}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            <aside className="booking-panel">
              <p className="panel-price">
                <strong>{money(listing.price)}</strong> ночь
              </p>
              {loggedIn ? (
                <BookingForm listing={listing} call={call} />
              ) : (
                <p className="muted">Войди, чтобы забронировать.</p>
              )}
            </aside>
          </div>
        </article>
      )}
    </section>
  )
}

// The address on the OpenStreetMap map, which needs no key; the coordinates below open the full map.
function AddressMap({ latitude, longitude }) {
  const [lat, lon] = [Number(latitude), Number(longitude)]
  const box = [lon - MAP_SPAN, lat - MAP_SPAN / 2, lon + MAP_SPAN, lat + MAP_SPAN / 2].join(',')
  return (
    <div className="map">
      <h3>Где находится жильё</h3>
      <iframe
        title="Карта"
        loading="lazy"
        src={`https://www.openstreetmap.org/export/embed.html?bbox=${box}&layer=mapnik&marker=${lat},${lon}`}
      />
      <a href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}`} target="_blank" rel="noreferrer">
        {lat}, {lon}
      </a>
    </div>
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
      <div className="fields">
        <label>
          <span>Заезд</span>
          <input name="start_date" type="date" value={form.start_date} onChange={change} required />
        </label>
        <label>
          <span>Выезд</span>
          <input name="end_date" type="date" value={form.end_date} onChange={change} required />
        </label>
        <label className="wide">
          <span>Гости</span>
          <input name="guests" type="number" min="1" max={listing.max_guests} value={form.guests} onChange={change} required />
        </label>
      </div>
      <button type="submit" className="primary">
        Забронировать
      </button>
      <p className="muted center">Арендодатель подтвердит запрос</p>
      <ErrorMessage error={error} />
      {booking && (
        <div className="booked">
          <p>
            Заявка отправлена, статус: {booking.status}
          </p>
          <p className="sum">
            <span>Ночей: {booking.nights}</span>
            <strong>Итого {money(booking.total_price)}</strong>
          </p>
        </div>
      )}
    </form>
  )
}
