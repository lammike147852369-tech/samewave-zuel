import {render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {ApiError, CampusApi, Me, Suggestion} from '../lib/api';

const baseMe: Me = {user_information_exists: true, user: {id: 'me', email: 'student@example.test', campus: 'unm'}, profile: {nickname: '小林', age: 21, interests: ['观鸟', '咖啡']}, private: {student_id: 'TEST1', whatsapp: '+60123456789', instagram: 'student_test'}, version: 1, visibility: 'published', verification: {status: 'approved', expires: 4102444800}, media: [], csrf: 'session-test'};
const person = (id: string, nickname: string, shared: string[], rare: string[] = []): Suggestion => ({id, nickname, age: 22, interests: shared, photos: [], shared_interests: shared, rare_shared_interests: rare, liked: false});
let me: Me = baseMe;
let suggestions: Suggestion[], matches: Suggestion[], eligible: boolean, likesBack: boolean;
const request = vi.spyOn(CampusApi.prototype, 'request');
beforeEach(() => {
  suggestions = [person('a', 'Amir', ['观鸟', '咖啡'], ['观鸟']), person('b', 'Sofia', [])]; matches = []; eligible = true; likesBack = false;
  me = baseMe; localStorage.clear(); request.mockReset();
  request.mockImplementation(async (path, method = 'GET', data) => {
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/matches/suggestions') {if (!eligible) throw new ApiError('请先完成在校核验。', 403); return {items: suggestions, method: 'shared-interest-rules', ai: false};}
    if (path === '/matches') return {items: matches};
    if (path === '/profiles') return {items: [], next_cursor: null};
    if (path === '/likes' && method === 'POST') {
      const id = (data as {target_id: string}).target_id; const target = suggestions.find(p => p.id === id)!;
      if (likesBack) {suggestions = suggestions.filter(p => p.id !== id); matches = [target];} else suggestions = suggestions.map(p => p.id === id ? {...p, liked: true} : p);
      return {liked: true, matched: likesBack};
    }
    if (path === '/likes/a' && method === 'DELETE') {suggestions = suggestions.map(p => p.id === 'a' ? {...p, liked: false} : p); return {liked: false, matched: false};}
    if (path === '/profiles/a') return person('a', 'Amir', ['观鸟', '咖啡']);
    if (path === '/blocks') {suggestions = suggestions.filter(p => p.id !== 'a'); return {blocked: true};}
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
async function openMatch() {
  const user = userEvent.setup(); render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: '发现同频'}));  // matching is Discover's first sub-tab
  await screen.findByText('为你推荐');
  return user;
}
const card = (name: string) => screen.getByRole('heading', {name: new RegExp(name)}).closest('article')!;

it('shows why each person is suggested and says plainly that no AI is used', async () => {
  await openMatch();
  expect(screen.getByText(/这是规则排序，没有使用 AI/)).toBeVisible();
  expect(within(card('Amir')).getByText('你们都喜欢：')).toBeVisible();
  expect(within(card('Amir')).getByText('小众同频')).toBeVisible();
  expect(card('Amir').querySelector('.match-reason .tag.rare')).toHaveTextContent('观鸟');
  expect(within(card('Sofia')).getByText(/还没有相同的兴趣/)).toBeVisible();
  expect(screen.queryByText('互相关注')).not.toBeInTheDocument();
  expect(screen.getByText(/你的关注是私密的/)).toBeVisible();
});
it('sends a like, shows it as pending, and lets the student undo it', async () => {
  const user = await openMatch();
  await user.click(within(card('Amir')).getByRole('button', {name: '关注 +'}));
  expect(await screen.findByText(/对方也关注你时，你们就能私聊/)).toBeVisible();
  expect(request).toHaveBeenCalledWith('/likes', 'POST', {target_id: 'a'});
  const undo = within(card('Amir')).getByRole('button', {name: /已关注/});
  expect(undo).toHaveAttribute('aria-pressed', 'true');
  await user.click(undo);
  expect(await screen.findByText('已取消关注。')).toBeVisible();
  expect(request).toHaveBeenCalledWith('/likes/a', 'DELETE', {});
  expect(within(card('Amir')).getByRole('button', {name: '关注 +'})).toBeVisible();
});
it('announces a mutual match and moves the person to the matches list without sharing contacts', async () => {
  likesBack = true; const user = await openMatch();
  await user.click(within(card('Amir')).getByRole('button', {name: '关注 +'}));
  expect(await screen.findByText('你和 Amir 互相关注了！现在可以私聊。')).toBeVisible();
  const mutual = screen.getByRole('region', {name: '互相关注'});
  expect(within(mutual).getByRole('heading', {name: /Amir/})).toBeVisible();
  expect(within(mutual).getByText(/联系方式不会自动共享/)).toBeVisible();
  expect(within(mutual).getByRole('button', {name: '发消息'})).toBeVisible();
  expect(within(mutual).queryByRole('button', {name: /关注/})).not.toBeInTheDocument();
  expect(within(screen.getByRole('region', {name: '为你推荐'})).queryByText('Amir')).not.toBeInTheDocument();
});
it('shows the server reason when the student looks approved here but is not verified yet', async () => {
  eligible = false; const user = userEvent.setup(); render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: '发现同频'}));  // the page opens at once and loads in the background
  expect(await screen.findByRole('alert')).toHaveTextContent('请先完成在校核验');
});
it('keeps a pending student on the waiting page when they open another tab', async () => {
  me = {...me, verification: {status: 'pending', expires: null}};
  const user = userEvent.setup(); render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('heading', {name: '已登录，正在等待审核'});
  await user.click(screen.getByRole('button', {name: '发现同频'}));
  expect(screen.getByRole('status')).toHaveTextContent('审核通过后才能使用这个功能');
  expect(screen.getByRole('heading', {name: '已登录，正在等待审核'})).toBeVisible();
  expect(request).not.toHaveBeenCalledWith('/matches/suggestions');
});
it('blocks from the match page, refreshes suggestions, and works in English', async () => {
  const user = await openMatch();
  await user.click(screen.getByRole('button', {name: 'Switch to English'}));
  expect(screen.getByText(/no AI is used/)).toBeVisible();
  expect(within(card('Amir')).getByText('rare match')).toBeVisible();
  await user.click(within(card('Amir')).getByRole('button', {name: 'View profile ↗'}));
  await user.click(await screen.findByRole('button', {name: 'Block'}));
  expect(await screen.findByText(/Blocked/)).toBeVisible();
  expect(screen.queryByRole('heading', {name: /Amir/})).not.toBeInTheDocument();
  expect(screen.getByText('Suggested for you')).toBeVisible();
});
it('draws suggested classmates on an orbit, closer when they share more, and opens a profile from it', async () => {
  suggestions = [person('a', 'Amir', ['观鸟', '咖啡']), person('c', 'Mei', ['咖啡']), person('b', 'Sofia', [])];
  const user = await openMatch();
  const orbit = screen.getByRole('group', {name: '推荐同学的兴趣轨道'});
  const amir = within(orbit).getByRole('button', {name: 'Amir，2 个共同兴趣'});
  const mei = within(orbit).getByRole('button', {name: 'Mei，1 个共同兴趣'});
  const sofia = within(orbit).getByRole('button', {name: 'Sofia，0 个共同兴趣'});
  const distance = (el: HTMLElement) => Math.hypot(parseFloat(el.style.left) - 50, parseFloat(el.style.top) - 50);
  expect(distance(amir)).toBeLessThan(distance(mei));
  expect(distance(mei)).toBeLessThan(distance(sofia));
  expect(amir.querySelector('.bubble')).toHaveClass('same'); expect(sofia.querySelector('.bubble')).not.toHaveClass('same');
  expect(screen.getByText(/离你越近，共同兴趣越多/)).toBeVisible();
  await user.click(amir);
  expect(await screen.findByRole('dialog', {name: '查看资料'})).toBeVisible();
  expect(request).toHaveBeenCalledWith('/profiles/a');
});

it('lives inside Discover as its first sub-tab, next to Everyone and Nearby (2026-12-11)', async () => {
  const user = await openMatch();
  expect(screen.queryByRole('button', {name: '兴趣匹配'})).toBeNull();  // no separate Match tab any more
  const tabs = screen.getAllByRole('tab').map(tab => tab.textContent);
  expect(tabs).toEqual(['同频推荐', '全部同学', '附近']);
  expect(screen.getByRole('tab', {name: '同频推荐'})).toHaveAttribute('aria-selected', 'true');
  await user.click(screen.getByRole('tab', {name: '全部同学'}));
  expect(screen.getByLabelText('搜索已加载资料的昵称或兴趣')).toBeVisible();
  expect(screen.queryByText('为你推荐')).toBeNull();
  await user.click(screen.getByRole('tab', {name: '同频推荐'}));
  await user.click(within(card('Amir')).getByRole('button', {name: '关注 +'}));
  expect(await screen.findByText('已关注。对方也关注你时，你们就能私聊。')).toBeVisible();
  expect(screen.getByRole('tab', {name: '同频推荐'})).toHaveAttribute('aria-selected', 'true');  // a like keeps you where you are
});
