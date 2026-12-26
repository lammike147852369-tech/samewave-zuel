import {fireEvent, render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {CampusApi, Me, RoomLine, SquarePost} from '../lib/api';
import {fitWithin, MAX_UPLOAD_BYTES, pictureUrl} from '../lib/pictures';

const me: Me = {user_information_exists: true, user: {id: 'me', email: 'student@example.test', campus: 'unm'}, profile: {nickname: '小林', age: 21, interests: ['摄影']}, private: {student_id: 'TEST1', whatsapp: '+60123456789', instagram: 'student_test'}, version: 1, visibility: 'published', verification: {status: 'approved', expires: 4102444800}, media: [], csrf: 'session-test'};
const amir = {id: 'a', nickname: 'Amir', photos: []}, self = {id: 'me', nickname: '小林', photos: []};
const pic = (n: number) => ({id: `0000000${n}-0000-4000-8000-000000000000`, width: 1600, height: 1200});
let posts: SquarePost[], room: RoomLine[], uploads: number;
const request = vi.spyOn(CampusApi.prototype, 'request');
const photo = (name: string, bytes = 1000) => new File([new Uint8Array(bytes)], name, {type: 'image/jpeg'});

beforeEach(() => {
  uploads = 0;
  posts = [{id: 2, author: amir, body: '晚霞', tags: [], created_at: 1800000000, likes: 0, liked: false, comments: 0, mine: false, pictures: [pic(1), pic(2)]}];
  room = [{id: 1, author: amir, body: '', created_at: 1800000000, mine: false, picture: pic(3)}];
  localStorage.clear(); request.mockReset();
  vi.stubGlobal('URL', Object.assign(URL, {createObjectURL: vi.fn(() => 'blob:preview'), revokeObjectURL: vi.fn()}));
  request.mockImplementation(async (path, method = 'GET', data) => {
    const d = data as Record<string, unknown>;
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/square/pictures' && method === 'POST') {expect(data).toBeInstanceOf(Blob); uploads += 1; return {picture: pic(4 + uploads)};}
    if (path === '/square/posts' && method === 'GET') return {items: posts, next_before: null};
    if (path === '/square/posts' && method === 'POST') {
      const ids = (d.pictures as string[] | undefined) || [];
      const post = {id: 3, author: self, body: d.body as string, tags: [], created_at: 1800000200, likes: 0, liked: false, comments: 0, mine: true, pictures: ids.map(id => ({id, width: 1600, height: 1200}))};
      posts = [post, ...posts]; return {post};
    }
    if (path.startsWith('/square/room') && method === 'GET') {const after = Number(new URLSearchParams(path.split('?')[1] || '').get('after') || 0); return {messages: room.filter(m => m.id > after)};}
    if (path === '/square/room' && method === 'POST') {const message = {id: room.length + 1, author: self, body: d.body as string, created_at: 1800000400, mine: true, picture: d.picture ? {id: d.picture as string, width: 800, height: 600} : null}; room = [...room, message]; return {message};}
    if (path === '/square/room/1/report') return {reported: true};
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
afterEach(() => vi.unstubAllGlobals());

async function openSquare() {
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: '校园广场'}));
  await screen.findByRole('heading', {name: '校园广场'});
  return user;
}

it('fits pictures inside 2048 px without enlarging and builds private picture addresses', () => {
  expect(fitWithin(4000, 3000, 2048)).toEqual([2048, 1536]);
  expect(fitWithin(1000, 3000, 2048)).toEqual([683, 2048]);
  expect(fitWithin(800, 600, 2048)).toEqual([800, 600]);
  expect(pictureUrl('abc', 'full')).toBe('/api/v1/square/pictures/abc?size=full');
  expect(MAX_UPLOAD_BYTES).toBe(8 * 1024 * 1024);
});

it('shows thumbnails in the feed and the full picture when tapped', async () => {
  const user = await openSquare();
  const post = await screen.findByRole('article', {name: 'Amir 的动态'});
  const grid = within(post).getByRole('group', {name: '动态图片'});
  const thumbs = within(grid).getAllByRole('button');
  expect(thumbs).toHaveLength(2);
  expect(thumbs[0].querySelector('img')).toHaveAttribute('src', pictureUrl(pic(1).id, 'thumb'));
  await user.click(thumbs[1]);
  const viewer = screen.getByRole('dialog', {name: '查看大图'});
  expect(viewer.querySelector('img')).toHaveAttribute('src', pictureUrl(pic(2).id, 'full'));
  await user.keyboard('{Escape}');
  expect(screen.queryByRole('dialog', {name: '查看大图'})).not.toBeInTheDocument();
});

it('posts up to 4 pictures from the album or camera, even without text', async () => {
  const user = await openSquare();
  const picker = screen.getByLabelText('添加图片（最多 4 张）') as HTMLInputElement;
  expect(picker).toHaveAttribute('accept', 'image/*');  // phones offer both the album and the camera
  expect(picker.multiple).toBe(true);
  await user.upload(picker, [1, 2, 3, 4, 5].map(n => photo(`p${n}.jpg`)));
  expect(screen.getByRole('list', {name: '已选 4 / 4 张图片'}).querySelectorAll('li')).toHaveLength(4);  // the fifth is not taken
  expect(picker).toBeDisabled();
  await user.click(screen.getByRole('button', {name: '移除第 4 张图片'}));
  expect(screen.getByRole('list', {name: '已选 3 / 4 张图片'})).toBeVisible();
  await user.click(screen.getByRole('button', {name: '发布'}));  // no text: pictures alone are enough
  expect(await screen.findByText('已发布到广场。')).toBeVisible();
  expect(uploads).toBe(3);
  expect(request).toHaveBeenCalledWith('/square/posts', 'POST', {body: '', tags: [], pictures: [pic(5).id, pic(6).id, pic(7).id]});
  const mine = screen.getByRole('article', {name: '小林 的动态'});
  expect(within(mine).getAllByRole('button', {name: /查看第/})).toHaveLength(3);  // shown at once, no review wait
});

it('refuses a picture over 8 MB before uploading it', async () => {
  const user = await openSquare();
  await user.upload(screen.getByLabelText('添加图片（最多 4 张）'), photo('huge.jpg', MAX_UPLOAD_BYTES + 1));
  await user.click(screen.getByRole('button', {name: '发布'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('图片不能超过 8 MB。');
  expect(uploads).toBe(0);
});

it('sends one picture in the campus room, and every message there can be reported', async () => {
  const user = await openSquare();
  await user.click(screen.getByRole('tab', {name: '聊天室'}));
  const log = await screen.findByRole('log', {name: '聊天室消息'});
  expect(await within(log).findByRole('group', {name: '消息图片'})).toBeVisible();
  const picker = screen.getByLabelText('添加一张图片') as HTMLInputElement;
  expect(picker.multiple).toBe(false);
  await user.upload(picker, photo('room.jpg'));
  await user.click(screen.getByRole('button', {name: '发送'}));
  await vi.waitFor(() => expect(request).toHaveBeenCalledWith('/square/room', 'POST', {body: '', picture: pic(5).id}));
  await user.click(within(log).getByRole('button', {name: '举报'}));
  const form = screen.getByRole('form', {name: '举报这条消息'});
  fireEvent.change(within(form).getByLabelText('举报原因'), {target: {value: 'inappropriate_content'}});
  await user.click(within(form).getByRole('button', {name: '提交举报'}));
  expect(request).toHaveBeenCalledWith('/square/room/1/report', 'POST', {category: 'inappropriate_content', details: ''});
  expect(await screen.findByText('已举报，负责人会尽快查看。')).toBeVisible();
  expect(within(log).getAllByRole('button', {name: '举报'})).toHaveLength(1);  // not on my own message
});
