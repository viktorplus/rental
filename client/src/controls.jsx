// Small parts that several screens share.
import { useState } from 'react'
import { Link } from 'react-router'
import ErrorMessage from './ErrorMessage.jsx'
import { useApp } from './hooks.js'
import Icon from './Icon.jsx'

// What a screen shows until its data comes: "loading" or the error.
export function LoadStatus({ load }) {
  const { t } = useApp()
  if (load.error) return <ErrorMessage error={load.error} />
  return load.data ? null : <p className="empty">{t.loading}</p>
}

// An address the page does not know, or what the API does not show to this visitor.
export function NotFound() {
  const { t } = useApp()
  return (
    <section className="page">
      <p className="empty">{t.notFound}</p>
      <Link to="/" className="outline">
        {t.toCatalog}
      </Link>
    </section>
  )
}

// A labelled field of a form; children replace the input (a select, a textarea).
export function Field({ name, className = 'field', children, ...input }) {
  const { t } = useApp()
  return (
    <label className={className}>
      <span>{t.fields[name]}</span>
      {children ?? <input name={name} {...input} />}
    </label>
  )
}

// The first photo of a listing; a listing without photos shows its housing type instead.
export function Cover({ listing }) {
  return (
    <span className="cover">
      {listing.cover ? <img src={listing.cover} alt="" loading="lazy" /> : <Icon name={listing.housing_type} />}
    </span>
  )
}

// A button that asks once more before it acts.
export function ConfirmButton({ children, onConfirm, disabled }) {
  const { t } = useApp()
  const [asking, setAsking] = useState(false)
  if (!asking) {
    return (
      <button type="button" className="outline danger" disabled={disabled} onClick={() => setAsking(true)}>
        {children}
      </button>
    )
  }
  return (
    <span className="confirm">
      {children}?
      <button
        type="button"
        className="outline danger"
        onClick={() => {
          setAsking(false)
          onConfirm()
        }}
      >
        {t.yes}
      </button>
      <button type="button" className="outline" onClick={() => setAsking(false)}>
        {t.no}
      </button>
    </span>
  )
}

// The pages of an API list; a list that fits on one page has no buttons.
export function Pages({ data, page, onPage }) {
  const { t } = useApp()
  if (!data.previous && !data.next) return null
  return (
    <div className="pages">
      <button type="button" className="outline" disabled={!data.previous} onClick={() => onPage(page - 1)}>
        {t.pages.previous}
      </button>
      <span>{t.pages.page(page)}</span>
      <button type="button" className="outline" disabled={!data.next} onClick={() => onPage(page + 1)}>
        {t.pages.next}
      </button>
    </div>
  )
}
