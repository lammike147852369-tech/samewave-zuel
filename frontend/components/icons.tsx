export function Logo() {
  return <svg viewBox="0 0 40 40" fill="none" aria-hidden="true" style={{filter: 'drop-shadow(0 6px 14px rgba(248, 158, 104, 0.28))'}}>
    <rect width="40" height="40" rx="13" fill="#ffffff"/>
    <path d="M8.5 21.5c3-11.5 8-11.5 11.5-.5s8 11 11.5-1.5" stroke="#1b1440" strokeWidth="3.1" strokeLinecap="round"/>
    <path d="M10.5 28c3.2-9 7.2-9 9.8-.5" stroke="#1b1440" strokeWidth="2.8" strokeLinecap="round" opacity="0.88"/>
  </svg>;
}
const paths: Record<string, React.ReactNode> = {
  profile: <><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/></>,
  discover: <><circle cx="10" cy="10" r="6"/><path d="m15 15 5 5M10 7v6m-3-3h6"/></>,
  match: <path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z"/>,
  events: <><rect x="4" y="5" width="16" height="16" rx="3"/><path d="M8 3v4m8-4v4M4 10h16m-11 4h1m4 0h1"/></>,
  register: <><rect x="4" y="3" width="16" height="18" rx="3"/><path d="M8 8h8m-8 4h5m-5 4h3"/></>,
  square: <><circle cx="12" cy="12" r="5"/><path d="M3.5 15.5c2.5 3 15-1.500 17-7"/></>,
  chat: <path d="M5 5h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-8l-5 4v-4H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z"/>,
};
export function Icon({name}: {name: string}) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">{paths[name]}</svg>;
}
