/** Theme constants shared by the server layout and client code. */

export type Theme = 'dark' | 'light';

export const THEME_STORAGE_KEY = 'bullseye-theme';
export const THEME_EVENT = 'bullseye-theme';

/** Every visitor starts in light mode; dark is only used once they choose it. */
export const DEFAULT_THEME: Theme = 'light';

/** Browser toolbar colour for each theme (matches --paper in globals.css). */
export const THEME_BAR_COLOR: Record<Theme, string> = { light: '#ffffff', dark: '#0c0f15' };

/**
 * Runs before first paint (inlined in app/layout.tsx) so the page never flashes
 * the wrong theme: a saved choice wins, otherwise light. It also marks the page
 * when the system asks for less motion, so nothing starts to move first.
 */
export const THEME_BOOT_SCRIPT = `(function(){var d=document.documentElement,t='${DEFAULT_THEME}';try{var s=localStorage.getItem('${THEME_STORAGE_KEY}');if(s==='light'||s==='dark'){t=s;}}catch(e){}d.dataset.theme=t;var m=document.querySelector('meta[name="theme-color"]');if(m){m.setAttribute('content',t==='dark'?'${THEME_BAR_COLOR.dark}':'${THEME_BAR_COLOR.light}');}try{if(matchMedia('(prefers-reduced-motion: reduce)').matches){d.classList.add('still');}}catch(e){}})();`;
