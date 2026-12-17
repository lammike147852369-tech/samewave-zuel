import {render, screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {ApiError, CampusApi} from '../lib/api';
import {emailProblem, normalizeEmail} from '../lib/email';

it('converts full-width ＠ ． 。 and letters before checking', () => {
  expect(normalizeEmail('student＠nottingham。edu。my')).toBe('student@nottingham.edu.my');
  expect(normalizeEmail('ｓｔｕｄｅｎｔ＠ＮＯＴＴＩＮＧＨＡＭ．ｅｄｕ．ｍｙ')).toBe('student@nottingham.edu.my');
  expect(normalizeEmail('　student@nottingham｡edu｡my ')).toBe('student@nottingham.edu.my');
  expect(emailProblem('student@nottingham.edu.my', ['nottingham.edu.my'])).toBeNull();
  expect(emailProblem('student@gmail.com', ['nottingham.edu.my'])).toEqual({kind: 'domain', domains: ['nottingham.edu.my']});
  expect(emailProblem('student@nottingham.edu.my.evil.com', ['nottingham.edu.my'])?.kind).toBe('domain');
  expect(emailProblem('student', ['nottingham.edu.my'])).toEqual({kind: 'format'});
});

const request = vi.spyOn(CampusApi.prototype, 'request');
let serverError: ApiError | null = null;
beforeEach(() => {
  serverError = null; request.mockReset();
  request.mockImplementation(async (path) => {
    if (path === '/config') return {development: false, mail_mode: 'azure', minimum_age: 18, verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') throw new ApiError('请先登录', 401);
    if (path === '/auth/login' || path === '/auth/register') {if (serverError) throw serverError; return {csrf: 'session-test'};}
    throw new Error('Unexpected API request: ' + path);
  });
});
const submitButton = () => screen.getByRole('button', {name: '登录 →'});

it('sends the NFKC-normalised student ID and shows it in the box', async () => {
  const user = userEvent.setup(); render(<CampusPage/>);
  const box = await screen.findByLabelText('学生 ID');
  await user.type(box, '２０２６１２３４');
  await user.type(screen.getByLabelText('密码'), 'test-pass-1');
  await user.click(submitButton());
  expect(request).toHaveBeenCalledWith('/auth/login', 'POST', {student_id: '20261234', password: 'test-pass-1'});
  expect(box).toHaveValue('20261234');
});

it('shows a client-side validation error next to the box without asking the server', async () => {
  const user = userEvent.setup(); render(<CampusPage/>);
  const box = await screen.findByLabelText('学生 ID');
  await user.type(box, 'bad id!');
  await user.type(screen.getByLabelText('密码'), 'test-pass-1');
  await user.click(submitButton());
  const error = await screen.findByRole('alert');
  expect(error).toHaveAttribute('id', 'auth-error');
  expect(box).toHaveAttribute('aria-invalid', 'true');
  expect(box).toHaveAttribute('aria-describedby', 'auth-error');
  expect(request).not.toHaveBeenCalledWith('/auth/login', expect.anything(), expect.anything());
  await user.type(box, 'x');
  expect(screen.queryByRole('alert')).toBeNull();  // the message clears once the ID is edited
  expect(box).not.toHaveAttribute('aria-invalid');
});

it('checks the password confirmation in register mode without calling the server', async () => {
  const user = userEvent.setup(); render(<CampusPage/>);
  await user.click(await screen.findByRole('tab', {name: '注册新账号'}));
  await user.type(screen.getByLabelText('学生 ID'), 'TEST1');
  await user.type(screen.getByLabelText('密码'), 'test-pass-1');
  await user.type(screen.getByLabelText('确认密码'), 'test-pass-2');
  await user.click(screen.getByRole('button', {name: '注册并进入 →'}));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(request).not.toHaveBeenCalledWith('/auth/register', expect.anything(), expect.anything());
});

it('shows the server refusing the login or registration inline', async () => {
  const user = userEvent.setup(); render(<CampusPage/>);
  serverError = new ApiError('学生 ID 或密码不正确。', 401);
  await user.type(await screen.findByLabelText('学生 ID'), 'TEST1');
  await user.type(screen.getByLabelText('密码'), 'test-pass-1');
  await user.click(submitButton());
  expect(await screen.findByRole('alert')).toHaveTextContent('学生 ID 或密码不正确。');
  await user.click(screen.getByRole('tab', {name: '注册新账号'}));
  expect(screen.queryByRole('alert')).toBeNull();
  serverError = new ApiError('这个学生 ID 已被注册。', 409);
  expect(screen.getByLabelText('密码')).toHaveValue('test-pass-1');  // kept after a refusal so it can be retried
  await user.type(screen.getByLabelText('确认密码'), 'test-pass-1');
  await user.click(screen.getByRole('button', {name: '注册并进入 →'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('这个学生 ID 已被注册。');
});
