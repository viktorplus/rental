import { useState } from 'react'
import ErrorMessage from './ErrorMessage.jsx'

// Login by email and password; the parent gets the pair of tokens from auth/login/.
export default function LoginForm({ call, onLogin }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)

  async function submit(event) {
    event.preventDefault()
    setError(null)
    try {
      const tokens = await call('auth/login/', { method: 'POST', body: { email, password } })
      onLogin({ ...tokens, email })
    } catch (err) {
      setError(err)
    }
  }

  return (
    <form className="login" onSubmit={submit}>
      <input type="email" placeholder="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
      <input
        type="password"
        placeholder="пароль"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        required
      />
      <button type="submit" className="primary">
        Войти
      </button>
      <ErrorMessage error={error} />
    </form>
  )
}
