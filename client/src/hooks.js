// What every screen uses: the shared values of the page, loading data and sending a form.
import { createContext, useContext, useEffect, useState } from 'react'

// App fills it: t (the texts), language, money(), day(), call() to the API, loggedIn, me, login.
export const AppContext = createContext(null)
export const useApp = () => useContext(AppContext)

// GET path: { data, error, reload, setData }. No path - nothing is loaded. A new path drops the old data; new params, a new
// language (a new call) and reload() keep it on the screen until the answer comes.
export function useLoad(call, path, options) {
  const [state, setState] = useState({})
  const [version, setVersion] = useState(0)
  const key = JSON.stringify(options ?? {})
  // A logout takes the path of the profile away: the next login must not find the data of this one.
  if (!path && state.path) setState({})

  useEffect(() => {
    if (!path) return
    // the answer to an old request does not replace the answer to a newer one
    let stale = false
    call(path, JSON.parse(key)).then(
      (data) => stale || setState({ path, data }),
      (error) => stale || setState({ path, error }),
    )
    return () => {
      stale = true
    }
  }, [call, path, key, version])

  return {
    ...(state.path === path && state),
    reload: () => setVersion((number) => number + 1),
    setData: (data) => setState({ path, data }),
  }
}

// An action that writes: run(...) calls it, submit is the onSubmit of a form and passes its fields as an object.
// busy is true until the answer, error is the last failure, done tells that the last call succeeded.
export function useAction(action) {
  const [state, setState] = useState({})

  async function run(...args) {
    setState({ busy: true })
    try {
      await action(...args)
      setState({ done: true })
    } catch (error) {
      setState({ error })
    }
  }

  function submit(event) {
    event.preventDefault()
    run(Object.fromEntries(new FormData(event.currentTarget)))
  }

  return { ...state, run, submit }
}
