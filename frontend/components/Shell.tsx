import type {Config, Me} from '../lib/api';
import {useI18n} from '../i18n';
import {Icon, Logo} from './icons';

export type Page = 'square' | 'discover' | 'events' | 'chat' | 'profile';
// Match lives inside Discover as its first sub-tab (owner-confirmed 2026-12-11).
const ORDER: Page[] = ['square', 'discover', 'events', 'chat', 'profile'];
type Props = {
  page: Page; me: Me | null; config: Config | null; busy: boolean;
  message: string; error: boolean;
  onNavigate: (page: Page) => void; onLogout: () => void; onCompose?: () => void; children: React.ReactNode;
};
/** Page frame: side bar on desktop, bottom tab bar on phones, top bar with the language switch. */
export function Shell({page, me, config, busy, message, error, onNavigate, onLogout, onCompose, children}: Props) {
  const {t, lang, setLang} = useI18n();
  return <>
    <a className="skip" href="#main">{t.skip}</a>
    <div className="shell">
      <aside className="sidebar">
        <a className="brand" href="/" aria-label={t.brandAria}><Logo/><div>同频<small>CAMPUS</small></div></a>
        <div className="campus-label">YOUR LITTLE CORNER</div>
        <div className="campus-pill"><span className="dot"/>{t.campusPill}</div>
        <nav aria-label={t.navAria}>{ORDER.map(key => {
          const title = key === 'profile' && !me ? t.nav.login : t.nav[key];
          return <button key={key} aria-label={title} aria-current={page === key ? 'page' : undefined} className={`nav-item nav-item-${key}` + (page === key ? ' active' : '')} onClick={() => onNavigate(key)}>
            <Icon name={key === 'profile' && !me ? 'register' : key}/>
            <span className="label">{title}</span>
          </button>;
        })}</nav>
        <button type="button" className="nav-fab" aria-label={t.composeFab} onClick={() => onCompose ? onCompose() : onNavigate('square')}>
          <span className="nav-fab-circle" aria-hidden="true">＋</span>
          <span className="label">{t.composeFab}</span>
        </button>
        <div className="sidebar-bottom">
          <div className="mini-note"><strong>{t.sidebarStrong}</strong>{t.sidebarNote}</div>
          <p className="demo-label">{config?.development ? t.devLabel : t.prodLabel}</p>
        </div>
      </aside>
      <div className="content">
        <header className="topbar">
          <div className="topbar-brand">
            <a className="brand topbar-logo" href="/" aria-label={t.brandAria}><Logo/><span>同频</span></a>
            <span className="topbar-campus-pill"><span className="dot"/>{t.campusSubPill}</span>
          </div>
          <div className="crumb">CAMPUS <b>{t.crumb}</b></div>
          <div className="top-actions">
            {(!config || config.development) && <span className="connection-state">{config ? t.connected : t.connecting}</span>}
            <button className="outline lang-switch" aria-label={t.langAria} onClick={() => setLang(lang === 'zh' ? 'en' : 'zh')}>{t.langButton}</button>
            {me && <button disabled={busy} className="outline" onClick={onLogout}>{t.logout}</button>}
            {me && <div className="avatar-small" aria-hidden="true">{me.profile.nickname?.slice(0, 1) || '∿'}</div>}
          </div>
        </header>
        <main id="main" aria-busy={busy}>
          {me?.penalty?.active && <div className="penalty-banner" role="status">{t.penaltyNotice(new Date(me.penalty.until * 1000).toLocaleString(lang === 'en' ? 'en-US' : 'zh-CN', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'}), me.penalty.reason)}</div>}
          {message && <div className={'live-message ' + (error ? 'error' : '')} role={error ? 'alert' : 'status'}>{message}</div>}
          {children}
          <footer className="page-footer">{t.footer}</footer>
        </main>
      </div>
    </div>
  </>;
}
