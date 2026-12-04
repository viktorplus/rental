import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { Cover, LoadStatus, Pages } from './controls.jsx'
import { HOUSING_TYPES } from './format.js'
import { useApp, useLoad } from './hooks.js'
import Icon from './Icon.jsx'

const EMPTY_FILTERS = {
  city: '',
  available_from: '',
  available_to: '',
  guests: '',
  housing_type: '',
  price_min: '',
  price_max: '',
  rooms_min: '',
  rooms_max: '',
  search: '',
  ordering: '',
}

// The catalog listings/: the search bar, the housing types, the other filters, one page of cards and the pages. The
// filters and the page stand in the address: back from a listing and a reload show the same results.
export default function Catalog() {
  const { t, call } = useApp()
  const [query, setQuery] = useSearchParams()
  const filters = Object.fromEntries(query)
  const load = useLoad(call, 'listings/', { params: filters })
  const cities = useLoad(call, 'locations/cities/')
  const [moreFilters, setMoreFilters] = useState(false)
  const listings = load.data

  return (
    <section>
      {/* a new address (back, a popular search) fills the forms again */}
      <Filters
        key={query.toString()}
        filters={{ ...EMPTY_FILTERS, ...filters }}
        cities={cities.data ?? []}
        onApply={(next) => setQuery(Object.entries(next).filter(([, value]) => value !== ''))}
        open={moreFilters}
        onToggle={() => setMoreFilters(!moreFilters)}
      />
      {query.size === 0 && <Popular />}
      <LoadStatus load={load} />
      {listings?.count === 0 && <p className="empty">{t.catalog.empty}</p>}
      {listings?.count > 0 && (
        <>
          <p className="found">{t.catalog.found(listings.count)}</p>
          <ul className="grid">
            {listings.results.map((listing) => (
              <ListingCard key={listing.id} listing={listing} />
            ))}
          </ul>
          <Pages data={listings} page={Number(filters.page ?? 1)} onPage={(page) => setQuery({ ...filters, page })} />
        </>
      )}
    </section>
  )
}

function Filters({ filters, cities, onApply, open, onToggle }) {
  const { t } = useApp()
  const [form, setForm] = useState(filters)

  const change = (event) => setForm({ ...form, [event.target.name]: event.target.value })

  // Other filters show other results: they start from the first page.
  const apply = (next) => onApply({ ...next, page: '' })

  function submit(event) {
    event.preventDefault()
    apply(form)
  }

  return (
    <>
      <form className="search" onSubmit={submit}>
        <label className="segment">
          <span>{t.fields.location}</span>
          <select name="city" value={form.city} onChange={change}>
            <option value="">{t.catalog.anyCity}</option>
            {cities.map((city) => (
              <option key={city.id} value={city.id}>
                {city.name} ({city.land_name})
              </option>
            ))}
          </select>
        </label>
        <label className="segment">
          <span>{t.fields.available_from}</span>
          <input name="available_from" type="date" value={form.available_from} onChange={change} />
        </label>
        <label className="segment">
          <span>{t.fields.available_to}</span>
          <input name="available_to" type="date" value={form.available_to} onChange={change} />
        </label>
        <label className="segment">
          <span>{t.fields.guests}</span>
          <input name="guests" type="number" min="1" placeholder="1" value={form.guests} onChange={change} />
        </label>
        <button type="submit" className="search-button" aria-label={t.catalog.find}>
          <Icon name="search" />
        </button>
      </form>

      <div className="type-bar">
        <div className="types">
          {['', ...HOUSING_TYPES].map((value) => (
            <button
              key={value}
              type="button"
              className={filters.housing_type === value ? 'type active' : 'type'}
              onClick={() => apply({ ...form, housing_type: value })}
            >
              <Icon name={value || 'all'} />
              {t.housingPlural[value]}
            </button>
          ))}
        </div>
        <button type="button" className="outline" aria-expanded={open} onClick={onToggle}>
          <Icon name="sliders" />
          {t.catalog.filters}
        </button>
      </div>

      {open && (
        <form className="more-filters" onSubmit={submit}>
          {['price_min', 'price_max', 'rooms_min', 'rooms_max'].map((name) => (
            <input
              key={name}
              name={name}
              type="number"
              min="0"
              placeholder={t.fields[name]}
              value={form[name]}
              onChange={change}
            />
          ))}
          <input name="search" placeholder={t.fields.search} value={form.search} onChange={change} />
          <select name="ordering" aria-label={t.fields.ordering} value={form.ordering} onChange={change}>
            {Object.entries(t.catalog.orderings).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <button type="submit" className="primary">
            {t.catalog.show}
          </button>
          <button type="button" className="outline" onClick={() => onApply(EMPTY_FILTERS)}>
            {t.catalog.reset}
          </button>
        </form>
      )}
    </>
  )
}

// The most visited listings and the most searched words, above the whole catalog.
function Popular() {
  const { t, call } = useApp()
  const load = useLoad(call, 'activity/popular-listings/')
  const searches = useLoad(call, 'activity/popular-searches/')
  const listings = load.data

  return (
    <div className="popular">
      <h2>{t.catalog.popular}</h2>
      {searches.data?.count > 0 && (
        <p className="chips">
          <span className="muted">{t.catalog.popularSearches}</span>
          {searches.data.results.map(({ keyword }) => (
            <Link key={keyword} to={`/?${new URLSearchParams({ search: keyword })}`} className="outline pill">
              {keyword}
            </Link>
          ))}
        </p>
      )}
      <LoadStatus load={load} />
      {listings?.count === 0 && <p className="empty">{t.catalog.popularEmpty}</p>}
      {listings?.count > 0 && (
        <ul className="strip">
          {listings.results.map((listing) => (
            <ListingCard key={listing.id} listing={listing} />
          ))}
        </ul>
      )}
      <h2>{t.catalog.all}</h2>
    </div>
  )
}

function ListingCard({ listing }) {
  const { t, money } = useApp()
  return (
    <li>
      <Link to={`/listings/${listing.id}`} className="card">
        <Cover listing={listing} />
        <span className="card-row">
          <strong>
            {listing.address.city}
            {listing.address.district && `, ${listing.address.district}`}
          </strong>
          <span>{t.listing.reviews(listing.reviews_count)}</span>
        </span>
        <span className="muted">{listing.title}</span>
        <span className="muted">{t.listing.size(listing.rooms, listing.max_guests)}</span>
        <span className="card-row">
          <span>
            <strong>{money(listing.price)}</strong> {t.listing.night}
          </span>
          <span className="muted">{t.listing.views(listing.views_count)}</span>
        </span>
      </Link>
    </li>
  )
}
