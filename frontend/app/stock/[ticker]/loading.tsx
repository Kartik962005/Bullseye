import { HeadSync } from '@/components/site/Header';

/** The field of colour the share arrives on. */
export default function Loading() {
  return (
    <main id="main" tabIndex={-1}>
      <section className="sh" data-top="" aria-busy="true">
        <p className="vh">Loading the share</p>
      </section>
      <HeadSync />
    </main>
  );
}
