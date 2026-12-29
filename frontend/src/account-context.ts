import { createContext, useContext } from 'react'
import type { Session, Team } from './apitypes'

export interface AccountState {
  session: Session | null // null until the server has answered
  team: Team | null
  error: string | null
  refresh: () => Promise<void>
  setTeam: (team: Team) => void
}

export const AccountContext = createContext<AccountState>({ session: null, team: null, error: null, refresh: async () => {}, setTeam: () => {} })
export const useAccount = () => useContext(AccountContext)

// Inside an organization only an administrator deletes; alone, everything is one's own.
export const mayDelete = (team: Team | null) => !team || team.space === 'personal' || team.organization?.role === 'administrator'
export const maySeeAudit = (team: Team | null) => !team || team.space === 'personal' || team.organization?.role !== 'employee'
