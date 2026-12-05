import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ConfirmButton, Field, LoadStatus, NotFound } from './controls.jsx'
import ErrorMessage from './ErrorMessage.jsx'
import { HOUSING_TYPES } from './format.js'
import { useAction, useApp, useLoad } from './hooks.js'
import { DICTIONARIES, ORIGINAL_LANGUAGE } from './i18n/index.js'
import Icon from './Icon.jsx'
import PhotoViewer, { PhotoButton } from './PhotoViewer.jsx'

const TRANSLATIONS = Object.keys(DICTIONARIES).filter((language) => language !== ORIGINAL_LANGUAGE)

// A new listing, or an own one with its photos and translations.
export default function ListingEditor() {
  const { id } = useParams()
  const { t, call } = useApp()
  // The form edits the original text: it is asked for in its language, whatever the language of the page.
  const load = useLoad(call, id ? `listings/${id}/` : null, { language: ORIGINAL_LANGUAGE })
  const listing = load.data

  // Another landlord's listing: the API hides it (404) or tells that it is not the visitor's (is_mine).
  if (load.error?.status === 404 || listing?.is_mine === false) return <NotFound />
  return (
    <section className="page">
      <Link to="/my-listings" className="back">
        <Icon name="back" size={16} />
        {t.menu.listings}
      </Link>
      <h2>{id ? t.myListings.editTitle : t.myListings.create}</h2>
      {!id && <ListingForm />}
      {id && <LoadStatus load={load} />}
      {listing && (
        <>
          <ListingForm listing={listing} />
          <Photos listing={listing} onChange={load.reload} />
          <Translations listing={listing} />
        </>
      )}
    </section>
  )
}

// The fields of a listing; the address is set once, when the listing is created.
function ListingForm({ listing }) {
  const { t, call } = useApp()
  const navigate = useNavigate()
  const form = useAction(async ({ is_active, city, district, street, house_number, apartment, postal_code, ...fields }) => {
    const body = { ...fields, is_active: is_active === 'on' }
    if (listing) {
      await call(`listings/${listing.id}/`, { method: 'PATCH', body })
    } else {
      const address = { city, district, street, house_number, apartment, postal_code }
      const created = await call('listings/', { method: 'POST', body: { ...body, address } })
      // next come the photos of the new listing
      navigate(`/my-listings/${created.id}`)
    }
  })
  const remove = useAction(async () => {
    await call(`listings/${listing.id}/`, { method: 'DELETE' })
    navigate('/my-listings')
  })

  return (
    <form className="panel form" onSubmit={form.submit}>
      <p className="muted wide">{t.myListings.originalHint}</p>
      <Field name="title" className="field wide" lang={ORIGINAL_LANGUAGE} defaultValue={listing?.title} required />
      <Field name="description" className="field wide">
        <textarea name="description" rows="6" lang={ORIGINAL_LANGUAGE} defaultValue={listing?.description} required />
      </Field>
      <Field name="housing_type">
        <select name="housing_type" defaultValue={listing?.housing_type}>
          {HOUSING_TYPES.map((value) => (
            <option key={value} value={value}>
              {t.housing[value]}
            </option>
          ))}
        </select>
      </Field>
      <Field name="price" type="number" min="0.01" step="0.01" defaultValue={listing?.price} required />
      <Field name="rooms" type="number" min="1" defaultValue={listing?.rooms ?? 1} required />
      <Field name="max_guests" type="number" min="1" defaultValue={listing?.max_guests ?? 2} required />
      {listing ? (
        <p className="wide">
          {t.fields.address}: {listing.address.street} {listing.address.house_number}
          {listing.address.apartment && `, ${listing.address.apartment}`}, {listing.address.postal_code}{' '}
          {listing.address.city}
        </p>
      ) : (
        <AddressFields />
      )}
      <Field name="is_active" className="check wide" type="checkbox" defaultChecked={listing?.is_active ?? true} />
      {!listing && <p className="muted wide">{t.myListings.photosHint}</p>}
      <ErrorMessage error={form.error ?? remove.error} />
      {form.done && <p className="notice wide">{t.saved}</p>}
      <div className="actions">
        <button type="submit" className="primary" disabled={form.busy}>
          {t.save}
        </button>
        {listing && (
          <>
            <Link to={`/listings/${listing.id}`} className="outline">
              {t.myListings.open}
            </Link>
            <ConfirmButton disabled={remove.busy} onConfirm={() => remove.run()}>
              {t.delete}
            </ConfirmButton>
          </>
        )}
      </div>
    </form>
  )
}

// The address of a new listing; the districts are those of the chosen city.
function AddressFields() {
  const { t, call } = useApp()
  const cities = useLoad(call, 'locations/cities/')
  const [cityId, setCityId] = useState('')
  const districts = cities.data?.find((city) => city.id === cityId)?.districts ?? []

  return (
    <>
      <Field name="city">
        <select name="city" value={cityId} onChange={(event) => setCityId(event.target.value)} required>
          <option value="">{t.myListings.chooseCity}</option>
          {cities.data?.map((city) => (
            <option key={city.id} value={city.id}>
              {city.name} ({city.land_name})
            </option>
          ))}
        </select>
      </Field>
      <Field name="district">
        <select name="district" key={cityId}>
          <option value="">{t.myListings.noDistrict}</option>
          {districts.map((district) => (
            <option key={district.id} value={district.id}>
              {district.name}
            </option>
          ))}
        </select>
      </Field>
      <ErrorMessage error={cities.error} />
      <Field name="street" required />
      <Field name="house_number" required />
      <Field name="apartment" />
      <Field name="postal_code" inputMode="numeric" required />
    </>
  )
}

// The photos listings/{pk}/photos/: the first one is the cover in the catalog.
function Photos({ listing, onChange }) {
  const { t, call } = useApp()
  // the number of the photo on the whole screen
  const [opened, setOpened] = useState(null)
  const upload = useAction(async (files) => {
    try {
      // The API takes one photo per request; a refused one stops the rest.
      for (const file of files) {
        const body = new FormData()
        body.append('image', file)
        await call(`listings/${listing.id}/photos/`, { method: 'POST', body })
      }
    } finally {
      onChange()
    }
  })
  const remove = useAction(async (photo) => {
    await call(`listings/${listing.id}/photos/${photo.id}/`, { method: 'DELETE' })
    onChange()
  })

  function choose(event) {
    upload.run([...event.target.files])
    // the same file can be chosen again after an error
    event.target.value = ''
  }

  return (
    <div className="panel">
      <h3>{t.myListings.photos}</h3>
      {listing.photos.length === 0 && <p className="muted">{t.myListings.photosEmpty}</p>}
      <ul className="photos">
        {listing.photos.map((photo, index) => (
          <li key={photo.id}>
            <PhotoButton
              photo={photo}
              number={index + 1}
              count={listing.photos.length}
              onOpen={() => setOpened(index)}
            />
            <ConfirmButton disabled={remove.busy} onConfirm={() => remove.run(photo)}>
              {t.delete}
            </ConfirmButton>
          </li>
        ))}
      </ul>
      {opened !== null && <PhotoViewer photos={listing.photos} index={opened} onClose={() => setOpened(null)} />}
      <ErrorMessage error={upload.error ?? remove.error} />
      <label className="outline upload">
        {upload.busy ? t.loading : t.myListings.addPhotos}
        <input type="file" accept="image/*" multiple disabled={upload.busy} onChange={choose} />
      </label>
    </div>
  )
}

// The translations listings/{pk}/translations/: the site writes them, the landlord corrects or deletes them.
function Translations({ listing }) {
  const { t, call } = useApp()
  const load = useLoad(call, `listings/${listing.id}/translations/`)

  return (
    <div className="panel">
      <h3>{t.myListings.translations}</h3>
      <LoadStatus load={load} />
      {load.data &&
        TRANSLATIONS.map((language) => {
          const translation = load.data.find((item) => item.language === language)
          return (
            <Translation
              // a new text from the API fills the fields again
              key={language + JSON.stringify(translation)}
              path={`listings/${listing.id}/translations/${language}/`}
              language={language}
              translation={translation}
              onChange={load.reload}
            />
          )
        })}
    </div>
  )
}

function Translation({ path, language, translation, onChange }) {
  const { t, call } = useApp()
  const save = useAction(async (body) => {
    await call(path, { method: 'PUT', body })
    onChange()
  })
  const remove = useAction(async () => {
    await call(path, { method: 'DELETE' })
    onChange()
  })
  const origin = translation ? (translation.is_machine ? t.myListings.machine : t.myListings.human) : t.myListings.missing

  return (
    <form className="form translation" onSubmit={save.submit}>
      <p className="wide">
        <strong>{t.myListings.languages[language]}</strong> <span className="muted">· {origin}</span>
      </p>
      <Field name="title" className="field wide" lang={language} defaultValue={translation?.title} required />
      <Field name="description" className="field wide">
        <textarea name="description" rows="4" lang={language} defaultValue={translation?.description} required />
      </Field>
      <ErrorMessage error={save.error ?? remove.error} />
      {save.done && <p className="notice wide">{t.saved}</p>}
      <div className="actions">
        <button type="submit" className="primary" disabled={save.busy}>
          {t.save}
        </button>
        {translation && (
          <ConfirmButton disabled={remove.busy} onConfirm={() => remove.run()}>
            {t.delete}
          </ConfirmButton>
        )}
      </div>
    </form>
  )
}
