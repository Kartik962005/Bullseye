import { notFound } from 'next/navigation';

import { Closing } from '@/components/site/Closing';
import { Go } from '@/components/site/travel';
import { ScreenTable } from '@/components/stocks/ScreenTable';
import { getScreenRows } from '@/lib/server/screens';
import { getScreenBySlug, RETIRED_SCREENS, SCREENS } from '../screen-data';

export const revalidate = 3600;
export const generateStaticParams = () => [];

export default async function Page({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const screen = getScreenBySlug(slug);
  if (!screen) return <Retired slug={slug} />;
  const made = await getScreenRows(slug).catch(error => {
    console.error(`[lists] ${slug}: the browser has to ask instead:`, error);
    return null;
  });
  const near = SCREENS.filter(s => s.category === screen.category && s.slug !== slug)
    .concat(SCREENS.filter(s => s.category !== screen.category))
    .slice(0, 6);
  return (
    <main id="main" tabIndex={-1}>
      <section className="wrap fd">
        <h1>{screen.title}</h1>
        <p className="lead">{screen.description}</p>
        <ul className="ruls">
          {screen.rules.map(rule => (
            <li key={rule}>{rule}</li>
          ))}
        </ul>
        {screen.note && <p className="note">{screen.note}</p>}
        <Go className="lk" href={`/screens?sql=${encodeURIComponent(screen.sql)}`}>
          Change the rules in SQL
        </Go>
      </section>
      <ScreenTable slug={slug} sql={screen.sql} columns={screen.columns} rows={made?.rows ?? null} asOf={made?.asOf ?? null} />
      <section className="wrap lists">
        <h2>More lists</h2>
        <ul className="lk6">
          {near.map(item => (
            <li key={item.slug}>
              <Go className="lk" href={`/screens/${item.slug}`}>
                {item.title}
              </Go>
              <p>{item.description}</p>
            </li>
          ))}
        </ul>
        <Go className="lk" href="/screens">
          All shares and lists
        </Go>
      </section>
      <Closing />
    </main>
  );
}

function Retired({ slug }: { slug: string }) {
  const retired = RETIRED_SCREENS[slug];
  if (!retired) notFound();
  const instead = getScreenBySlug(retired.instead)!;
  return (
    <main id="main" tabIndex={-1}>
      <section className="wrap fd alone">
        <h1>{retired.title} is gone</h1>
        <p className="lead">
          {retired.needs
            ? `This list needs ${retired.needs}, and our data does not have that. We would rather remove a list than make one up.`
            : 'A better list has taken its place.'}
        </p>
        <div className="acts">
          <Go className="btn" href={`/screens/${instead.slug}`}>
            Open {instead.title}
          </Go>
          <Go className="lk" href="/screens">
            See all lists
          </Go>
        </div>
      </section>
      <Closing />
    </main>
  );
}
