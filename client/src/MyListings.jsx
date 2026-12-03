import { Link, useSearchParams } from 'react-router'
import { Cover, LoadStatus, Pages } from './controls.jsx'
import { useApp, useLoad } from './hooks.js'

// The listings of the landlord listings/my/, the hidden ones too.
export default function MyListings() {
  const { t, call, money, me } = useApp()
  const [query, setQuery] = useSearchParams()
  const page = Number(query.get('page') ?? 1)
  const load = useLoad(call, 'listings/my/', { params: { page } })
  const listings = load.data

  return (
    <section className="page">
      <div className="card-row">
        <h2>{t.menu.listings}</h2>
        <Link to="/my-listings/new" className="primary">
          {t.myListings.create}
        </Link>
      </div>
      {!me.data.landlord_verified && <p className="notice">{t.profile.verification}</p>}
      <LoadStatus load={load} />
      {listings?.count === 0 && <p className="empty">{t.myListings.empty}</p>}
      {listings?.count > 0 && (
        <>
          <ul className="list">
            {listings.results.map((listing) => (
              <li key={listing.id}>
                <Link to={`/my-listings/${listing.id}`} className="panel mine">
                  <Cover listing={listing} />
                  <span>
                    <strong>{listing.title}</strong>
                    <br />
                    <span className="muted">
                      {listing.address.street} {listing.address.house_number}, {listing.address.city}
                    </span>
                    <br />
                    {money(listing.price)} {t.listing.night} · {t.listing.reviews(listing.reviews_count)}
                  </span>
                  <span className={listing.is_active ? 'status confirmed' : 'status'}>
                    {listing.is_active ? t.myListings.active : t.myListings.hidden}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          <Pages data={listings} page={page} onPage={(next) => setQuery({ page: next })} />
        </>
      )}
    </section>
  )
}
