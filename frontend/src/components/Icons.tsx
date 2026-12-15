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
export const LibraryIcon = () => <Svg><path d="M5 4.5h14" /><path d="M5 9.5h14" /><rect x="4" y="13" width="16" height="7" rx="1.5" /></Svg>
export const ReviewIcon = () => <Svg><circle cx="12" cy="12" r="8.5" /><path d="m8.5 12.2 2.4 2.4 4.6-5" /></Svg>
export const LogsIcon = () => <Svg><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></Svg>
export const ReportsIcon = () => <Svg><path d="M4.5 20V10" /><path d="M10 20V5" /><path d="M15.5 20v-7" /><path d="M20 20H3.5" /></Svg>
export const SettingsIcon = () => <Svg><path d="M4 7h9" /><path d="M17 7h3" /><circle cx="15" cy="7" r="2" /><path d="M4 17h3" /><path d="M11 17h9" /><circle cx="9" cy="17" r="2" /></Svg>
export const LockIcon = () => <Svg size={16}><rect x="5" y="10.5" width="14" height="9.5" rx="2" /><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" /></Svg>
export const SunIcon = () => <Svg size={18}><circle cx="12" cy="12" r="4" /><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4" /></Svg>
export const MoonIcon = () => <Svg size={18}><path d="M19.5 14.5A7.5 7.5 0 0 1 9.5 4.5a7.5 7.5 0 1 0 10 10Z" /></Svg>
export const MenuIcon = () => <Svg><path d="M4 7h16M4 12h16M4 17h16" /></Svg>
export const CloseIcon = () => <Svg><path d="m6 6 12 12M18 6 6 18" /></Svg>
export const DocIcon = () => <Svg size={18}><path d="M7 3.5h7l4 4V20a.5.5 0 0 1-.5.5h-10.5a.5.5 0 0 1-.5-.5V4a.5.5 0 0 1 .5-.5Z" /><path d="M14 3.5V8h4" /></Svg>

export const CheckIcon = () => <Svg size={16}><path d="m5 12.5 4.5 4.5L19 7.5" /></Svg>
export const CrossIcon = () => <Svg size={16}><path d="m6.5 6.5 11 11M17.5 6.5l-11 11" /></Svg>
export const MinusIcon = () => <Svg size={16}><path d="M6 12h12" /></Svg>
export const ClockIcon = () => <Svg size={16}><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></Svg>
export const PersonIcon = () => <Svg size={16}><circle cx="12" cy="8.5" r="3.5" /><path d="M5 20c.8-3.6 3.5-5.5 7-5.5s6.2 1.9 7 5.5" /></Svg>
export const RetryIcon = () => <Svg size={16}><path d="M4.5 12a7.5 7.5 0 0 1 13-5.1L19.5 9M19.5 4.5V9H15M19.5 12a7.5 7.5 0 0 1-13 5.1L4.5 15M4.5 19.5V15H9" /></Svg>

const KINDS: Record<string, ReactNode> = {
  upload: <path d="M12 16V5m-4.5 4.5L12 5l4.5 4.5M5 19h14" />,
  ocr: <><path d="M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16" /><path d="M8 12h8" /></>,
  rule: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  recovery: <path d="M4.5 12a7.5 7.5 0 0 1 13-5.1L19.5 9M19.5 4.5V9H15M19.5 12a7.5 7.5 0 0 1-13 5.1L4.5 15M4.5 19.5V15H9" />,
  vision: <><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" /><circle cx="12" cy="12" r="2.8" /></>,
  review: <><circle cx="12" cy="8.5" r="3.5" /><path d="M5 20c.8-3.6 3.5-5.5 7-5.5s6.2 1.9 7 5.5" /></>,
  export: <path d="M12 4v11m-4.5-4.5L12 15l4.5-4.5M5 19h14" />,
}

export function KindIcon({ kind }: { kind: string }) {
  return <Svg size={18}>{KINDS[kind] ?? <circle cx="12" cy="12" r="3" />}</Svg>
}
