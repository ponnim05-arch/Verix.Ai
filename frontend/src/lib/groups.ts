import type { BusinessEntry } from '../apitypes'

// Where a file belongs. Every file is in exactly one group, and every page uses the same four.
export type Group = 'sale' | 'purchase' | 'unverified' | 'unsorted'

export const GROUPS: Record<Group, string> = { sale: 'Sales', purchase: 'Purchases', unverified: 'Not verified', unsorted: 'Not sorted' }

// Not verified: put with the sales or purchases, but in no figure, because something on it could not be confirmed.
export const groupOf = (e: BusinessEntry): Group => (e.section === null ? 'unsorted' : e.reason !== null ? 'unverified' : e.section)
