import type { ReactNode } from "react"

export function Header({ children }: { children?: ReactNode }) {
  const path = window.location.pathname.replace(/\/+$/, "")
  return <header><a href="#main-content" className="skip-link">Skip to content</a><div className="wrap topbar">
    <a href="/" className="brand">
      <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true" fill="none"
        stroke="currentColor" strokeWidth="3.5" strokeLinejoin="round">
        <path d="M3 17V9h24m-7-7 7 7-7 7M29 15v8H5m7 7-7-7 7-7" />
      </svg>
      <b>Slot Exchange</b>
    </a>
    {children ?? <nav aria-label="Main">
      <a href="/#how" className="guide">How it works</a>
      <a href="/demo" aria-current={path === "/demo" ? "page" : undefined}>Demo</a>
      {path !== "/account" && <a className="login" href="/account">Sign in</a>}
    </nav>}
  </div></header>
}

