import { createContext, useContext, type ReactNode } from 'react'
import type { LicenseStatus } from '../api/types'

/**
 * Open-Core edition stub: all forecasting, odds tracking, ESPN live lineups,
 * dual-track AI verification, and Quant Lab features are unlocked out of the box.
 * Commercial account/activation/billing layers are intentionally excluded from this repository.
 */
const OPEN_CORE_STATUS: LicenseStatus = {
  logged_in: true,
  user: null,
  active: true,
  status: 'active',
  code_masked: null,
  duration_days: 0,
  activated_at: null,
  expires_at: null,
  days_left: null,
  daily_chat_limit: 999,
  chat_used_today: 0,
  chat_remaining_today: 999,
  redemptions: [],
  mail_configured: false,
}

interface LicenseContextValue {
  status: LicenseStatus
  loading: boolean
  modalOpen: boolean
  modalReason: string | null
  openModal: (reason?: string) => void
  closeModal: () => void
  activate: (code: string) => Promise<LicenseStatus>
  clearLicense: () => void
  logout: () => Promise<void>
  applySession: (token: string, nextStatus: LicenseStatus) => void
  refresh: () => Promise<void>
}

const NOOP_VALUE: LicenseContextValue = {
  status: OPEN_CORE_STATUS,
  loading: false,
  modalOpen: false,
  modalReason: null,
  openModal: () => {},
  closeModal: () => {},
  activate: async () => OPEN_CORE_STATUS,
  clearLicense: () => {},
  logout: async () => {},
  applySession: () => {},
  refresh: async () => {},
}

const LicenseContext = createContext<LicenseContextValue>(NOOP_VALUE)

export function LicenseProvider({ children }: { children: ReactNode }) {
  return <LicenseContext.Provider value={NOOP_VALUE}>{children}</LicenseContext.Provider>
}

export function useLicense(): LicenseContextValue {
  return useContext(LicenseContext)
}
