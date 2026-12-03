import { useEffect, useState } from 'react'
import ErrorMessage from './ErrorMessage.jsx'
import { HOUSING_TYPES, money } from './format.js'
import Icon from './Icon.jsx'

const EMPTY_FILTERS = {
  location: '',
  available_from: '',
  available_to: '',
  housing_type: '',
  price_min: '',
  price_max: '',
  rooms_min: '',
  rooms_max: '',
  search: '',
  ordering: '',
}

// The values of ?ordering= that the catalog accepts; '' is the default order of the API, newest first.
const ORDERINGS = [
  ['', 'сначала новые'],
  ['price', 'сначала дешёвые'],
  ['-price', 'сначала дорогие'],
  ['-reviews_count', 'больше отзывов'],
  ['-views_count', 'больше просмотров'],
]

// The catalog listings/: the search bar, the housing types, the other filters, one page of cards and the pages.
export default function Catalog({ call, onOpen }) {
  const [form, setForm] = useState(EMPTY_FILTERS)
  const [filters, setFilters] = useState(EMPTY_FILTERS)
  const [page, setPage] = useState(1)
  const [moreFilters, setMoreFilters] = useState(false)
  const [cities, setCities] = useState([])
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    call('locations/cities/').then(setCities, setError)
  }, [call])

  useEffect(() => {
    call('listings/', { params: { ...filters, page } }).then(
      (answer) => {
        setData(answer)
        setError(null)
      },
      (err) => {
        setData(null)
        setError(err)
      },
    )
  }, [call, filters, page])

  const change = (event) => setForm({ ...form, [event.target.name]: event.target.value })

  function apply(next) {
    setForm(next)
    setFilters(next)
    setPage(1)
  }

  function submit(event) {
    event.preventDefault()
    apply(form)
  }

  return (
    <section>
      <form className="search" onSubmit={submit}>
        <label className="segment">
          <span>Где</span>
          <select name="location" value={form.location} onChange={change}>
            <option value="">Любой город</option>
            {cities.map((city) => (
              <option key={city.id} value={city.name}>
                {city.name} ({city.land_name})
              </option>
            ))}
          </select>
        </label>
        <label className="segment">
          <span>Заезд</span>
          <input name="available_from" type="date" value={form.available_from} onChange={change} />
        </label>
        <label className="segment">
          <span>Выезд</span>
          <input name="available_to" type="date" value={form.available_to} onChange={change} />
        </label>
        <button type="submit" className="search-button" aria-label="Найти">
          <Icon name="search" />
        </button>
      </form>

      <div className="type-bar">
        <div className="types">
          {[['', 'Всё жильё'], ...HOUSING_TYPES].map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={filters.housing_type === value ? 'type active' : 'type'}
              onClick={() => apply({ ...form, housing_type: value })}
            >
              <Icon name={value || 'all'} />
              {label}
            </button>
          ))}
        </div>
        <button type="button" className="outline" onClick={() => setMoreFilters(!moreFilters)}>
          <Icon name="sliders" />
          Фильтры
        </button>
      </div>

      {moreFilters && (
        <form className="more-filters" onSubmit={submit}>
          <input name="price_min" type="number" min="0" placeholder="цена от, €" value={form.price_min} onChange={change} />
          <input name="price_max" type="number" min="0" placeholder="цена до, €" value={form.price_max} onChange={change} />
          <input name="rooms_min" type="number" min="1" placeholder="комнат от" value={form.rooms_min} onChange={change} />
          <input name="rooms_max" type="number" min="1" placeholder="комнат до" value={form.rooms_max} onChange={change} />
          <input name="search" placeholder="слова в заголовке" value={form.search} onChange={change} />
          <select name="ordering" value={form.ordering} onChange={change}>
            {ORDERINGS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <button type="submit" className="primary">
            Показать
          </button>
          <button type="button" className="outline" onClick={() => apply(EMPTY_FILTERS)}>
            Сбросить
          </button>
        </form>
      )}

      <ErrorMessage error={error} />

      {data && data.count === 0 && <p className="empty">Ничего не нашлось — попробуй убрать часть фильтров.</p>}
      {data && data.count > 0 && (
        <>
          <p className="found">Найдено: {data.count}</p>
          <ul className="grid">
            {data.results.map((listing) => (
              <li key={listing.id}>
                <button type="button" className="card" onClick={() => onOpen(listing.id)}>
                  {/* a listing without photos shows its housing type instead */}
                  <span className="cover">
                    {listing.cover ? <img src={listing.cover} alt="" loading="lazy" /> : <Icon name={listing.housing_type} />}
                  </span>
                  <span className="card-row">
                    <strong>
                      {listing.address.city}
                      {listing.address.district && `, ${listing.address.district}`}
                    </strong>
                    <span>отзывов: {listing.reviews_count}</span>
                  </span>
                  <span className="muted">{listing.title}</span>
                  <span className="muted">
                    комнат: {listing.rooms} · гостей до {listing.max_guests}
                  </span>
                  <span>
                    <strong>{money(listing.price)}</strong> ночь
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div className="pages">
            <button type="button" className="outline" disabled={!data.previous} onClick={() => setPage(page - 1)}>
              ← назад
            </button>
            <span>страница {page}</span>
            <button type="button" className="outline" disabled={!data.next} onClick={() => setPage(page + 1)}>
              дальше →
            </button>
          </div>
        </>
      )}
    </section>
  )
}
