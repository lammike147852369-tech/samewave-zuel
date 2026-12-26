import {act, render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {ApiError, CampusApi, ChatMessage, Me} from '../lib/api';

const me: Me = {user_information_exists: true, user: {id: 'me', email: 'student@example.test', campus: 'unm'}, profile: {nickname: '小林', age: 21, interests: ['观鸟']}, private: {student_id: 'TEST1', whatsapp: '+60123456789', instagram: 'student_test'}, version: 1, visibility: 'published', verification: {status: 'approved', expires: 4102444800}, media: [], csrf: 'session-test'};
const peer = {id: 'a', nickname: 'Amir', photos: []};
let messages: ChatMessage[], myShared: string[], peerContacts: Record<string, string>, ended: boolean, hasMatch: boolean;
const request = vi.spyOn(CampusApi.prototype, 'request');
beforeEach(() => {
  messages = [{id: 1, mine: false, body: '周五一起桌游吗？', created_at: 1800000000}]; myShared = []; peerContacts = {}; ended = false; hasMatch = true;
  localStorage.clear(); request.mockReset();
  request.mockImplementation(async (path, method = 'GET', data) => {
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/chats') return {items: hasMatch && !ended ? [{peer, last_message: messages[messages.length - 1] || null, unread: messages.filter(m => !m.mine).length}] : []};
    if (path.startsWith('/chats/a') && method === 'GET') {
      if (ended) throw new ApiError('对话不存在。', 404);
      const after = Number(new URLSearchParams(path.split('?')[1] || '').get('after') || 0);
      return {peer, messages: messages.filter(m => m.id > after), peer_contacts: peerContacts, my_shared: myShared};
    }
    if (path === '/chats/a/messages') {const message = {id: messages.length + 1, mine: true, body: (data as {body: string}).body, created_at: 1800000100}; messages = [...messages, message]; return {message};}
    if (path === '/chats/a/contact') {const d = data as {channel: string; share: boolean}; myShared = d.share ? [...myShared, d.channel] : myShared.filter(c => c !== d.channel); return {my_shared: myShared};}
    if (path === '/matches/suggestions') return {items: []};
    if (path === '/profiles') return {items: [], next_cursor: null};
    if (path === '/matches') return {items: [{...peer, age: 22, interests: ['观鸟'], shared_interests: ['观鸟']}]};
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
afterEach(() => vi.useRealTimers());
async function openChats(user = userEvent.setup()) {
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: '聊天'}));
  await screen.findByRole('heading', {name: '聊天'});
  return user;
}

it('lists matched classmates with unread counts and opens the conversation', async () => {
  const user = await openChats();
  const row = screen.getByRole('button', {name: /Amir/});
  expect(within(row).getByText('周五一起桌游吗？')).toBeVisible();
  expect(within(row).getByLabelText('1 条未读')).toBeVisible();
  await user.click(row);
  const log = await screen.findByRole('log', {name: '消息记录'});
  expect(within(log).getByText('周五一起桌游吗？').closest('.msg')).toHaveClass('theirs');
  expect(screen.getByRole('region', {name: '与 Amir 的对话'})).toBeVisible();
});
it('sends a message, shows it as mine, and clears the box', async () => {
  const user = await openChats();
  await user.click(screen.getByRole('button', {name: /Amir/}));
  const box = await screen.findByLabelText('输入消息');
  expect(screen.getByRole('button', {name: '发送'})).toBeDisabled();
  await user.type(box, '  好呀！ ');
  await user.click(screen.getByRole('button', {name: '发送'}));
  expect(request).toHaveBeenCalledWith('/chats/a/messages', 'POST', {body: '好呀！'});
  expect((await screen.findByText('好呀！')).closest('.msg')).toHaveClass('mine');
  expect(box).toHaveValue('');
});
it('picks up new messages while the conversation is open, without duplicates', async () => {
  vi.useFakeTimers({shouldAdvanceTime: true});
  const user = await openChats(userEvent.setup({advanceTimers: vi.advanceTimersByTime}));
  await user.click(screen.getByRole('button', {name: /Amir/}));
  await screen.findByRole('log', {name: '消息记录'});
  messages = [...messages, {id: 2, mine: false, body: '我带卡坦岛', created_at: 1800000200}];
  await act(async () => {await vi.advanceTimersByTimeAsync(5100);});
  expect(await within(screen.getByRole('log')).findByText('我带卡坦岛')).toBeVisible();
  expect(within(screen.getByRole('button', {name: /Amir/})).getByText('我带卡坦岛')).toBeVisible();  // list preview follows
  expect(request).toHaveBeenCalledWith('/chats/a?after=1');
  await act(async () => {await vi.advanceTimersByTimeAsync(5100);});
  expect(within(screen.getByRole('log')).getAllByText('我带卡坦岛')).toHaveLength(1);
  // Their message arrives just before mine is sent: it must not be skipped.
  messages = [...messages, {id: 3, mine: false, body: '几点见？', created_at: 1800000300}];
  await user.type(screen.getByLabelText('输入消息'), '七点');
  await user.click(screen.getByRole('button', {name: '发送'}));
  await act(async () => {await vi.advanceTimersByTimeAsync(5100);});
  const log = screen.getByRole('log');
  expect(within(log).getByText('几点见？')).toBeVisible();
  expect(within(log).getAllByText('七点')).toHaveLength(1);
  expect(Array.from(log.querySelectorAll('.msg-body')).map(el => el.textContent)).toEqual(['周五一起桌游吗？', '我带卡坦岛', '几点见？', '七点']);
});
it('shows contacts only as each person chooses, and lets me share or hide my own', async () => {
  peerContacts = {instagram: 'amir_test'};
  const user = await openChats();
  await user.click(screen.getByRole('button', {name: /Amir/}));
  await user.click(await screen.findByText('联系方式'));
  expect(screen.getByText('amir_test')).toBeVisible();
  expect(screen.queryByText('+60123456789')).not.toBeInTheDocument();
  const mine = screen.getByLabelText('向对方显示我的 微信号');
  expect(mine).not.toBeChecked();
  await user.click(mine);
  expect(request).toHaveBeenCalledWith('/chats/a/contact', 'POST', {channel: 'whatsapp', share: true});
  expect(await screen.findByText('对方现在可以看到你的 微信号。')).toBeVisible();
  expect(screen.getByLabelText('向对方显示我的 微信号')).toBeChecked();
  await user.click(screen.getByLabelText('向对方显示我的 微信号'));
  expect(request).toHaveBeenCalledWith('/chats/a/contact', 'POST', {channel: 'whatsapp', share: false});
  expect(await screen.findByText('已停止显示你的 微信号。')).toBeVisible();
});
it('returns to the list with an explanation when the match has ended', async () => {
  const user = await openChats();
  ended = true;
  await user.click(screen.getByRole('button', {name: /Amir/}));
  expect(await screen.findByRole('alert')).toHaveTextContent('这段对话已结束');
  expect(screen.queryByRole('log')).not.toBeInTheDocument();
  expect(await screen.findByText('还没有可以聊天的人。')).toBeVisible();
  expect(screen.getByText(/在资料卡、广场或“发现同频”里关注同学/)).toBeVisible();  // points to every place you can follow from
});
it('opens the chat straight from a mutual match, in English too', async () => {
  const user = userEvent.setup(); render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: 'Switch to English'}));
  await user.click(screen.getByRole('button', {name: 'Discover'}));
  await user.click(await screen.findByRole('button', {name: 'Message'}));
  expect(await screen.findByRole('region', {name: 'Conversation with Amir'})).toBeVisible();
  expect(screen.getByLabelText('Type a message')).toBeVisible();
  expect(screen.getByText('Contact details')).toBeVisible();
});
it('offers conversation starters from a shared interest in an empty chat, editable before sending', async () => {
  messages = [];
  request.mockImplementation(async (path, method = 'GET', data) => {
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/chats') return {items: [{peer, last_message: null, unread: 0}]};
    if (path.startsWith('/chats/a') && method === 'GET') return {peer, messages: [], peer_contacts: {}, my_shared: [], shared_interests: ['观鸟']};
    if (path === '/chats/a/messages') return {message: {id: 1, mine: true, body: (data as {body: string}).body, created_at: 1800000100}};
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
  const user = await openChats();
  await user.click(screen.getByRole('button', {name: /Amir/}));
  const starter = await screen.findByRole('button', {name: '你也喜欢观鸟？是怎么开始的？'});
  expect(screen.getByRole('button', {name: '嗨，很高兴认识你！'})).toBeVisible();
  await user.click(starter);
  expect(screen.getByLabelText('输入消息')).toHaveValue('你也喜欢观鸟？是怎么开始的？');
  expect(request).not.toHaveBeenCalledWith('/chats/a/messages', 'POST', expect.anything());  // nothing is sent until the student presses Send
  await user.click(screen.getByRole('button', {name: '发送'}));
  expect(request).toHaveBeenCalledWith('/chats/a/messages', 'POST', {body: '你也喜欢观鸟？是怎么开始的？'});
  expect(screen.queryByRole('button', {name: '嗨，很高兴认识你！'})).not.toBeInTheDocument();
});
it('invites a match to an event from the chat and opens the event from the invitation', async () => {
  const event = {id: 7, title: '周六观鸟', kind: 'meetup', place: '校园湖边', starts_at: 1900000000};
  const full = {...event, description: '', capacity: 5, going: 1, full: false, joined: false, mine: false, host: {id: 'c', nickname: 'Chen', photos: []}, tags: [], shared_tags: [], matches_going: []};
  let sent: ChatMessage[] = [{id: 1, mine: false, body: '', created_at: 1800000000, invite: true, event: null}];
  request.mockImplementation(async (path, method = 'GET', data) => {
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/chats') return {items: [{peer, last_message: sent[sent.length - 1], unread: 0}]};
    if (path.startsWith('/chats/a') && method === 'GET') return {peer, messages: sent, peer_contacts: {}, my_shared: [], shared_interests: []};
    if (path === '/chats/a/messages') {const message = {id: 2, mine: true, body: '', created_at: 1800000100, invite: true, event}; sent = [...sent, message]; return {message};}
    if (path === '/events' && method === 'GET') return {items: [full]};
    if (path === '/events/7') return {event: {...full, members: [full.host]}};
    throw new Error('Unexpected API request: ' + method + ' ' + path + ' ' + JSON.stringify(data));
  });
  const user = await openChats();
  expect(within(screen.getByRole('button', {name: /Amir/})).getByText('［活动邀请］')).toBeVisible();
  await user.click(screen.getByRole('button', {name: /Amir/}));
  const log = await screen.findByRole('log');
  expect(await within(log).findByText('这个活动已结束或取消。')).toBeVisible();  // an old invitation whose event is gone
  await user.click(screen.getByRole('button', {name: '邀请对方参加活动'}));
  const picker = await screen.findByRole('group', {name: /选一个活动邀请对方/});
  await user.click(within(picker).getByRole('button', {name: /周六观鸟/}));
  expect(request).toHaveBeenCalledWith('/chats/a/messages', 'POST', {event_id: 7});
  expect(await screen.findByText('邀请已发送。')).toBeVisible();
  expect(screen.queryByRole('group', {name: /选一个活动邀请对方/})).not.toBeInTheDocument();
  const card = within(log).getByText('你邀请对方参加活动').closest('.msg')!;
  expect(card).toHaveClass('mine');
  expect(within(card as HTMLElement).getByText('校园湖边')).toBeVisible();
  await user.click(within(card as HTMLElement).getByRole('button', {name: '查看活动'}));
  expect(await screen.findByRole('heading', {name: '周六观鸟', level: 1})).toBeVisible();  // landed on the event's page
  expect(request).toHaveBeenCalledWith('/events/7');
});
