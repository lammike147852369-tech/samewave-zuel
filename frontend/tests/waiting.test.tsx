import {render, screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {ApiError, CampusApi, Me} from '../lib/api';
import {isApproved, waitingReason} from '../lib/verification';

// Sign in first, wait for the owner's approval, then fill in the profile (owner-confirmed 2026-12-10).
const FUTURE = 4102444800, PAST = 1700000000;
const fresh = (status: string, expires: number | null = null): Me => ({user_information_exists: false, user: {id: 'new-user', email: 'newcomer@example.test', campus: 'unm'},
  profile: {}, private: {}, version: 0, visibility: 'draft', verification: {status, expires}, media: [], csrf: 'session-test'});
let me: Me, loggedIn: boolean, asked: number;
const request = vi.spyOn(CampusApi.prototype, 'request');
beforeEach(() => {
  me = fresh('pending'); loggedIn = false; asked = 0; localStorage.clear(); request.mockReset();
  request.mockImplementation(async (path, method = 'GET') => {
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/auth/login') {loggedIn = true; return {csrf: 'session-test'};}
    if (path === '/me' && method === 'GET') {if (!loggedIn) throw new ApiError('请先登录', 401); return me;}
    if (path === '/me/verification' && method === 'POST') {asked += 1; me = {...me, verification: {status: 'pending', expires: null}}; return {status: 'pending'};}
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
afterEach(() => vi.clearAllMocks());

it('knows when a student counts as approved', () => {
  expect(isApproved(fresh('approved', FUTURE))).toBe(true);
  expect(isApproved(fresh('approved', PAST))).toBe(false);
  expect(isApproved(fresh('approved', null))).toBe(false);
  expect(isApproved(fresh('pending'))).toBe(false);
  expect([waitingReason(fresh('pending')), waitingReason(fresh('rejected')), waitingReason(fresh('approved', PAST)), waitingReason(fresh('unsubmitted'))])
    .toEqual(['pending', 'rejected', 'expired', 'ask']);
});

it('signs in with only student ID and password, then waits for approval with nothing else open', async () => {
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await user.type(await screen.findByLabelText('学生 ID'), 'NEW1');
  await user.type(screen.getByLabelText('密码'), 'test-pass-1');
  await user.click(screen.getByRole('button', {name: '登录 →'}));
  expect(await screen.findByRole('heading', {name: '已登录，正在等待审核'})).toBeVisible();
  expect(screen.getByText(/newcomer@example.test/)).toBeVisible();
  expect(screen.getByText('等待审核通过').closest('li')).toHaveAttribute('aria-current', 'step');
  expect(screen.queryByLabelText('昵称')).toBeNull();  // the profile comes after approval
  await user.click(screen.getByRole('button', {name: '校园广场'}));
  expect(screen.getByRole('status')).toHaveTextContent('审核通过后才能使用这个功能');
  expect(screen.getByRole('heading', {name: '已登录，正在等待审核'})).toBeVisible();
});

it('opens the profile once approved, with only nickname and age required', async () => {
  loggedIn = true;
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await user.click(await screen.findByRole('button', {name: '检查审核状态'}));
  expect(await screen.findByRole('status')).toHaveTextContent('还在审核中');
  me = fresh('approved', FUTURE);
  await user.click(screen.getByRole('button', {name: '检查审核状态'}));
  expect(await screen.findByText(/01\s*\/\s*07/)).toBeVisible();
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(await screen.findByLabelText('昵称')).toBeRequired();
  expect(screen.getByLabelText('年龄')).toBeRequired();
  expect(screen.queryByRole('button', {name: '提交在校核验'})).toBeNull();  // verification already happened
  await user.click(screen.getByRole('button', {name: '改用传统表单填写'}));
  for (const name of ['学生 ID · 选填', '微信号 · 选填', '抖音号 · 选填', 'MBTI（选填）']) expect(await screen.findByLabelText(name)).not.toBeRequired();
});

it('lets a rejected or expired student ask again', async () => {
  loggedIn = true; me = fresh('rejected');
  const user = userEvent.setup();
  const first = render(<I18nProvider><CampusPage/></I18nProvider>);
  expect(await screen.findByRole('heading', {name: '审核未通过'})).toBeVisible();
  await user.click(screen.getByRole('button', {name: '申请审核'}));
  expect(await screen.findByRole('heading', {name: '已登录，正在等待审核'})).toBeVisible();
  expect(asked).toBe(1);
  first.unmount();
  me = fresh('approved', PAST);
  render(<I18nProvider><CampusPage/></I18nProvider>);
  expect(await screen.findByRole('heading', {name: '在校资格已到期'})).toBeVisible();
});

it('explains the waiting step in English too', async () => {
  loggedIn = true; localStorage.setItem('samewave-lang', 'en');
  render(<I18nProvider><CampusPage/></I18nProvider>);
  expect(await screen.findByRole('heading', {name: 'Logged in: waiting for approval'})).toBeVisible();
  expect(screen.getByRole('button', {name: 'Check approval status'})).toBeVisible();
});
