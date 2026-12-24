'use client';

import './globals.css';

// Replaces the whole layout when that fails, so it brings its own <html> and
// uses system fonts: the layout's font loaders are part of what failed.
export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en">
      <body>
        <main className="wrap fd alone">
          <h1>Bullseye did not load</h1>
          <p className="lead">Please try again in a moment.</p>
          <div className="acts">
            <button type="button" className="btn" onClick={reset}>
              Try again
            </button>
          </div>
        </main>
      </body>
    </html>
  );
}
