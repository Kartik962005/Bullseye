import { ImageResponse } from 'next/og';

export const alt = 'Bullseye, research for Indian stocks';
export const size = { width: 1200, height: 630 };
export const contentType = 'image/png';

/** The card shown when a link is shared: the page's colour, a price line and the dot it ends in. */
export default function OpengraphImage() {
  return new ImageResponse(
    (
      <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column', position: 'relative', padding: '64px 72px', background: '#17388c', color: '#ffffff', fontFamily: 'sans-serif' }}>
        <svg width="1200" height="630" viewBox="0 0 1200 630" fill="none" style={{ position: 'absolute', left: 0, top: 0 }}>
          <path
            d="M0 372 L46 352 L88 366 L132 318 L178 336 L222 296 L262 322 L306 286 L352 310 L398 342 L440 318 L486 362 L530 346 L574 396 L620 374 L664 420 L708 398 L752 446 L798 428 L842 470 L886 452 L930 496"
            stroke="#ffffff"
            strokeWidth="5"
            strokeLinejoin="round"
            strokeLinecap="round"
          />
          <circle cx="930" cy="496" r="13" fill="#ffffff" />
          <path d="M930 496 L1200 556" stroke="#aabee5" strokeWidth="4" strokeDasharray="3 13" strokeLinecap="round" />
        </svg>
        <div style={{ display: 'flex', alignItems: 'center', gap: 18 }}>
          <svg width="50" height="50" viewBox="0 0 32 32" fill="none">
            <circle cx="16" cy="16" r="12.4" stroke="#ffffff" strokeWidth="3.6" />
            <circle cx="18.9" cy="13.1" r="4.5" fill="#ffffff" />
          </svg>
          <div style={{ fontSize: 40, letterSpacing: -1 }}>Bullseye</div>
        </div>
        <div style={{ display: 'flex', marginTop: 46, fontSize: 60, letterSpacing: -2.4, lineHeight: 1.1 }}>Which shares may trail the market next</div>
        <div style={{ display: 'flex', marginTop: 'auto', fontSize: 26, color: '#dbe4f7' }}>Research, not investment advice. Not SEBI-registered.</div>
      </div>
    ),
    size,
  );
}
