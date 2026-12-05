import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { Field, LoadStatus, Pages } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { useAction, useApp, useLoad } from './hooks.js'
import Icon from './Icon.jsx'
import PhotoViewer, { PhotoButton } from './PhotoViewer.jsx'

// How many photos the gallery shows: one large and four small; the rest open with "all photos".
const GALLERY_SIZE = 5
// Half the width of the map in degrees of longitude.
const MAP_SPAN = 0.006

// The listing card listings/{pk}/: the photos, the address, the rating, the AI score, the reviews and booking.
export default function Listing() {
  const { id } = useParams()
  const { t, call, money } = useApp()
  const load = useLoad(call, `listings/${id}/`)
  const [allPhotos, setAllPhotos] = useState(false)
  // the number of the photo on the whole screen
  const [opened, setOpened] = useState(null)

  const listing = load.data
  const address = listing?.address
  const photos = listing ? (allPhotos ? listing.photos : listing.photos.slice(0, GALLERY_SIZE)) : []

  return (
    <section className="listing">
      <Link to="/" className="back">
        <Icon name="back" size={16} />
        {t.toCatalog}
      </Link>
      <LoadStatus load={load} />
      {listing && (
        <article>
          <h2>{listing.title}</h2>
          <p className="title-meta">
            <Icon name="star" size={14} />
            {listing.rating.median ?? t.listing.noRating} · {t.listing.reviews(listing.rating.count)} · {address.city},{' '}
            {address.land}
          </p>

          {photos.length > 0 ? (
            <div className={allPhotos ? 'gallery all' : 'gallery'}>
              {photos.map((photo, index) => (
                <PhotoButton
                  key={photo.id}
                  photo={photo}
                  number={index + 1}
                  count={listing.photos.length}
                  onOpen={() => setOpened(index)}
                />
              ))}
              {!allPhotos && listing.photos.length > GALLERY_SIZE && (
                <button type="button" className="all-photos" onClick={() => setAllPhotos(true)}>
                  {t.listing.allPhotos(listing.photos.length)}
                </button>
              )}
            </div>
          ) : (
            <div className="gallery empty-photos">
              <Icon name={listing.housing_type} size={48} />
              <span>{t.listing.noPhotos}</span>
            </div>
          )}
          {opened !== null && (
            <PhotoViewer photos={listing.photos} index={opened} onClose={() => setOpened(null)} />
          )}

          <div className="columns">
            <div className="details">
              <div className="summary">
                <h3>{t.housing[listing.housing_type]}</h3>
                <p className="muted">{t.listing.size(listing.rooms, listing.max_guests)}</p>
              </div>
              <ul className="facts">
                {listing.ai_rating && (
                  <li>
                    <Icon name="sparkles" size={24} />
                    <div>
                      <strong>{t.listing.aiRating(listing.ai_rating.score)}</strong>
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
                    <p className="muted">{[address.district, address.land].filter(Boolean).join(', ')}</p>
                  </div>
                </li>
              </ul>
              <div>
                <p className="description">{listing.description}</p>
                {listing.is_machine_translated && <p className="muted">{t.listing.machineTranslated}</p>}
              </div>
              {address.latitude && <AddressMap latitude={address.latitude} longitude={address.longitude} />}
              <Reviews id={id} />
            </div>

            <aside className="booking-panel">
              <p className="panel-price">
                <strong>{money(listing.price)}</strong> {t.listing.night}
              </p>
              <BookingPanel listing={listing} />
            </aside>
          </div>
        </article>
      )}
    </section>
  )
}

// The reviews listings/{pk}/reviews/ in pages; those of earlier listings at the address are marked.
function Reviews({ id }) {
  const { t, call, day } = useApp()
  const [page, setPage] = useState(1)
  const load = useLoad(call, `listings/${id}/reviews/`, { params: { page } })
  const reviews = load.data

  return (
    <div className="reviews">
      <h3>
        <Icon name="star" size={18} /> {t.listing.reviewsTitle}
        {reviews && ` (${reviews.count})`}
      </h3>
      <LoadStatus load={load} />
      {reviews?.count === 0 && <p className="muted">{t.listing.noReviews}</p>}
      {reviews?.count > 0 && (
        <>
          <ul>
            {reviews.results.map((review) => (
              <li key={review.id}>
                <strong>
                  {review.author} · ★ {review.rating}
                </strong>
                <p className="muted">
                  {[
                    day(review.created_at),
                    review.edited_at && t.listing.edited,
                    review.previous_listing && t.listing.previousListing,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
                <p>{review.comment}</p>
              </li>
            ))}
          </ul>
          <Pages data={reviews} page={page} onPage={setPage} />
        </>
      )}
    </div>
  )
}

// The address on the OpenStreetMap map, which needs no key; the coordinates below open the full map.
function AddressMap({ latitude, longitude }) {
  const { t } = useApp()
  const [lat, lon] = [Number(latitude), Number(longitude)]
  const box = [lon - MAP_SPAN, lat - MAP_SPAN / 2, lon + MAP_SPAN, lat + MAP_SPAN / 2].join(',')
  return (
    <div className="map">
      <h3>{t.listing.map}</h3>
      <iframe
        title={t.listing.map}
        loading="lazy"
        src={`https://www.openstreetmap.org/export/embed.html?bbox=${box}&layer=mapnik&marker=${lat},${lon}`}
      />
      <a href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}`} target="_blank" rel="noreferrer">
        {lat}, {lon}
      </a>
    </div>
  )
}

// What the visitor can do here: the owner edits the listing, a guest logs in, anyone else books.
function BookingPanel({ listing }) {
  const { t, loggedIn } = useApp()
  if (listing.is_mine) {
    return (
      <>
        <p className="muted">{t.listing.own}</p>
        <Link to={`/my-listings/${listing.id}`} className="outline">
          {t.edit}
        </Link>
      </>
    )
  }
  if (!loggedIn) {
    return (
      <Link to="/login" state={{ from: `/listings/${listing.id}` }} className="primary">
        {t.listing.loginToBook}
      </Link>
    )
  }
  return <BookingForm listing={listing} />
}

// A booking request bookings/: the dates and the number of guests; the answer is the new booking or the API error.
function BookingForm({ listing }) {
  const { t, call, money } = useApp()
  const [booking, setBooking] = useState(null)
  const form = useAction(async (fields) => {
    setBooking(null)
    setBooking(await call('bookings/', { method: 'POST', body: { listing: listing.id, ...fields } }))
  })

  return (
    <form className="booking" onSubmit={form.submit}>
      <div className="fields">
        <Field name="start_date" className="" type="date" required />
        <Field name="end_date" className="" type="date" required />
        <Field name="guests" className="wide" type="number" min="1" max={listing.max_guests} defaultValue="1" required />
      </div>
      <button type="submit" className="primary" disabled={form.busy}>
        {t.listing.book}
      </button>
      <p className="muted center">{t.listing.bookHint}</p>
      <ErrorMessage error={form.error} />
      {booking && (
        <div className="booked">
          <p>
            {t.listing.booked} <Link to="/bookings">{t.menu.bookings}</Link>
          </p>
          <p className="sum">
            <span>{t.bookings.nights(booking.nights)}</span>
            <strong>
              {t.bookings.total} {money(booking.total_price)}
            </strong>
          </p>
        </div>
      )}
    </form>
  )
}
