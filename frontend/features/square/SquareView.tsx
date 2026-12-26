import {useEffect, useRef, useState} from 'react';
import type {AppCtx} from '../../lib/app';
import {useI18n} from '../../i18n';
import {PostFeed} from './PostFeed';
import {LiveRoom} from './LiveRoom';

type Props = {
  ctx: AppCtx;
  onProfile: (id: string) => void;
  focusCompose?: number;
  onOpenEvents?: (create?: boolean) => void;
};

/** Campus Square: public posts, and one live room for the whole campus. */
export function SquareView({ctx, onProfile, focusCompose, onOpenEvents}: Props) {
  const {t} = useI18n();
  const [tab, setTab] = useState<'posts' | 'room'>('posts');
  const [filter, setFilter] = useState<'all' | 'daily'>('all');
  const [pendingFocus, setPendingFocus] = useState(false);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const focusComposer = () => {
    setTab('posts');
    const el = composerRef.current;
    if (el) {
      el.scrollIntoView?.({behavior: 'smooth', block: 'center'});
      el.focus();
      setPendingFocus(false);
      return;
    }
    setPendingFocus(true);
  };

  useEffect(() => {
    if (!focusCompose) return;
    setTab('posts');
    setPendingFocus(true);
  }, [focusCompose]);

  useEffect(() => {
    if (tab !== 'posts' || !pendingFocus) return;
    const el = composerRef.current;
    if (el) {
      el.scrollIntoView?.({behavior: 'smooth', block: 'center'});
      el.focus();
      setPendingFocus(false);
    }
  }, [tab, pendingFocus]);

  return <>
    <div className="page-heading">
      <div>
        <h1>{t.square.title}</h1>
        <p className="subtitle">{t.square.subtitle}</p>
      </div>
      <div className="segmented" role="tablist" aria-label={t.square.title}>
        {(['posts', 'room'] as const).map(key => <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{t.square.tabs[key]}</button>)}
      </div>
    </div>
    {tab === 'posts' ? <>
      <div className="square-quick-grid">
        <section className="square-quick-card go">
          <div className="square-quick-head">
            <span className="square-quick-icon" aria-hidden="true">🚀</span>
            <h2>{t.squareHero.goTitle}</h2>
          </div>
          <p>{t.squareHero.goDesc}</p>
          <button type="button" className="square-quick-cta" onClick={() => onOpenEvents?.(true)}>{t.squareHero.goCta}</button>
        </section>
        <section className="square-quick-card moment">
          <div className="square-quick-head">
            <span className="square-quick-icon" aria-hidden="true">✨</span>
            <h2>{t.squareHero.momentTitle}</h2>
          </div>
          <p>{t.squareHero.momentDesc}</p>
          <button type="button" className="square-quick-cta" onClick={focusComposer}>{t.squareHero.momentCta}</button>
        </section>
      </div>
      <div className="filter-pills">
        <button type="button" className={'filter-pill' + (filter === 'all' ? ' active' : '')} aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>{t.squareHero.filterAll}</button>
        <button type="button" className="filter-pill" onClick={() => onOpenEvents?.(false)}>{t.squareHero.filterBuddy}</button>
        <button type="button" className={'filter-pill' + (filter === 'daily' ? ' active' : '')} aria-pressed={filter === 'daily'} onClick={() => setFilter('daily')}>{t.squareHero.filterDaily}</button>
      </div>
      <PostFeed ctx={ctx} onProfile={onProfile} composerRef={composerRef}/>
    </> : <LiveRoom ctx={ctx} onProfile={onProfile}/>}
  </>;
}
export function stamp(seconds: number) {
  return new Date(seconds * 1000).toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});
}
