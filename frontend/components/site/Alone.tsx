import type { ReactNode } from 'react';

import { Foot } from './Closing';
import { HeadSync } from './Header';

/** A page that has one thing to say: nothing here, or something broke. */
export function Alone({ title, children, actions }: { title: string; children: ReactNode; actions: ReactNode }) {
  return (
    <main id="main" tabIndex={-1} className="plain">
      <section className="wrap fd alone">
        <h1>{title}</h1>
        <p className="lead">{children}</p>
        <div className="acts">{actions}</div>
      </section>
      <Foot />
      <HeadSync />
    </main>
  );
}
