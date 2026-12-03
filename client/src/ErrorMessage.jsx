import { useApp } from './hooks.js'

// { address: { street: [...] } } and { street: [...] } give the same lines: a field and its texts.
const flatten = (fields) =>
  Object.entries(fields).flatMap(([field, value]) =>
    typeof value === 'object' && !Array.isArray(value) ? flatten(value) : [[field, [value].flat().join(' ')]],
  )

// An error for a person: the detail of the API and the errors of the fields, or that there was no answer.
export default function ErrorMessage({ error }) {
  const { t } = useApp()
  if (!error) return null
  return (
    <div className="error" role="alert">
      <p>{error.detail ?? (error.status ? t.errors.server(error.status) : t.errors.network)}</p>
      {error.fields && (
        <ul>
          {flatten(error.fields).map(([field, text]) => (
            <li key={field}>
              {field in t.fields && `${t.fields[field]}: `}
              {text}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
