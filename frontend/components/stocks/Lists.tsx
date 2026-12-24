import { CATEGORIES, SCREENS, SECTOR_INFO } from '@/app/screens/screen-data';
import { Go } from '@/components/site/travel';

/** Every ready-made list and every sector, as plain links. */
export function Lists() {
  return (
    <section className="wrap lists">
      <h2>Ready-made lists</h2>
      <div className="ls">
        {CATEGORIES.map(category => (
          <div key={category.id}>
            <div>
              <h3>{category.id}</h3>
              <p>{category.blurb}</p>
            </div>
            <ul>
              {SCREENS.filter(screen => screen.category === category.id).map(screen => (
                <li key={screen.slug}>
                  <Go className="lk" href={`/screens/${screen.slug}`}>
                    {screen.title}
                  </Go>
                </li>
              ))}
            </ul>
          </div>
        ))}
        <div>
          <div>
            <h3>Sectors</h3>
            <p>Every share of one kind, largest first</p>
          </div>
          <ul>
            {Object.entries(SECTOR_INFO).map(([sector, { label }]) => (
              <li key={sector}>
                <Go className="lk" href={`/screens/sector/${encodeURIComponent(sector)}`}>
                  {label}
                </Go>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
