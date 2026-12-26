// Follow (2026-12-11): replaces "like", works from any profile, stays private until mutual,
// and a mutual follow opens a private chat.
import {render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {CampusApi, Me, PublicProfile} from '../lib/api';

const me: Me = {user_information_exists: true, user: {id: 'me', email: 'student@example.test', campus: 'unm'}, profile: {nickname: '小林', age: 21, interests: ['观鸟']}, private: {}, version: 1, visibility: 'published', verification: {status: 'approved', expires: 4102444800}, media: [], csrf: 'session-test'};
let following: boolean, followsBack: boolean;
const mei = (): PublicProfile => ({id: 'm', nickname: 'Mei', age: 22, interests: ['绘画'], photos: [], following, mutual: following && followsBack});
const post = {id: 1, author: {id: 'm', nickname: 'Mei', photo: null}, body: '周末去写生', tags: [], created_at: 1800000000, likes: 0, liked: false, comments: 0, mine: false};
const request = vi.spyOn(CampusApi.prototype, 'request');
beforeEach(() => {
  following = false; followsBack = false;
  localStorage.clear(); request.mockReset();
  request.mockImplementation(async (path, method = 'GET', data) => {
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/matches/suggestions' || path === '/matches') return {items: []};
    if (path === '/profiles') return {items: [mei()], next_cursor: null};
    if (path === '/profiles/m') return mei();
    if (path === '/square/posts') return {items: [post], next_before: null};
    if (path === '/likes' && method === 'POST') {expect(data).toEqual({target_id: 'm'}); following = true; return {liked: true, matched: followsBack};}
    if (path === '/likes/m' && method === 'DELETE') {following = false; return {liked: false, matched: false};}
    if (path === '/chats') return {items: following && followsBack ? [{peer: {id: 'm', nickname: 'Mei', photo: null}, last_message: null, unread: 0}] : []};
    if (path.startsWith('/chats/m')) return {peer: {id: 'm', nickname: 'Mei', photo: null}, messages: [], peer_contacts: {}, my_shared: [], shared_interests: []};
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
async function start() {
  const user = userEvent.setup(); render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  return user;
}

it('follows the author of a Square post from their profile, and unfollows again', async () => {
  const user = await start();
  await user.click(screen.getByRole('button', {name: '校园广场'}));
  await user.click(await screen.findByRole('button', {name: '查看 Mei 的资料'}));
  const dialog = await screen.findByRole('dialog');
  await user.click(within(dialog).getByRole('button', {name: '关注 +'}));
  expect(await screen.findByText('已关注。对方也关注你时，你们就能私聊。')).toBeVisible();
  const undo = within(dialog).getByRole('button', {name: /已关注/});
  expect(undo).toHaveAttribute('aria-pressed', 'true');
  expect(within(dialog).queryByRole('button', {name: '发消息'})).toBeNull();  // not mutual yet: no chat
  await user.click(undo);
  expect(await screen.findByText('已取消关注。')).toBeVisible();
  expect(request).toHaveBeenCalledWith('/likes/m', 'DELETE', {});
});

it('a mutual follow from the Everyone list announces it and opens a private chat', async () => {
  followsBack = true;
  const user = await start();
  await user.click(screen.getByRole('button', {name: '发现同频'}));
  await user.click(await screen.findByRole('tab', {name: '全部同学'}));
  const card = (await screen.findByRole('heading', {name: /Mei/})).closest('article')!;
  await user.click(within(card).getByRole('button', {name: '关注 +'}));
  expect(await screen.findByText('你和 Mei 互相关注了！现在可以私聊。')).toBeVisible();
  await user.click(within(card).getByRole('button', {name: '发消息'}));
  expect(await screen.findByLabelText('输入消息')).toBeVisible();  // the private chat with Mei is open
  expect(request).toHaveBeenCalledWith('/chats');
});
