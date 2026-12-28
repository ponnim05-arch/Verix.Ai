// The VERIX tick: a teal short stroke and a navy long one.
export function Logo() {
  return (
    <span className="logo">
      <svg width="34" height="25" viewBox="0 0 34 25" aria-hidden="true" focusable="false">
        <path d="M0 4.5h8.6l5.2 10.9L10.2 23Z" className="logo-short" />
        <path d="M10.2 23h6.4L33 0h-8.6Z" className="logo-long" />
      </svg>
      <span>VERIX</span>
    </span>
  )
}
