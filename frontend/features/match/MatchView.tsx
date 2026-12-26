import {useEffect, useMemo, useState} from 'react';
import type {Suggestion} from '../../lib/api';
import {useI18n} from '../../i18n';
import {Bubble} from '../../components/Bubble';
import {ProfileCard} from '../../components/ProfileCard';
import {MatchOrbit} from './MatchOrbit';

type Props = {
  suggestions: Suggestion[]; matches: Suggestion[]; busy: boolean; myName?: string;
  onRefresh: () => void; onOpen: (person: Suggestion) => void; onLike: (person: Suggestion, like: boolean) => void; onMessage: (person: Suggestion) => void;
};
/** Interest matching, shown as Discover's first sub-tab. The server ranks people by shared interests; nothing here is AI. */
export function MatchView({suggestions, matches, busy, myName, onRefresh, onOpen, onLike, onMessage}: Props) {
  const {t, lang} = useI18n();
  const [spotlightOpen, setSpotlightOpen] = useState(false);
  const [spotlightIndex, setSpotlightIndex] = useState(0);
  const [spotlightId, setSpotlightId] = useState<string | null>(null);

  useEffect(() => {
    if (!spotlightOpen) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setSpotlightOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [spotlightOpen]);

  const floatingTags = useMemo(() => {
    const fallback = lang === 'en' ? ['Board games', 'Photography', 'Coffee'] : ['桌游', '摄影', '咖啡'];
    const real: string[] = [];
    for (const p of suggestions) {
      for (const tag of p.shared_interests) {
        if (tag && !real.includes(tag)) real.push(tag);
        if (real.length >= 3) break;
      }
      if (real.length >= 3) break;
    }
    for (const f of fallback) {
      if (real.length >= 3) break;
      if (!real.includes(f)) real.push(f);
    }
    return real;
  }, [suggestions, lang]);

  const candidate = useMemo(() => {
    if (!spotlightOpen) return null;
    if (spotlightId) {
      const matched = matches.find(p => p.id === spotlightId);
      if (matched) return matched;
      const suggested = suggestions.find(p => p.id === spotlightId);
      if (suggested) return suggested;
    }
    return suggestions.length > 0 ? suggestions[spotlightIndex % suggestions.length] : null;
  }, [spotlightOpen, spotlightId, spotlightIndex, matches, suggestions]);

  const isMatched = candidate ? matches.some(p => p.id === candidate.id) : false;

  const openSpotlight = () => {
    if (!suggestions.length) return;
    setSpotlightIndex(0);
    setSpotlightId(suggestions[0].id);
    setSpotlightOpen(true);
  };
  const nextSpotlight = () => {
    if (suggestions.length <= 1) return;
    const cur = candidate ? suggestions.findIndex(p => p.id === candidate.id) : -1;
    const nextIdx = (cur >= 0 ? cur + 1 : spotlightIndex + 1) % suggestions.length;
    setSpotlightIndex(nextIdx);
    setSpotlightId(suggestions[nextIdx].id);
  };

  const reason = (person: Suggestion) => person.shared_interests.length
    ? <p className="match-reason">{t.match.shared}{person.shared_interests.map(tag =>
        <span key={tag} className={'tag ' + (person.rare_shared_interests?.includes(tag) ? 'rare' : '')}>{tag}</span>)}
        {!!person.rare_shared_interests?.length && <span className="small"> {t.match.rare}</span>}</p>
    : <p className="match-reason small">{t.match.noneShared}</p>;

  const candidateMeta = candidate ? [candidate.major, candidate.year, candidate.mbti].filter(Boolean).join(' · ') : '';

  return <>
    <section className="match-hero-card" aria-label={t.matchHero.title}>
      <div className="planet-stage" aria-hidden="true">
        <span className="planet-ring r-a"/>
        <span className="planet-ring r-b"/>
        <span className="planet-core"/>
        {floatingTags.map((tag, i) => <span key={tag} className={'planet-tag t' + (i + 1)}>{tag}</span>)}
      </div>
      <span className="planet-online-pill">{t.matchHero.badge(suggestions.length)}</span>
      <h2>{t.matchHero.title}</h2>
      <p className="subtitle">{t.matchHero.subtitle}</p>
      <button type="button" className="primary planet-start-btn" disabled={suggestions.length === 0 || busy} onClick={openSpotlight}>
        {t.matchHero.start}
      </button>
    </section>
    <p className="subtitle">{t.match.subtitle}</p>
    <button className="outline" disabled={busy} onClick={onRefresh}>{t.match.refresh}</button>
    {suggestions.length > 0 && <MatchOrbit people={suggestions} myName={myName} onOpen={onOpen}/>}
    {matches.length > 0 && <section className="match-section" aria-label={t.match.mutualTitle}>
      <h2>{t.match.mutualTitle}</h2>
      <div className="info-banner">{t.match.mutualNote}</div>
      <div className="people-grid">{matches.map(p => <ProfileCard profile={p} key={p.id} onOpen={() => onOpen(p)} footer={<>{reason(p)}<button className="primary" disabled={busy} onClick={() => onMessage(p)}>{t.chat.message}</button></>}/>)}</div>
    </section>}
    <section className="match-section" aria-label={t.match.suggestTitle}>
      <h2>{t.match.suggestTitle}</h2>
      <div className="people-grid">{suggestions.map(p => <ProfileCard profile={p} key={p.id} onOpen={() => onOpen(p)} footer={<>
        {reason(p)}
        <button className={p.liked ? 'outline' : 'primary'} disabled={busy} aria-pressed={!!p.liked} onClick={() => onLike(p, !p.liked)}>
          {p.liked ? t.match.liked : t.match.like}
        </button>
      </>}/>)}</div>
      {!suggestions.length && <section className="empty-state"><span>✳</span><h2>{t.match.emptyTitle}</h2><p>{t.match.emptyText}</p></section>}
    </section>
    <p className="small">{t.match.privacy}</p>
    {spotlightOpen && candidate && <div className="modal-backdrop" onClick={e => { if (e.target === e.currentTarget) setSpotlightOpen(false); }}>
      <div className="live-dialog match-spotlight" role="dialog" aria-modal="true" aria-label={t.matchHero.modalTitle}>
        <button type="button" className="icon close" aria-label={t.modal.close} onClick={() => setSpotlightOpen(false)}>×</button>
        <div className="match-spotlight-avatar">
          <Bubble id={candidate.id} name={candidate.nickname} photo={candidate.photos?.[0]} size="big" same={candidate.shared_interests.length > 0}/>
        </div>
        <span className="match-spotlight-score">{t.matchHero.sharedBadge(candidate.shared_interests.length)}</span>
        <h2>{candidate.nickname || t.card.nickname}{candidate.age ? ` · ${candidate.age}` : ''}</h2>
        {candidateMeta && <p className="small">{candidateMeta}</p>}
        <p className="small">{t.matchHero.sharedCount(candidate.shared_interests.length, candidate.shared_interests.join(lang === 'en' ? ', ' : '、'))}</p>
        {candidate.shared_interests.length > 0 && <div className="tags match-spotlight-tags">
          {candidate.shared_interests.map(tag => <span key={tag} className={'tag ' + (candidate.rare_shared_interests?.includes(tag) ? 'rare' : '')}>{tag}</span>)}
        </div>}
        <div className="match-spotlight-actions">
          {isMatched
            ? <button type="button" className="primary" disabled={busy} onClick={() => { setSpotlightOpen(false); onMessage(candidate); }}>{t.matchHero.chatNow}</button>
            : <button type="button" className={candidate.liked ? 'outline' : 'primary'} disabled={busy} aria-pressed={!!candidate.liked} onClick={() => onLike(candidate, !candidate.liked)}>
                {candidate.liked ? t.match.liked : t.match.like}
              </button>}
          {suggestions.length > 1 && <button type="button" className="outline" disabled={busy} onClick={nextSpotlight}>{t.matchHero.nextCandidate}</button>}
        </div>
      </div>
    </div>}
  </>;
}
