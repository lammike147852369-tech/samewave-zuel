import {render, screen, within, fireEvent} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {CampusApi, CampusEvent, Me} from '../lib/api';

const me: Me = {user_information_exists: true, user: {id: 'me', email: 'student@example.test', campus: 'unm'}, profile: {nickname: '小林', age: 21, interests: ['桌游']}, private: {student_id: 'TEST1', whatsapp: '+60123456789', instagram: 'student_test'}, version: 1, visibility: 'published', verification: {status: 'approved', expires: 4102444800}, media: [], csrf: 'session-test'};
const amir = {id: 'a', nickname: 'Amir', photos: []}, self = {id: 'me', nickname: '小林', photos: []};
const base: CampusEvent = {id: 1, title: '周五桌游局', kind: 'boardgame', description: '新手友好', place: '图书馆一楼', starts_at: 1900000000, capacity: 4, going: 1, full: false, joined: false, mine: false, host: amir};
let events: CampusEvent[];
const request = vi.spyOn(CampusApi.prototype, 'request');
beforeEach(() => {
  events = [{...base}, {...base, id: 2, title: '满员晚餐', kind: 'meal', going: 4, full: true}];
  localStorage.clear(); request.mockReset();
  request.mockImplementation(async (path, method = 'GET', data) => {
    const d = data as Record<string, unknown>;
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/events' && method === 'GET') return {items: events};
    if (path === '/events' && method === 'POST') {const event = {...base, id: 3, ...d, going: 1, joined: true, mine: true, host: self} as CampusEvent; events = [...events, event]; return {event};}
    if (path === '/events/1/join') {events = events.map(e => e.id === 1 ? {...e, joined: d.join as boolean, going: d.join ? 2 : 1} : e); return {event: events[0]};}
    if (path === '/events/1' && method === 'GET') return {event: {...events[0], members: events[0].joined ? [amir, self] : [amir]}};
    if (path === '/events/3' && method === 'GET') return {event: {...events.find(e => e.id === 3)!, members: [self]}};
    if (path === '/events/3' && method === 'DELETE') return {cancelled: true};
    if (path.startsWith('/events/1/messages') && method === 'GET') return {messages: [{id: 1, author: amir, body: '我带卡坦岛', created_at: 1800000000, mine: false}]};
    if (path === '/events/1/messages' && method === 'POST') return {message: {id: 2, author: self, body: d.body, created_at: 1800000100, mine: true}};
    if (path.startsWith('/events/3/messages')) return {messages: []};
    if (path === '/profiles/a') return {...amir, age: 22, interests: ['桌游']};
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
async function openEvents() {
  const user = userEvent.setup(); render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: '一起出发'}));
  await screen.findByRole('heading', {name: '一起出发'});
  return user;
}

it('lists events with seats and blocks joining a full one', async () => {
  await openEvents();
  const open = await screen.findByRole('article', {name: '周五桌游局'});
  expect(within(open).getByText('1 / 4 人')).toBeVisible();
  expect(within(open).getByText('图书馆一楼')).toBeVisible();
  expect(within(open).getByText(/Amir 发起/)).toBeVisible();
  expect(within(open).getByRole('button', {name: '加入'})).toBeEnabled();
  expect(within(screen.getByRole('article', {name: '满员晚餐'})).getByRole('button', {name: '已满'})).toBeDisabled();
});
it('joins an event, opens the details, and talks in the group chat', async () => {
  const user = await openEvents();
  const card = await screen.findByRole('article', {name: '周五桌游局'});
  await user.click(within(card).getByRole('button', {name: '加入'}));
  expect(request).toHaveBeenCalledWith('/events/1/join', 'POST', {join: true});
  expect(await screen.findByText('已加入活动。')).toBeVisible();
  expect(within(card).getByText('2 / 4 人')).toBeVisible();
  await user.click(within(card).getByRole('button', {name: '详情与群聊'}));
  expect(await screen.findByRole('heading', {name: '周五桌游局', level: 1})).toBeVisible();
  expect(screen.getByText(/建议选择校园内的公共场所见面/)).toBeVisible();
  expect(within(screen.getByRole('article', {name: '周五桌游局'})).getByRole('button', {name: /Amir/})).toHaveTextContent('发起人');
  const log = await screen.findByRole('log');
  expect(await within(log).findByText('我带卡坦岛')).toBeVisible();
  expect(screen.queryByLabelText('添加一张图片')).not.toBeInTheDocument();  // pictures are for the campus room only
  expect(within(log).queryByRole('button', {name: '举报'})).not.toBeInTheDocument();
  await user.type(screen.getByLabelText('在活动群聊发言'), '我带零食');
  await user.click(screen.getByRole('button', {name: '发送'}));
  expect(request).toHaveBeenCalledWith('/events/1/messages', 'POST', {body: '我带零食'});
  expect(await within(log).findByText('我带零食')).toBeVisible();
  await user.click(screen.getByRole('button', {name: '退出'}));
  expect(request).toHaveBeenCalledWith('/events/1/join', 'POST', {join: false});
  expect(await screen.findByText('加入活动后可以看到群聊。')).toBeVisible();
  expect(screen.queryByRole('log')).not.toBeInTheDocument();
  await user.click(screen.getByRole('button', {name: '← 返回活动列表'}));
  expect(await screen.findByRole('article', {name: '满员晚餐'})).toBeVisible();
});
it('hosts a new event and can cancel it', async () => {
  const user = await openEvents();
  await user.click(screen.getByRole('button', {name: '发起活动'}));
  await user.type(screen.getByLabelText('活动标题'), '周日羽毛球');
  await user.selectOptions(screen.getByLabelText('类型'), 'sport');
  await user.clear(screen.getByLabelText('人数上限（含你）')); await user.type(screen.getByLabelText('人数上限（含你）'), '6');
  fireEvent.change(screen.getByLabelText('时间'), {target: {value: '2030-03-17T16:30'}});
  await user.type(screen.getByLabelText('地点'), '体育馆');
  await user.click(within(screen.getByRole('group', {name: /添加兴趣标签/})).getByRole('button', {name: '桌游'}));
  await user.click(screen.getByRole('button', {name: '发布活动'}));
  expect(request).toHaveBeenCalledWith('/events', 'POST', {title: '周日羽毛球', kind: 'sport', place: '体育馆', description: '', starts_at: Math.floor(new Date('2030-03-17T16:30').getTime() / 1000), capacity: 6, tags: ['桌游']});
  expect(await screen.findByText('活动已发布。')).toBeVisible();
  const mine = screen.getByRole('article', {name: '周日羽毛球'});
  expect(within(mine).getByText('我发起的')).toBeVisible();
  expect(within(mine).queryByRole('button', {name: '加入'})).not.toBeInTheDocument();
  await user.click(within(mine).getByRole('button', {name: '详情与群聊'}));
  await user.click(await screen.findByRole('button', {name: '取消活动'}));
  expect(request).toHaveBeenCalledWith('/events/3', 'DELETE', {});
  expect(await screen.findByText('活动已取消。')).toBeVisible();
  expect(screen.queryByRole('article', {name: '周日羽毛球'})).not.toBeInTheDocument();
});
it('shows the Events page in English', async () => {
  const user = await openEvents();
  await user.click(screen.getByRole('button', {name: 'Switch to English'}));
  const card = screen.getByRole('article', {name: '周五桌游局'});
  expect(within(card).getByText(/Board games · hosted by Amir/)).toBeVisible();
  expect(within(card).getByRole('button', {name: 'Join'})).toBeVisible();
  expect(screen.getByRole('button', {name: 'Host an event'})).toBeVisible();
});
it('explains why an event may suit me: a shared interest, or someone I matched with is going', async () => {
  events = [{...base, tags: ['桌游', '卡坦岛'], shared_tags: ['桌游'], matches_going: [{id: 'm', nickname: 'Mei', photos: []}]}, {...base, id: 2, title: '普通活动', tags: [], shared_tags: [], matches_going: []}];
  await openEvents();
  const card = await screen.findByRole('article', {name: '周五桌游局'});
  expect(within(card).getByText('和你的兴趣相同：桌游')).toBeVisible();
  expect(within(card).getByText('和你互相关注的人也会去：Mei')).toBeVisible();
  expect(within(card).getByText('卡坦岛')).not.toHaveClass('rare');
  const plain = screen.getByRole('article', {name: '普通活动'});
  expect(within(plain).queryByText(/和你的兴趣相同/)).not.toBeInTheDocument();
  expect(within(plain).queryByText(/和你互相关注的人也会去/)).not.toBeInTheDocument();
});
