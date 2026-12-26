import {render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {ApiError, CampusApi, Me, NearbyPerson} from '../lib/api';
import {UPDATE_EVERY_MS} from '../features/nearby/NearbyView';

const me: Me = {user_information_exists: true, user: {id: 'me', email: 'student@example.test', campus: 'unm'}, profile: {nickname: '小林', age: 21, interests: ['观鸟']}, private: {student_id: 'TEST1', whatsapp: '+60123456789', instagram: 'student_test'}, version: 1, visibility: 'published', verification: {status: 'approved', expires: 4102444800}, media: [], csrf: 'session-test'};
const amir: NearbyPerson = {id: 'a', nickname: 'Amir', age: 22, interests: ['观鸟'], photos: [], distance: 'within_500m', shared_interests: ['观鸟'], liked: false};
const sofia: NearbyPerson = {id: 's', nickname: 'Sofia', age: 20, interests: ['阅读'], photos: [], distance: 'within_2km', shared_interests: [], liked: false};
let enabled: boolean, outside: boolean, tooSoon: boolean;
const request = vi.spyOn(CampusApi.prototype, 'request');
const getCurrentPosition = vi.fn();
const watchPosition = vi.fn();
const state = () => ({status: {enabled, expires_at: enabled ? 1900000000 : null}, items: enabled ? [amir, sofia] : []});
beforeEach(() => {
  enabled = false; outside = false; tooSoon = false; localStorage.clear(); request.mockReset(); getCurrentPosition.mockReset();
  getCurrentPosition.mockImplementation(success => success({coords: {latitude: 2.9451, longitude: 101.8742, accuracy: 25}}));
  vi.stubGlobal('navigator', {...navigator, geolocation: {getCurrentPosition, watchPosition}});
  request.mockImplementation(async (path, method = 'GET') => {
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/profiles') return {items: [], next_cursor: null};
    if (path === '/matches/suggestions') return {items: []};  // Discover opens on For you first
    if (path === '/matches') return {items: []};
    if (path === '/nearby') return state();
    if (path === '/nearby/presence' && method === 'POST') {if (tooSoon) throw new ApiError('请求太频繁，请稍后再试。', 429); if (outside) return {status: {enabled: false, expires_at: null}, items: [], outside_campus: true}; enabled = true; return state();}
    if (path === '/nearby/presence' && method === 'DELETE') {enabled = false; return state();}
    if (path === '/likes') return {liked: true, matched: false};
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
afterEach(() => vi.unstubAllGlobals());
async function openNearby() {
  const user = userEvent.setup(); render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: '发现同频'}));
  await user.click(await screen.findByRole('tab', {name: '附近'}));
  return user;
}

it('is off by default, explains the privacy rules, and does not ask for location until the student turns it on', async () => {
  await openNearby();
  const intro = await screen.findByRole('region', {name: '附近的同学'});
  expect(within(intro).getByText(/不保存精确位置/)).toBeVisible();
  expect(within(intro).getByText(/默认关闭/)).toBeVisible();
  expect(within(intro).getByText(/500 米内 \/ 1 公里内 \/ 2 公里内/)).toBeVisible();
  expect(within(intro).getByText(/最多每 5 分钟一次/)).toBeVisible();
  expect(getCurrentPosition).not.toHaveBeenCalled();
  expect(request).not.toHaveBeenCalledWith('/nearby/presence', 'POST', expect.anything());
});
it('turns on after one position fix and lists classmates by rough range only', async () => {
  const user = await openNearby();
  await user.click(await screen.findByRole('button', {name: '开启附近'}));
  expect(request).toHaveBeenCalledWith('/nearby/presence', 'POST', {lat: 2.9451, lng: 101.8742, accuracy: 25});
  expect(await screen.findByText('已开启附近。')).toBeVisible();
  const card = screen.getByRole('heading', {name: /Amir/}).closest('article')!;
  expect(within(card).getByText('500 米内')).toBeVisible();
  expect(within(card).getByText('你们都喜欢：')).toBeVisible();
  expect(within(screen.getByRole('heading', {name: /Sofia/}).closest('article')!).getByText('2 公里内')).toBeVisible();
  expect(document.body.textContent).not.toMatch(/2\.9451|101\.8742/);  // coordinates are never displayed
  await user.click(within(card).getByRole('button', {name: '关注 +'}));
  expect(request).toHaveBeenCalledWith('/likes', 'POST', {target_id: 'a'});
  expect(await within(card).findByRole('button', {name: /已关注/})).toBeVisible();
  await user.click(screen.getByRole('button', {name: '关闭'}));
  expect(request).toHaveBeenCalledWith('/nearby/presence', 'DELETE', {});
  expect(await screen.findByText('已关闭附近，你的位置已删除。')).toBeVisible();
  expect(screen.queryByRole('heading', {name: /Amir/})).not.toBeInTheDocument();
});
it('explains clearly when location is denied or the student is off campus', async () => {
  getCurrentPosition.mockImplementation((_ok, fail) => fail({code: 1}));
  const user = await openNearby();
  await user.click(await screen.findByRole('button', {name: '开启附近'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('浏览器没有获得定位权限');
  expect(request).not.toHaveBeenCalledWith('/nearby/presence', 'POST', expect.anything());
  getCurrentPosition.mockImplementation(success => success({coords: {latitude: 3.139, longitude: 101.686, accuracy: 20}}));
  outside = true;
  await user.click(screen.getByRole('button', {name: '开启附近'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('只在校园范围内可用');
  expect(screen.getByRole('button', {name: '开启附近'})).toBeVisible();
});
it('works in English', async () => {
  const user = await openNearby();
  await user.click(screen.getByRole('button', {name: 'Switch to English'}));
  await user.click(screen.getByRole('button', {name: 'Turn on Nearby'}));
  expect(await screen.findByText('Within 500 m')).toBeVisible();
  expect(screen.getByText(/updates every 5 minutes/)).toBeVisible();
});

it('updates only while the Nearby tab is open and visible, at most every 5 minutes, never in the background', async () => {
  const timers: {fn: () => void; ms: number}[] = [];
  const setIntervalSpy = vi.spyOn(window, 'setInterval').mockImplementation(((fn: () => void, ms: number) => {timers.push({fn, ms}); return timers.length;}) as typeof window.setInterval);
  const clearIntervalSpy = vi.spyOn(window, 'clearInterval');
  const user = await openNearby();
  expect(timers.filter(x => x.ms === UPDATE_EVERY_MS)).toHaveLength(0);  // nothing runs while Nearby is off
  await user.click(await screen.findByRole('button', {name: '开启附近'}));
  await screen.findByText('已开启附近。');
  const tick = timers.find(x => x.ms === UPDATE_EVERY_MS)!;
  expect(UPDATE_EVERY_MS).toBeGreaterThanOrEqual(5 * 60 * 1000);
  const posts = () => request.mock.calls.filter(([path, method]) => path === '/nearby/presence' && method === 'POST').length;
  expect(posts()).toBe(1);
  tick.fn();
  await vi.waitFor(() => expect(posts()).toBe(2));  // the page is open and visible: one quiet update
  const hidden = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  tick.fn(); await Promise.resolve();
  expect(posts()).toBe(2);  // the page is hidden: no update
  hidden.mockRestore();
  await user.click(screen.getByRole('tab', {name: '全部同学'}));  // leaving the Nearby tab stops the timer
  expect(clearIntervalSpy).toHaveBeenCalled();
  expect(watchPosition).not.toHaveBeenCalled();
  setIntervalSpy.mockRestore(); clearIntervalSpy.mockRestore();
});
it('says clearly when a position update comes too soon', async () => {
  const user = await openNearby();
  tooSoon = true;
  await user.click(await screen.findByRole('button', {name: '开启附近'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('位置最多每 5 分钟更新一次');
});
