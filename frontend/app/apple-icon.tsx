import { ImageResponse } from 'next/og';

export const size = { width: 180, height: 180 };
export const contentType = 'image/png';

/** Home-screen icon on iPhone and iPad, which do not take SVG icons. */
export default function AppleIcon() {
  return new ImageResponse(
    (
      <div style={{ width: '100%', height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#17388c' }}>
        <svg width="116" height="116" viewBox="0 0 32 32" fill="none">
          <circle cx="16" cy="16" r="12.4" stroke="#ffffff" strokeWidth="3.6" />
          <circle cx="18.9" cy="13.1" r="4.5" fill="#ffffff" />
        </svg>
      </div>
    ),
    size,
  );
}
