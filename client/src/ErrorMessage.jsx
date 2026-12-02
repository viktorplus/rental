// An API error for a person: the detail of the answer and the errors of the fields, if there are any.
export default function ErrorMessage({ error }) {
  if (!error) return null
  return (
    <div className="error" role="alert">
      <p>{error.message}</p>
      {error.fields && (
        <ul>
          {Object.entries(error.fields).map(([field, messages]) => (
            <li key={field}>
              {field}: {[messages].flat().join(' ')}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
