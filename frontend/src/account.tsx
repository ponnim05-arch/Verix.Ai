import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { AccountContext } from './account-context'
import { getSession, getTeam } from './api'
import type { Session, Team } from './apitypes'

export function AccountProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null)
  const [team, setTeam] = useState<Team | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const [s, t] = await Promise.all([getSession(), getTeam()])
      setSession(s)
      setTeam(t)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load your account.')
    }
  }, [])
  // eslint-disable-next-line react-hooks/set-state-in-effect -- the first load: state is set after the answers arrive
  useEffect(() => { void refresh() }, [refresh])

  const value = useMemo(() => ({ session, team, error, refresh, setTeam }), [session, team, error, refresh])
  return <AccountContext.Provider value={value}>{children}</AccountContext.Provider>
}
