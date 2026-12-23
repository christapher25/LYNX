import type { ReactNode } from "react";

import "./globals.css";

export const metadata = {
  title: "LYNX",
  description: "LYNX research signals: shows what the LYNX API returns. LYNX never places trades.",
  referrer: "same-origin" as const,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <a className="skip" href="#content">Skip to content</a>
        <header className="site">
          <span className="brand">LYNX</span>
          <nav aria-label="Main">
            <ul>
              <li><a href="/">Home</a></li>
              <li><a href="/summary">Summary</a></li>
              <li><a href="/signals">Signals</a></li>
              <li><a href="/watchlist">Watchlist</a></li>
              <li><a href="/settings">Settings</a></li>
            </ul>
          </nav>
          <form className="inline" method="post" action="/api/session/signout">
            <button type="submit">Sign out</button>
          </form>
        </header>
        <main id="content" tabIndex={-1}>{children}</main>
      </body>
    </html>
  );
}
