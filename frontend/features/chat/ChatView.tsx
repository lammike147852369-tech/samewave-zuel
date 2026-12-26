import {useEffect, useRef, useState} from 'react';
import {ApiError, type CampusEvent, type ChatMessage, type ChatThread, type Conversation} from '../../lib/api';
import type {AppCtx} from '../../lib/app';
import {useI18n} from '../../i18n';
import {Bubble} from '../../components/Bubble';

const POLL_MS = 5000;
const CHANNELS = ['whatsapp', 'instagram'] as const;
type Props = {ctx: AppCtx; conversations: Conversation[]; openPeer: string | null; onOpenPeer: (id: string | null) => void; onReload: () => Promise<void>; onProfile: (id: string) => void; onOpenEvent: (id: number | null) => void};

/** Private chat with mutual matches. New messages are fetched every few seconds while a conversation is open. */
export function ChatView({ctx, conversations, openPeer, onOpenPeer, onReload, onProfile, onOpenEvent}: Props) {
  const {t} = useI18n();
  const {api, busy, run, notify} = ctx;
  const [thread, setThread] = useState<ChatThread | null>(null);
  const [text, setText] = useState('');
  const [picker, setPicker] = useState<CampusEvent[] | null>(null);
  const lastId = useRef(0);
  const scroller = useRef<HTMLDivElement>(null);
  const clock = (seconds: number) => new Date(seconds * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});

  useEffect(() => {
    setThread(null); setText(''); setPicker(null); lastId.current = 0;
    if (!openPeer) return;
    let current = true;
    const closed = async (e: unknown) => {
      if (!current || !(e instanceof ApiError) || e.status !== 404) return false;
      onOpenPeer(null); notify(t.chat.ended, true); await onReload().catch(() => {});
      return true;
    };
    const load = async () => {
      try {
        const data = await api.request<ChatThread>('/chats/' + encodeURIComponent(openPeer) + (lastId.current ? '?after=' + lastId.current : ''));
        if (!current) return;
        if (data.messages.length) {lastId.current = data.messages[data.messages.length - 1].id; void onReload().catch(() => {});}
        setThread(prev => prev && prev.peer.id === data.peer.id ? {...data, messages: merge(prev.messages, data.messages)} : data);
      } catch (e) {if (!(await closed(e)) && current && !lastId.current) notify(e instanceof Error ? e.message : t.genericError, true);}
    };
    void load();
    const timer = setInterval(() => void load(), POLL_MS);
    return () => {current = false; clearInterval(timer);};
  }, [openPeer]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {if (scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight;}, [thread?.messages.length]);

  const send = () => run(async () => {
    const body = text.trim();
    if (!body || !thread) return;
    const result = await api.request<{message: ChatMessage}>('/chats/' + encodeURIComponent(thread.peer.id) + '/messages', 'POST', {body});
    // The cursor is not moved here: a message from the other person may sit between the last one fetched and this one.
    setThread(prev => prev ? {...prev, messages: merge(prev.messages, [result.message])} : prev);
    setText('');
    void onReload().catch(() => {});
  });
  const day = (seconds: number) => new Date(seconds * 1000).toLocaleString([], {weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});
  const openPicker = () => picker ? setPicker(null) : void run(async () => setPicker((await api.request<{items: CampusEvent[]}>('/events')).items));
  const invite = (event: CampusEvent) => run(async () => {
    if (!thread) return;
    const result = await api.request<{message: ChatMessage}>('/chats/' + encodeURIComponent(thread.peer.id) + '/messages', 'POST', {event_id: event.id});
    setThread(prev => prev ? {...prev, messages: merge(prev.messages, [result.message])} : prev);
    setPicker(null); notify(t.chat.invited); void onReload().catch(() => {});
  });
  const share = (channel: typeof CHANNELS[number], wanted: boolean) => run(async () => {
    if (!thread) return;
    const result = await api.request<{my_shared: string[]}>('/chats/' + encodeURIComponent(thread.peer.id) + '/contact', 'POST', {channel, share: wanted});
    setThread(prev => prev ? {...prev, my_shared: result.my_shared} : prev);
    notify(wanted ? t.chat.shared(t.chat.channel[channel]) : t.chat.unshared(t.chat.channel[channel]));
  });

  return <div className={'chat-layout ' + (openPeer ? 'thread-open' : '')}>
    <section className="chat-list" aria-label={t.chat.listTitle}>
      <h1>{t.chat.listTitle}</h1>
      <p className="subtitle">{t.chat.subtitle}</p>
      {conversations.map(c => <button key={c.peer.id} className={'chat-row ' + (openPeer === c.peer.id ? 'active' : '')} onClick={() => onOpenPeer(c.peer.id)}>
        <Bubble id={c.peer.id} name={c.peer.nickname} photo={c.peer.photos?.[0]} size="small"/>
        <span className="chat-row-text">
          <strong>{c.peer.nickname}</strong>
          <span className="small">{c.last_message ? (c.last_message.mine ? t.chat.you : '') + (c.last_message.invite ? t.chat.invitePreview : c.last_message.body) : t.chat.sayHello}</span>
        </span>
        {c.unread > 0 && <span className="unread" aria-label={t.chat.unread(c.unread)}>{c.unread}</span>}
      </button>)}
      {!conversations.length && <div className="empty-state"><span>∿</span><h2>{t.chat.emptyTitle}</h2><p>{t.chat.emptyText}</p></div>}
    </section>
    {openPeer && <section className="chat-thread" aria-label={thread ? t.chat.with(thread.peer.nickname || '') : t.chat.loading}>
      <header className="chat-head">
        <button className="icon chat-back" aria-label={t.chat.back} onClick={() => {onOpenPeer(null); void onReload().catch(() => {});}}>‹</button>
        {thread && <><Bubble id={thread.peer.id} name={thread.peer.nickname} photo={thread.peer.photos?.[0]} size="small"/>
          <h2>{thread.peer.nickname}</h2>
          <button className="outline" onClick={() => onProfile(thread.peer.id)}>{t.chat.profile}</button></>}
      </header>
      {thread ? <>
        <details className="chat-contacts">
          <summary>{t.chat.contactsTitle}</summary>
          <p className="small">{t.chat.contactsNote}</p>
          {CHANNELS.map(channel => <label key={channel} className="chat-share">
            <input type="checkbox" disabled={busy} checked={thread.my_shared.includes(channel)} onChange={e => void share(channel, e.target.checked)}/>
            {t.chat.shareMine(t.chat.channel[channel])}
          </label>)}
          <p className="small">{t.chat.theirs(thread.peer.nickname || '')}{CHANNELS.filter(c => thread.peer_contacts[c]).length === 0 && t.chat.theirsNone}</p>
          {CHANNELS.map(channel => thread.peer_contacts[channel] && <p key={channel} className="chat-contact"><span className="small">{t.chat.channel[channel]}</span> <strong>{thread.peer_contacts[channel]}</strong></p>)}
        </details>
        <div className="chat-messages" ref={scroller} role="log" aria-label={t.chat.messages}>
          {!thread.messages.length && <div className="chat-hint">
            <p className="small">{t.chat.first}</p>
            <p className="small">{t.chat.startersTitle}</p>
            <div className="tags starters">{[...(thread.shared_interests?.[0] ? t.chat.starters(thread.shared_interests[0]) : []), ...t.chat.startersGeneric].slice(0, 3).map(line =>
              <button key={line} type="button" className="tag" onClick={() => setText(line)}>{line}</button>)}</div>
          </div>}
          {thread.messages.map(m => <div key={m.id} className={'chat-msg-row ' + (m.mine ? 'mine' : 'theirs')}>
            {!m.mine && <Bubble id={thread.peer.id} name={thread.peer.nickname} photo={thread.peer.photos?.[0]} size="small"/>}
            <p className={'msg ' + (m.mine ? 'mine' : 'theirs')}>
              {m.invite ? <span className="msg-body invite">
                <span className="small">{m.mine ? t.chat.inviteMine : t.chat.inviteTheirs}</span>
                {m.event ? <><strong>{m.event.title}</strong><span>{day(m.event.starts_at)}</span><span>{m.event.place}</span>
                  <button type="button" className="outline" onClick={() => onOpenEvent(m.event!.id)}>{t.chat.inviteOpen}</button></> : <span>{t.chat.inviteGone}</span>}
              </span> : <span className="msg-body">{m.body}</span>}<time className="small">{clock(m.created_at)}</time>
            </p>
          </div>)}
        </div>
        {picker && <div className="invite-picker" role="group" aria-label={t.chat.inviteTitle}>
          <p className="small">{t.chat.inviteTitle}</p>
          {picker.map(event => <button key={event.id} type="button" className="chat-row" disabled={busy} onClick={() => void invite(event)}>
            <span className="chat-row-text"><strong>{event.title}</strong><span className="small">{day(event.starts_at)} · {event.place}</span></span>
          </button>)}
          {!picker.length && <p className="small">{t.chat.inviteNone}</p>}
          <button type="button" className="outline" onClick={() => onOpenEvent(null)}>{t.chat.inviteHost}</button>
        </div>}
        <form className="chat-compose" onSubmit={e => {e.preventDefault(); void send();}}>
          <button type="button" className="icon" aria-label={t.chat.inviteButton} aria-expanded={!!picker} disabled={busy} onClick={openPicker}>⚄</button>
          <input aria-label={t.chat.inputLabel} placeholder={t.chat.placeholder} maxLength={1000} value={text} onChange={e => setText(e.target.value)} autoComplete="off"/>
          <button className="primary chat-send-circle" type="submit" aria-label={t.chat.send} disabled={busy || !text.trim()}>
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M22 2L11 13"/>
              <path d="M22 2L15 22l-4-9-9-4 20-7z"/>
            </svg>
          </button>
        </form>
      </> : <p className="small chat-hint">{t.chat.loading}</p>}
    </section>}
  </div>;
}
function merge(old: ChatMessage[], fresh: ChatMessage[]) {
  const seen = new Set(old.map(m => m.id));
  // Sorted by id: a reply fetched after my own newer message still belongs before it.
  return [...old, ...fresh.filter(m => !seen.has(m.id))].sort((a, b) => a.id - b.id);
}
