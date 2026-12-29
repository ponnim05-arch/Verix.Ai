import type { ReactNode } from 'react'

function Svg({ children, size = 20 }: { children: ReactNode; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {children}
    </svg>
  )
}

export const OverviewIcon = () => <Svg><rect x="3.5" y="3.5" width="7" height="8" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="5" rx="1.5" /><rect x="13.5" y="11.5" width="7" height="9" rx="1.5" /><rect x="3.5" y="14.5" width="7" height="6" rx="1.5" /></Svg>
export const UploadIcon = () => <Svg><path d="M12 15V4" /><path d="m7.5 8.5 4.5-4.5 4.5 4.5" /><path d="M4.5 15v3.5a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5V15" /></Svg>
export const FileIcon = () => <Svg size={44}><path d="M6.5 3.5h7.5l4 4v12a1 1 0 0 1-1 1H6.5a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1Z" /><path d="M14 3.5V8h4" /><path d="M8.5 12.5h6.5M8.5 16h4" /></Svg>
export const AlertIcon = ({ size = 20 }: { size?: number }) => <Svg size={size}><path d="M12 4 3 19.5h18Z" /><path d="M12 10v4.5M12 17v.01" /></Svg>
export const InfoIcon = ({ size = 20 }: { size?: number }) => <Svg size={size}><circle cx="12" cy="12" r="8.5" /><path d="M12 11.5V16M12 8v.01" /></Svg>
export const ShieldIcon = ({ size = 20 }: { size?: number }) => <Svg size={size}><path d="M12 3.5 5 6v5.5c0 4.3 2.8 7.4 7 9 4.2-1.6 7-4.7 7-9V6Z" /><path d="m9 12 2.2 2.2L15.2 10" /></Svg>
export const LibraryIcon = () => <Svg><path d="M5 4.5h14" /><path d="M5 9.5h14" /><rect x="4" y="13" width="16" height="7" rx="1.5" /></Svg>
export const LogsIcon = () => <Svg><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></Svg>
export const ReportsIcon = () => <Svg><path d="M4.5 20V10" /><path d="M10 20V5" /><path d="M15.5 20v-7" /><path d="M20 20H3.5" /></Svg>
export const SettingsIcon = () => <Svg><path d="M4 7h9" /><path d="M17 7h3" /><circle cx="15" cy="7" r="2" /><path d="M4 17h3" /><path d="M11 17h9" /><circle cx="9" cy="17" r="2" /></Svg>
export const BooksIcon = () => <Svg><path d="M7 4v13" /><path d="m3.5 7.5 3.5-3.5 3.5 3.5" /><path d="M17 20V7" /><path d="m13.5 16.5 3.5 3.5 3.5-3.5" /></Svg>
export const BusinessIcon = () => <Svg><path d="M4 4.5v15h16" /><path d="m7.5 14.5 4-4.5 3 2.5 5-6" /></Svg>
export const ProfitIcon = () => <Svg><path d="M12 3.5a8.5 8.5 0 1 0 8.5 8.5H12Z" /><path d="M15.5 3.8a8.5 8.5 0 0 1 4.7 4.7h-4.7Z" /></Svg>
export const AssistantIcon = () => <Svg><path d="M4 5.5h16v11H9.5L5.5 20v-3.5H4Z" /><path d="M8 9.5h8M8 12.5h5" /></Svg>
export const ProfileIcon = () => <Svg><path d="M4.5 9.5 6 4.5h12l1.5 5" /><path d="M4.5 9.5a2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0" /><path d="M6 12.5v7h12v-7" /></Svg>
export const EyeIcon = () => <Svg size={18}><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" /><circle cx="12" cy="12" r="3" /></Svg>
export const SaveIcon = () => <Svg size={18}><path d="M12 4v11" /><path d="m7.5 11 4.5 4.5 4.5-4.5" /><path d="M4.5 20h15" /></Svg>
export const SearchIcon = ({ size = 20 }: { size?: number }) => <Svg size={size}><circle cx="10.5" cy="10.5" r="6.5" /><path d="m15.5 15.5 5 5" /></Svg>
export const LockIcon = () => <Svg size={16}><rect x="5" y="10.5" width="14" height="9.5" rx="2" /><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" /></Svg>
export const DocIcon = () => <Svg size={18}><path d="M7 3.5h7l4 4V20a.5.5 0 0 1-.5.5h-10.5a.5.5 0 0 1-.5-.5V4a.5.5 0 0 1 .5-.5Z" /><path d="M14 3.5V8h4" /></Svg>

export const PersonIcon = () => <Svg size={18}><circle cx="12" cy="8.5" r="3.8" /><path d="M4.8 20a7.2 7.2 0 0 1 14.4 0" /></Svg>
export const ChevronIcon = () => <Svg size={18}><path d="m6.5 9.5 5.5 5.5 5.5-5.5" /></Svg>
export const PlusIcon = () => <Svg size={16}><path d="M12 5.5v13M5.5 12h13" /></Svg>
export const PageIcon = ({ size = 24 }: { size?: number }) => <Svg size={size}><path d="M6.5 3.5h7.5l4 4v12a1 1 0 0 1-1 1H6.5a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1Z" /><path d="M14 3.5V8h4" /><path d="M8.5 12.5h6.5M8.5 16h4" /></Svg>
export const StampIcon = () => <Svg size={24}><path d="M9.5 13V9.8A3.5 3.5 0 1 1 14.5 9.8V13" /><path d="M5.5 16.5A3.5 3.5 0 0 1 9 13h6a3.5 3.5 0 0 1 3.5 3.5Z" /><path d="M5 20h14" /></Svg>
export const QrIcon = () => <Svg size={24}><rect x="4" y="4" width="6" height="6" rx="1" /><rect x="14" y="4" width="6" height="6" rx="1" /><rect x="4" y="14" width="6" height="6" rx="1" /><path d="M14 14h2.5v2.5M20 14v6h-6v-1.5M17.5 20v-2" /></Svg>
export const ReportIcon = () => <Svg size={24}><path d="M7 4.5h10a1.5 1.5 0 0 1 1.5 1.5v14h-13V6A1.5 1.5 0 0 1 7 4.5Z" /><path d="m8.5 10 1.3 1.3L12 9M8.5 15.5l1.3 1.3 2.2-2.3M14 10.5h2M14 16h2" /></Svg>
export const CheckIcon = () => <Svg size={16}><path d="m5 12.5 4.5 4.5L19 7.5" /></Svg>
export const CrossIcon = () => <Svg size={16}><path d="m6.5 6.5 11 11M17.5 6.5l-11 11" /></Svg>
export const MinusIcon = () => <Svg size={16}><path d="M6 12h12" /></Svg>

const KINDS: Record<string, ReactNode> = {
  upload: <path d="M12 16V5m-4.5 4.5L12 5l4.5 4.5M5 19h14" />,
  ocr: <><path d="M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16" /><path d="M8 12h8" /></>,
  rule: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  recovery: <path d="M4.5 12a7.5 7.5 0 0 1 13-5.1L19.5 9M19.5 4.5V9H15M19.5 12a7.5 7.5 0 0 1-13 5.1L4.5 15M4.5 19.5V15H9" />,
  vision: <><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" /><circle cx="12" cy="12" r="2.8" /></>,
  export: <path d="M12 4v11m-4.5-4.5L12 15l4.5-4.5M5 19h14" />,
}

export function KindIcon({ kind }: { kind: string }) {
  return <Svg size={18}>{KINDS[kind] ?? <circle cx="12" cy="12" r="3" />}</Svg>
}

// Google's own mark: its sign-in guidelines ask for it, in these colours, next to the words.
export const GoogleMark = () => (
  <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
    <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
    <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
    <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
    <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
  </svg>
)
