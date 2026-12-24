// The few line icons of the site, on a 24-unit grid. Stroke width and colour come from globals.css.

const Icon = ({ children, className }: { children: React.ReactNode; className?: string }) => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className={className}>
    {children}
  </svg>
);

export const Mark = () => (
  <svg viewBox="0 0 32 32" aria-hidden="true">
    <circle cx="16" cy="16" r="12.4" fill="none" stroke="currentColor" strokeWidth="3.6" />
    <circle cx="18.9" cy="13.1" r="4.5" fill="currentColor" stroke="none" />
  </svg>
);
export const SearchIcon = () => (
  <Icon>
    <circle cx="10.5" cy="10.5" r="6.5" />
    <path d="M15.4 15.4L21 21" />
  </Icon>
);
export const CloseIcon = () => (
  <Icon>
    <path d="M6 6l12 12M18 6L6 18" />
  </Icon>
);
export const ThemeIcon = () => (
  <Icon>
    <circle cx="12" cy="12" r="8.2" />
    <path className="hf" d="M12 3.8a8.2 8.2 0 0 1 0 16.4z" />
  </Icon>
);
export const TonightIcon = () => (
  <Icon>
    <circle cx="12" cy="12" r="8.6" />
    <circle className="fl" cx="13.9" cy="10.1" r="2.7" />
  </Icon>
);
export const StocksIcon = () => (
  <Icon>
    <circle cx="10.5" cy="10.5" r="6.7" />
    <path d="M15.5 15.5L20.6 20.6" />
  </Icon>
);
export const RecordIcon = () => (
  <Icon>
    <path d="M5 20v-7M12 20V4M19 20v-11" />
  </Icon>
);
export const AskIcon = () => (
  <Icon>
    <path d="M4 5.5h16v11.4h-8.6L7 20.4v-3.5H4z" />
  </Icon>
);
export const EmailIcon = () => (
  <Icon>
    <path d="M3.5 6h17v12.5h-17zM4 6.6l8 6.4 8-6.4" />
  </Icon>
);
export const SendIcon = () => (
  <Icon>
    <path d="M12 19.5V5M5.5 11.5L12 5l6.5 6.5" />
  </Icon>
);
export const StopIcon = () => (
  <Icon>
    <rect className="solid" x="7" y="7" width="10" height="10" rx="2" />
  </Icon>
);
export const LessIcon = () => (
  <svg viewBox="0 0 20 20" aria-hidden="true">
    <path d="M4 10h12" />
  </svg>
);
export const MoreIcon = () => (
  <svg viewBox="0 0 20 20" aria-hidden="true">
    <path d="M4 10h12M10 4v12" />
  </svg>
);
