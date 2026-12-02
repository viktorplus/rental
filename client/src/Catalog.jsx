import { useEffect, useState } from 'react'
import ErrorMessage from './ErrorMessage.jsx'

const EMPTY_FILTERS = { location: '', price_min: '', price_max: '', rooms_min: '', rooms_max: '', search: '', ordering: '' }

// The values of ?ordering= that the catalog accepts; '' is the default order of the API, newest first.
const ORDERINGS = [
  ['', 'сначала новые'],
  ['price', 'сначала дешёвые'],
  ['-price', 'сначала дорогие'],
  ['-reviews_count', 'больше отзывов'],
  ['-views_count', 'больше просмотров'],
]

// The catalog listings/: the filter form, one page of results and the page buttons.
export default function Catalog({ call, onOpen }) {
  const [form, setForm] = useState(EMPTY_FILTERS)
  const [filters, setFilters] = useState(EMPTY_FILTERS)
  const [page, setPage] = useState(1)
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

  function submit(event) {
    event.preventDefault()
    setFilters(form)
    setPage(1)
  }

  return (
    <section>
      <form className="filters" onSubmit={submit}>
        <select name="location" value={form.location} onChange={change}>
          <option value="">любой город</option>
          {cities.map((city) => (
            <option key={city.id} value={city.name}>
              {city.name} ({city.land_name})
            </option>
          ))}
        </select>
        <input name="price_min" type="number" min="0" placeholder="цена от" value={form.price_min} onChange={change} />
        <input name="price_max" type="number" min="0" placeholder="цена до" value={form.price_max} onChange={change} />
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
        <button type="submit">Найти</button>
      </form>

      <ErrorMessage error={error} />

      {data && data.count === 0 && <p>Ничего не нашлось</p>}
      {data && data.count > 0 && (
        <>
          <p>Найдено: {data.count}</p>
          <ul className="listings">
            {data.results.map((listing) => (
              <li key={listing.id}>
                <button type="button" className="link" onClick={() => onOpen(listing.id)}>
                  {listing.title}
                </button>
                <span>
                  {listing.address.city}, комнат: {listing.rooms}, цена ночи: {listing.price}, отзывов:{' '}
                  {listing.reviews_count}
                </span>
              </li>
            ))}
          </ul>
          <div className="pages">
            <button type="button" disabled={!data.previous} onClick={() => setPage(page - 1)}>
              назад
            </button>
            <span>страница {page}</span>
            <button type="button" disabled={!data.next} onClick={() => setPage(page + 1)}>
              дальше
            </button>
          </div>
        </>
      )}
    </section>
  )
}
