'use client';
import {useEffect, useRef, useState} from 'react';
import {ApiError, CampusApi, Config, Conversation, Me, PublicProfile, Suggestion} from '../lib/api';
import type {AppCtx} from '../lib/app';
import {useI18n} from '../i18n';
import {Shell, type Page} from '../components/Shell';
import {LoginView} from '../features/auth/LoginView';
import {WaitingView} from '../features/auth/WaitingView';
import {isApproved} from '../lib/verification';
import {ProfileEditor} from '../features/profile/ProfileEditor';
import {useProfileDraft} from '../features/profile/useProfileDraft';
import {DiscoverView, type DiscoverTab} from '../features/discover/DiscoverView';
import {ChatView} from '../features/chat/ChatView';
import {SquareView} from '../features/square/SquareView';
import {EventsView} from '../features/events/EventsView';
import {ModalLayer, type Modal} from '../features/safety/ModalLayer';
import {ReceiptView} from '../features/safety/ReceiptView';

/** Holds the session and decides which feature is shown. Each feature lives in /features. */
export default function CampusPage() {
  const {t} = useI18n();
  const api = useRef(new CampusApi()).current;
  const [config, setConfig] = useState<Config | null>(null), [me, setMe] = useState<Me | null>(null);
  const [page, setPage] = useState<Page>('profile');
  const [message, setMessage] = useState(''), [error, setError] = useState(false), [busy, setBusy] = useState(false), [loaded, setLoaded] = useState(false);
  const [people, setPeople] = useState<PublicProfile[]>([]), [cursor, setCursor] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]), [matches, setMatches] = useState<Suggestion[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]), [chatPeer, setChatPeer] = useState<string | null>(null);
  const [eventToOpen, setEventToOpen] = useState<number | null>(null), [discoverTab, setDiscoverTab] = useState<DiscoverTab>('match');
  const [composeFocusTick, setComposeFocusTick] = useState(0), [eventsAutoCreate, setEventsAutoCreate] = useState(false);
  const [modal, setModal] = useState<Modal>(null), [receipt, setReceipt] = useState('');
  const draft = useProfileDraft();
  const busyRef = useRef(false);

  const notify = (text: string, isError = false) => {setMessage(text); setError(isError);};
  const clearAccount = () => {setMe(null); draft.reset(); setPeople([]); setCursor(null); setSuggestions([]); setMatches([]); setConversations([]); setChatPeer(null); setComposeFocusTick(0); setEventsAutoCreate(false); setModal(null); api.clearSession();};
  const adopt = (value: Me) => {api.setSession(value.csrf); setMe(value); draft.load(value);};
  async function run(task: () => Promise<void>) {
    if (busyRef.current) return;
    busyRef.current = true; setBusy(true); setMessage('');
    try {await task();}
    catch (e) {if (e instanceof ApiError && e.status === 401) clearAccount(); notify(e instanceof Error ? e.message : t.genericError, true);}
    finally {busyRef.current = false; setBusy(false);}
  }
  async function bootstrap() {
    const cfg = await api.request<Config>('/config'); api.setConfig(cfg); setConfig(cfg);
    try {adopt(await api.request<Me>('/me'));} catch (e) {if (!(e instanceof ApiError && e.status === 401)) throw e;}
  }
  useEffect(() => {
    let current = true;
    (async () => {
      try {await bootstrap();} catch (e) {if (current) notify(e instanceof Error ? e.message : t.bootError, true);} finally {if (current) setLoaded(true);}
    })();
    return () => {current = false;};
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  async function loadBackground(task: () => Promise<void>) {
    try {await task();}
    catch (e) {if (e instanceof ApiError && e.status === 401) clearAccount(); notify(e instanceof Error ? e.message : t.genericError, true);}
  }
  async function discover(append = false) {
    const result = await api.request<{items: PublicProfile[]; next_cursor: string | null}>('/profiles' + (append && cursor ? '?cursor=' + encodeURIComponent(cursor) : ''));
    setPeople(prev => append ? [...prev, ...result.items] : result.items); setCursor(result.next_cursor);
  }
  async function loadMatch() {
    const [suggested, mutual] = await Promise.all([
      api.request<{items: Suggestion[]}>('/matches/suggestions'),
      api.request<{items: Suggestion[]}>('/matches'),
    ]);
    setSuggestions(suggested.items); setMatches(mutual.items);
  }
  async function loadChats() {setConversations((await api.request<{items: Conversation[]}>('/chats')).items);}
  async function openChat(peer: string | null) {setChatPeer(peer); setPage('chat'); await loadChats();}
  // "Follow" (2026-12-11) is stored as the old like: a mutual follow opens a private chat.
  async function like(person: PublicProfile, wanted: boolean) {
    const result = wanted ? await api.request<{matched: boolean}>('/likes', 'POST', {target_id: person.id})
      : await api.request<{matched: boolean}>('/likes/' + encodeURIComponent(person.id), 'DELETE', {});
    const state = {following: wanted, mutual: wanted && result.matched};
    setPeople(list => list.map(p => p.id === person.id ? {...p, ...state} : p));
    setModal(open => open?.kind === 'profile' && open.person.id === person.id ? {...open, person: {...open.person, ...state}} : open);
    await loadMatch();
    notify(!wanted ? t.match.likeRemoved : result.matched ? t.match.matched(person.nickname || '') : t.match.likeSent);
  }
  const openProfile = (id: string) => void run(async () => setModal({kind: 'profile', person: await api.request<PublicProfile>('/profiles/' + id)}));
  function navigate(target: Page) {
    if (!me) {setPage('profile'); notify(t.loginFirst); return;}
    if (!isApproved(me)) {setPage('profile'); notify(t.waiting.first); return;}  // sign in, wait for approval, then everything opens
    setMessage('');
    setPage(target);
    if (target === 'discover') {void loadBackground(async () => {await Promise.all([loadMatch(), discover()]);}); return;}  // For you opens first
    if (target === 'chat') {setChatPeer(null); void loadBackground(() => loadChats()); return;}
  }
  const ctx: AppCtx = {api, busy, config, me, run, notify, adopt, setMe};

  let view: React.ReactNode;
  if (!loaded) view = <div className="form-card"><h1>{t.loadingTitle}</h1><p>{t.loadingText}</p></div>;
  else if (!config) view = <div className="form-card"><h1>{t.offlineTitle}</h1>
    <button className="primary" disabled={busy} onClick={() => void run(async () => {await bootstrap(); notify(t.reconnected);})}>{t.reconnect}</button></div>;
  else if (receipt) view = <ReceiptView ctx={ctx} receipt={receipt} onBack={() => setReceipt('')}/>;
  else if (!me) view = <LoginView ctx={ctx} onLoggedIn={() => setPage('profile')}/>;
  else if (!isApproved(me)) view = <WaitingView ctx={ctx} onApproved={() => setPage('profile')} onDelete={() => setModal({kind: 'delete'})}/>;
  else if (page === 'profile') view = <ProfileEditor ctx={ctx} draft={draft} onDelete={() => setModal({kind: 'delete'})} onEnterSquare={() => {if (isApproved(me)) setPage('square');}}/>;
  else if (page === 'discover') view = <DiscoverView ctx={ctx} people={people} hasMore={!!cursor} busy={busy} tab={discoverTab} onTab={setDiscoverTab}
    onRefresh={() => void run(() => discover())} onMore={() => void run(() => discover(true))}
    suggestions={suggestions} matches={matches} onMatchRefresh={() => void run(() => loadMatch())}
    onLike={(p, wanted) => void run(() => like(p, wanted))} onMessage={p => void run(() => openChat(p.id))}
    onOpen={p => openProfile(p.id)}/>;
  else if (page === 'square') view = <SquareView ctx={ctx} onProfile={id => openProfile(id)} focusCompose={composeFocusTick}
    onOpenEvents={create => {setEventsAutoCreate(Boolean(create)); setPage('events');}}/>;
  else if (page === 'chat') view = <ChatView ctx={ctx} conversations={conversations} openPeer={chatPeer} onOpenPeer={setChatPeer} onReload={loadChats} onOpenEvent={id => {setEventToOpen(id); setPage('events');}}
    onProfile={id => openProfile(id)}/>;
  else view = <EventsView ctx={ctx} openId={eventToOpen} onOpened={() => setEventToOpen(null)} onProfile={id => openProfile(id)}
    initialCreating={eventsAutoCreate} onInitialCreatingHandled={() => setEventsAutoCreate(false)}/>;

  return <>
    <Shell page={page} me={me} config={config} busy={busy} message={message} error={error} onNavigate={navigate}
      onCompose={() => {
        if (!me) {setPage('profile'); notify(t.loginFirst); return;}
        if (!isApproved(me)) {setPage('profile'); notify(t.waiting.first); return;}
        setMessage('');
        setPage('square');
        setComposeFocusTick(n => n + 1);
      }}
      onLogout={() => void run(async () => {await api.request('/auth/logout', 'POST', {}); clearAccount(); setPage('profile'); notify(t.loggedOut);})}>
      {view}
    </Shell>
    <ModalLayer modal={modal} busy={busy} busyRef={busyRef} onClose={() => setModal(null)}
      onReportForm={person => setModal({kind: 'report', person})}
      onFollow={(person, wanted) => void run(() => like(person, wanted))} onMessage={person => void run(async () => {setModal(null); await openChat(person.id);})}
      onDelete={() => void run(async () => {const result = await api.request<{receipt: string}>('/me', 'DELETE', {}); clearAccount(); setReceipt(result.receipt); notify(t.modal.deleteAccepted);})}
      onBlock={person => void run(async () => {await api.request('/blocks', 'POST', {target_id: person.id}); setModal(null); if (page === 'square' || page === 'events') {/* these pages reload themselves when reopened */} else if (page === 'chat') await openChat(null); else {await loadMatch(); await discover();} notify(t.modal.blocked);})}
      onReport={(person, category, details) => void run(async () => {await api.request('/reports', 'POST', {target_id: person.id, category, details}); setModal(null); notify(t.modal.reported);})}/>
  </>;
}
