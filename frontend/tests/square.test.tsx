import {act, render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {ApiError, CampusApi, Me, RoomLine, SquareComment, SquarePost} from '../lib/api';

const me: Me = {user_information_exists: true, user: {id: 'me', email: 'student@example.test', campus: 'unm'}, profile: {nickname: '小林', age: 21, interests: ['观鸟', '咖啡', '桌游', '徒步']}, private: {student_id: 'TEST1', whatsapp: '+60123456789', instagram: 'student_test'}, version: 1, visibility: 'published', verification: {status: 'approved', expires: 4102444800}, media: [], csrf: 'session-test'};
const amir = {id: 'a', nickname: 'Amir', photos: []}, self = {id: 'me', nickname: '小林', photos: []};
let posts: SquarePost[], comments: SquareComment[], room: RoomLine[], eligible: boolean;
const request = vi.spyOn(CampusApi.prototype, 'request');
beforeEach(() => {
  posts = [{id: 2, author: amir, body: '周五图书馆门口桌游', tags: ['桌游'], created_at: 1800000000, likes: 1, liked: false, comments: 1, mine: false}];
  comments = [{id: 1, author: self, body: '我来', created_at: 1800000100, mine: true}];
  room = [{id: 1, author: amir, body: '有人去食堂吗', created_at: 1800000000, mine: false}]; eligible = true;
  localStorage.clear(); request.mockReset();
  request.mockImplementation(async (path, method = 'GET', data) => {
    const d = data as Record<string, unknown>;
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/square/posts' && method === 'GET') {if (!eligible) throw new ApiError('请先完成在校核验。', 403); return {items: posts, next_before: null};}
    if (path === '/square/posts' && method === 'POST') {const post = {id: 3, author: self, body: d.body as string, tags: d.tags as string[], created_at: 1800000200, likes: 0, liked: false, comments: 0, mine: true}; posts = [post, ...posts]; return {post};}
    if (path === '/square/posts/2/like') return {liked: d.like, likes: d.like ? 2 : 1};
    if (path === '/square/posts/2/comments' && method === 'GET') return {items: comments};
    if (path === '/square/posts/2/comments' && method === 'POST') return {comment: {id: 2, author: self, body: d.body, created_at: 1800000300, mine: true}};
    if (path === '/square/comments/1' && method === 'DELETE') return {deleted: true};
    if (path === '/square/posts/3' && method === 'DELETE') return {deleted: true};
    if (path === '/square/posts/2/report') return {reported: true};
    if (path.startsWith('/square/room') && method === 'GET') {const after = Number(new URLSearchParams(path.split('?')[1] || '').get('after') || 0); return {messages: room.filter(m => m.id > after)};}
    if (path === '/square/room' && method === 'POST') {const message = {id: room.length + 1, author: self, body: d.body as string, created_at: 1800000400, mine: true}; room = [...room, message]; return {message};}
    if (path === '/profiles/a') return {...amir, age: 22, interests: ['桌游']};
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
afterEach(() => vi.useRealTimers());
async function openSquare(user = userEvent.setup()) {
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: '校园广场'}));
  await screen.findByRole('heading', {name: '校园广场'});
  return user;
}

it('shows the feed and publishes a post with up to three of my interest tags', async () => {
  const user = await openSquare();
  const post = await screen.findByRole('article', {name: 'Amir 的动态'});
  expect(within(post).getByText('周五图书馆门口桌游')).toBeVisible();
  expect(screen.getByRole('button', {name: '发布'})).toBeDisabled();
  await user.type(screen.getByLabelText('发一条动态'), '  周末去看翠鸟 ');
  const tags = within(screen.getByRole('group', {name: '添加兴趣标签（最多 3 个）'}));
  for (const tag of ['观鸟', '咖啡', '桌游']) await user.click(tags.getByRole('button', {name: tag}));
  expect(tags.getByRole('button', {name: '徒步'})).toBeDisabled();
  await user.click(screen.getByRole('button', {name: '发布'}));
  expect(request).toHaveBeenCalledWith('/square/posts', 'POST', {body: '周末去看翠鸟', tags: ['观鸟', '咖啡', '桌游']});
  expect(await screen.findByText('已发布到广场。')).toBeVisible();
  const mine = screen.getByRole('article', {name: '小林 的动态'});
  expect(within(mine).getByRole('button', {name: '删除'})).toBeVisible();
  expect(within(mine).queryByRole('button', {name: '举报'})).not.toBeInTheDocument();
  expect(screen.getByLabelText('发一条动态')).toHaveValue('');
  await user.click(within(mine).getByRole('button', {name: '删除'}));
  expect(request).toHaveBeenCalledWith('/square/posts/3', 'DELETE', {});
  expect(screen.queryByRole('article', {name: '小林 的动态'})).not.toBeInTheDocument();
});
it('likes a post, and reads, adds and deletes comments', async () => {
  const user = await openSquare();
  const post = await screen.findByRole('article', {name: 'Amir 的动态'});
  await user.click(within(post).getByRole('button', {name: /♡ 1/}));
  expect(request).toHaveBeenCalledWith('/square/posts/2/like', 'POST', {like: true});
  expect(await within(post).findByRole('button', {name: /♥ 2/})).toHaveAttribute('aria-pressed', 'true');
  await user.click(within(post).getByRole('button', {name: '评论 1'}));
  expect(await within(post).findByText('我来')).toBeVisible();
  await user.type(within(post).getByLabelText('写评论'), '我也去');
  await user.click(within(post).getByRole('button', {name: '发送'}));
  expect(request).toHaveBeenCalledWith('/square/posts/2/comments', 'POST', {body: '我也去'});
  expect(await within(post).findByText('我也去')).toBeVisible();
  expect(within(post).getByRole('button', {name: '评论 2'})).toBeVisible();
  await user.click(within(post).getAllByRole('button', {name: '删除'})[0]);
  expect(request).toHaveBeenCalledWith('/square/comments/1', 'DELETE', {});
  expect(within(post).queryByText('我来')).not.toBeInTheDocument();
  expect(within(post).getByRole('button', {name: '评论 1'})).toBeVisible();
});
it('reports a post and opens the author profile from the feed', async () => {
  const user = await openSquare();
  const post = await screen.findByRole('article', {name: 'Amir 的动态'});
  await user.click(within(post).getByRole('button', {name: '举报'}));
  await user.selectOptions(within(post).getByLabelText('举报原因'), 'inappropriate_content');
  await user.type(within(post).getByLabelText('补充说明'), '请处理');
  await user.click(within(post).getByRole('button', {name: '提交举报'}));
  expect(request).toHaveBeenCalledWith('/square/posts/2/report', 'POST', {category: 'inappropriate_content', details: '请处理'});
  expect(await screen.findByText('举报已提交，等待处理。')).toBeVisible();
  await user.click(within(post).getByRole('button', {name: '查看 Amir 的资料'}));
  expect(await screen.findByRole('dialog', {name: '查看资料'})).toBeVisible();
});
it('shows the server reason when the student is not verified, and an empty state', async () => {
  eligible = false; await openSquare();
  expect(await screen.findByRole('alert')).toHaveTextContent('请先完成在校核验');
  expect(screen.queryByRole('article')).not.toBeInTheDocument();
});
it('talks in the live room, picks up new lines in order, and works in English', async () => {
  vi.useFakeTimers({shouldAdvanceTime: true});
  const user = await openSquare(userEvent.setup({advanceTimers: vi.advanceTimersByTime}));
  await user.click(screen.getByRole('tab', {name: '聊天室'}));
  const log = await screen.findByRole('log', {name: '聊天室消息'});
  expect(await within(log).findByText('有人去食堂吗')).toBeVisible();
  expect(within(log).getByRole('button', {name: 'Amir'})).toBeVisible();
  room = [...room, {id: 2, author: amir, body: '十二点', created_at: 1800000350, mine: false}];
  await user.type(screen.getByLabelText('在聊天室发言'), '我去');
  await user.click(screen.getByRole('button', {name: '发送'}));
  expect(request).toHaveBeenCalledWith('/square/room', 'POST', {body: '我去'});
  await act(async () => {await vi.advanceTimersByTimeAsync(5100);});
  expect(Array.from(log.querySelectorAll('.msg-body')).map(el => el.textContent)).toEqual(['有人去食堂吗', '十二点', '我去']);
  await user.click(screen.getByRole('button', {name: 'Switch to English'}));
  expect(screen.getByRole('tab', {name: 'Live room'})).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByLabelText('Say something in the live room')).toBeVisible();
});
