import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { getState } from './api.js'

const StateContext = createContext(null)
export const useAppState = () => useContext(StateContext)

export function StateProvider({ children }) {
  const [state, setState] = useState(null)
  const [offline, setOffline] = useState(false)

  const refresh = useCallback(async () => {
    try {
      setState(await getState())
      setOffline(false)
    } catch {
      setOffline(true)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])
  useEffect(() => {
    if (!offline) return undefined
    const timer = setInterval(refresh, 3000)
    return () => clearInterval(timer)
  }, [offline, refresh])

  return (
    <StateContext.Provider value={{ state, refresh, offline }}>{children}</StateContext.Provider>
  )
}
