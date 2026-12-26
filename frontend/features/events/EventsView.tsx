import {useEffect, useId, useState} from 'react';
import type {CampusEvent} from '../../lib/api';
import type {AppCtx} from '../../lib/app';
import {useI18n} from '../../i18n';
import {Bubble} from '../../components/Bubble';
import {LiveRoom} from '../square/LiveRoom';

export const KINDS = ['boardgame', 'meal', 'meetup', 'sport', 'study', 'other'] as const;
const SYMBOL: Record<string, string> = {boardgame: '🎲', meal: '🍜', meetup: '✨', sport: '🏃', study: '📚', other: '◍'};
const when = (seconds: number) => new Date(seconds * 1000).toLocaleString([], {weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});

/** Events and meetups: browse, host, join, and talk in the event's group chat. */
const MAX_TAGS = 3;
type Props = {
  ctx: AppCtx;
  onProfile: (id: string) => void;
  openId?: number | null;
  onOpened?: () => void;
  initialCreating?: boolean;
  onInitialCreatingHandled?: () => void;
};
export function EventsView({ctx, onProfile, openId, onOpened, initialCreating, onInitialCreatingHandled}: Props) {
  const {t} = useI18n();
  const {api, busy, run, notify, me} = ctx;
  const capacityId = useId();
  const [tags, setTags] = useState<string[]>([]);
  const [kind, setKind] = useState<typeof KINDS[number]>('boardgame');
  const [capacity, setCapacity] = useState('4');
  const [place, setPlace] = useState('');
  const [events, setEvents] = useState<CampusEvent[]>([]), [loaded, setLoaded] = useState(false);
  const [creating, setCreating] = useState(Boolean(initialCreating)), [open, setOpen] = useState<CampusEvent | null>(null);
  useEffect(() => {
    if (!initialCreating) return;
    setOpen(null);
    setCreating(true);
    onInitialCreatingHandled?.();
  }, [initialCreating]); // eslint-disable-line react-hooks/exhaustive-deps
  const fetchEvents = async () => {
    setEvents((await api.request<{items: CampusEvent[]}>('/events')).items); setLoaded(true);
    // Arriving from a chat invitation: open that event straight away.
    if (openId) {onOpened?.(); setOpen((await api.request<{event: CampusEvent}>('/events/' + openId)).event);}
  };
  useEffect(() => {
    let active = true;
    fetchEvents().catch(e => {if (active) notify(e instanceof Error ? e.message : t.genericError, true);});
    return () => {active = false;};
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const replace = (event: CampusEvent) => setEvents(list => list.map(e => e.id === event.id ? {...e, ...event} : e));
  const stepCapacity = (delta: number) => setCapacity(cur => {
    const parsed = parseInt(cur, 10);
    const base = Number.isFinite(parsed) ? parsed : 4;
    return String(Math.min(50, Math.max(2, base + delta)));
  });
  const capacityNum = parseInt(capacity, 10);
  const capacityBase = Number.isFinite(capacityNum) ? capacityNum : 4;

  const show = (event: CampusEvent) => run(async () => setOpen((await api.request<{event: CampusEvent}>('/events/' + event.id)).event));
  const join = (event: CampusEvent, wanted: boolean) => run(async () => {
    const result = await api.request<{event: CampusEvent}>(`/events/${event.id}/join`, 'POST', {join: wanted});
    replace(result.event);
    if (open?.id === event.id) setOpen((await api.request<{event: CampusEvent}>('/events/' + event.id)).event);
    notify(wanted ? t.events.joined : t.events.left);
  });
  const cancel = (event: CampusEvent) => run(async () => {
    await api.request('/events/' + event.id, 'DELETE', {});
    setEvents(list => list.filter(e => e.id !== event.id)); setOpen(null); notify(t.events.cancelled);
  });
  const create = (form: HTMLFormElement) => run(async () => {
    const data = new FormData(form);
    const starts = new Date(String(data.get('starts_at'))).getTime();
    if (!Number.isFinite(starts)) throw new Error(t.events.needTime);
    const result = await api.request<{event: CampusEvent}>('/events', 'POST', {
      title: data.get('title'), kind: data.get('kind'), place: data.get('place'), description: data.get('description') || '',
      starts_at: Math.floor(starts / 1000), capacity: Number(data.get('capacity')), tags});
    setEvents(list => [...list, result.event].sort((a, b) => a.starts_at - b.starts_at));
    setCreating(false); setTags([]); setKind('boardgame'); setCapacity('4'); setPlace('');
    notify(t.events.created);
  });
  const joinButton = (event: CampusEvent) => event.mine ? <span className="pill">{t.events.hosting}</span>
    : event.joined ? <button className="outline" disabled={busy} onClick={() => void join(event, false)}>{t.events.leave}</button>
    : <button className="primary" disabled={busy || event.full} onClick={() => void join(event, true)}>{event.full ? t.events.full : t.events.join}</button>;
  // Why this event may suit the viewer: a shared interest, or someone they matched with is going.
  const reasons = (event: CampusEvent) => <>
    {!!event.tags?.length && <div className="tags">{event.tags.map(tag => <span key={tag} className={'tag ' + (event.shared_tags?.includes(tag) ? 'rare' : '')}>{tag}</span>)}</div>}
    {!!event.shared_tags?.length && <p className="match-reason">{t.events.sharedTags(event.shared_tags.join('、'))}</p>}
    {!!event.matches_going?.length && <p className="match-reason">{t.events.matchGoing(event.matches_going.map(m => m.nickname).join('、'))}</p>}
  </>;
  const myTags = me?.profile.interests || [];
  const facts = (event: CampusEvent) => <dl className="event-facts">
    <div><dt>{t.events.time}</dt><dd>{when(event.starts_at)}</dd></div>
    <div><dt>{t.events.place}</dt><dd>{event.place}</dd></div>
    <div><dt>{t.events.people}</dt><dd>{t.events.going(event.going, event.capacity)}</dd></div>
  </dl>;

  if (open) return <div className="event-detail">
    <button className="outline" onClick={() => setOpen(null)}>{t.events.back}</button>
    <article className="post" aria-label={open.title}>
      <span className="pill">{SYMBOL[open.kind]} {t.events.kinds[open.kind as typeof KINDS[number]] || open.kind}</span>
      <h1>{open.title}</h1>
      {facts(open)}
      {reasons(open)}
      {open.description && <p className="post-body">{open.description}</p>}
      <p className="small">{t.events.safety}</p>
      <h2>{t.events.members}</h2>
      <div className="event-members">{open.members?.map(m => <button key={m.id} className="post-author" onClick={() => onProfile(m.id)}>
        <Bubble id={m.id} name={m.nickname} photo={m.photos?.[0]} size="small"/><span><strong>{m.nickname}</strong>{m.id === open.host.id && <span className="small">{t.events.host}</span>}</span>
      </button>)}</div>
      <div className="post-actions">{joinButton(open)}
        {open.mine && <button className="danger" disabled={busy} onClick={() => void cancel(open)}>{t.events.cancel}</button>}</div>
    </article>
    {open.joined ? <><h2>{t.events.chatTitle}</h2>
      <LiveRoom ctx={ctx} onProfile={onProfile} path={`/events/${open.id}/messages`} label={t.events.chatTitle} emptyText={t.events.chatEmpty} inputLabel={t.events.chatInput} placeholder={t.events.chatPlaceholder}/></>
      : <p className="info-banner">{t.events.chatLocked}</p>}
  </div>;

  return <>
    <div className="page-heading">
      <div><h1>{t.events.title}</h1><p className="subtitle">{t.events.subtitle}</p></div>
      <button className="primary" onClick={() => setCreating(!creating)} aria-expanded={creating}>{creating ? t.events.closeForm : t.events.host_cta}</button>
    </div>
    {creating && <form className="form-card composer event-form" onSubmit={e => {e.preventDefault(); void create(e.currentTarget);}}>
      <fieldset disabled={busy}>
        <label className="field"><span>{t.events.fTitle}</span><input name="title" required maxLength={60} placeholder={t.events.fTitlePlaceholder}/></label>
        <div className="kind-chips">
          {KINDS.map(k => <button type="button" key={k} className={'kind-chip' + (kind === k ? ' selected' : '')} aria-pressed={kind === k} onClick={() => setKind(k)}>
            <span aria-hidden="true">{SYMBOL[k]}</span> {t.events.kinds[k]}
          </button>)}
        </div>
        <div className="form-grid">
          <label className="field"><span>{t.events.fKind}</span><select name="kind" value={kind} onChange={e => setKind(e.target.value as typeof KINDS[number])}>{KINDS.map(k => <option key={k} value={k}>{t.events.kinds[k]}</option>)}</select></label>
          <div className="field">
            <label htmlFor={capacityId}><span>{t.events.fCapacity}</span></label>
            <div className="stepper-control">
              <button type="button" className="outline stepper-btn" aria-label="-" disabled={capacityBase <= 2} onClick={() => stepCapacity(-1)}>−</button>
              <input id={capacityId} name="capacity" type="number" min={2} max={50} value={capacity} onChange={e => setCapacity(e.target.value)} required/>
              <button type="button" className="outline stepper-btn" aria-label="+" disabled={capacityBase >= 50} onClick={() => stepCapacity(1)}>+</button>
            </div>
          </div>
          <label className="field"><span>{t.events.time}</span><input name="starts_at" type="datetime-local" required/></label>
          <label className="field"><span>{t.events.place}</span><input name="place" required maxLength={100} value={place} onChange={e => setPlace(e.target.value)} placeholder={t.events.fPlacePlaceholder}/></label>
        </div>
        <div className="spot-chips">
          {t.squareHero.campusSpots.map(spot => <button type="button" key={spot} className={'spot-chip' + (place === spot ? ' selected' : '')} aria-pressed={place === spot} onClick={() => setPlace(spot)}>{spot}</button>)}
        </div>
        {myTags.length > 0 && <div className="tags" role="group" aria-label={t.events.fTags}>{myTags.map(tag => {
          const selected = tags.includes(tag);
          return <button type="button" key={tag} className={'tag ' + (selected ? 'selected' : '')} aria-pressed={selected} disabled={!selected && tags.length >= MAX_TAGS}
            onClick={() => setTags(selected ? tags.filter(x => x !== tag) : [...tags, tag])}>{tag}</button>;
        })}</div>}
        <label className="field"><span>{t.events.fDescription}</span><textarea name="description" rows={2} maxLength={500}/></label>
        <div className="composer-foot"><span className="small">{t.events.safety}</span><button className="primary" type="submit">{t.events.publish}</button></div>
      </fieldset>
    </form>}
    <div className="people-grid">{events.map(event => <article className="post event-card" key={event.id} aria-label={event.title}>
      <span className="event-symbol" aria-hidden="true">{SYMBOL[event.kind] || '◍'}</span>
      <span className="small">{t.events.kinds[event.kind as typeof KINDS[number]] || event.kind} · {t.events.by(event.host.nickname || '')}</span>
      <h3>{event.title}</h3>
      {facts(event)}
      {reasons(event)}
      <div className="post-actions">{joinButton(event)}<button className="outline" disabled={busy} onClick={() => void show(event)}>{t.events.details}</button></div>
    </article>)}</div>
    {loaded && !events.length && <section className="empty-state"><span>🎲</span><h2>{t.events.emptyTitle}</h2><p>{t.events.emptyText}</p></section>}
  </>;
}
