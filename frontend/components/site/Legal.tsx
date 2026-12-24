import type { ReactNode } from 'react';

import { LEGAL_LAST_UPDATED } from '@/lib/site';
import { Foot } from './Closing';
import { Go } from './travel';

export type LegalSection = { id: string; title: string; body: ReactNode };

/** The frame of the privacy and terms pages: the short version first, then one heading and its text to a row. */
export function Legal({ title, summary, sections, other }: { title: string; summary: string; sections: LegalSection[]; other: { href: string; label: string } }) {
  return (
    <main id="main" tabIndex={-1} className="plain">
      <section className="wrap fd">
        <h1>{title}</h1>
        <p className="lead">{summary}</p>
        <p className="note">Last changed on {LEGAL_LAST_UPDATED}.</p>
      </section>
      <div className="wrap legal">
        {sections.map(section => (
          <section key={section.id} id={section.id} className="ses">
            <h2>{section.title}</h2>
            <div className="words">{section.body}</div>
          </section>
        ))}
        <Go className="lk" href={other.href}>
          {other.label}
        </Go>
      </div>
      <Foot />
    </main>
  );
}
