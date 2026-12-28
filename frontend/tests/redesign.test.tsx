import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {CampusApi, CampusEvent, ChatMessage, Me, Suggestion} from '../lib/api';

const baseMe: Me = {
  user_information_exists: true,
  user: {id: 'me', email: 'student@example.test', campus: 'unm'},
  profile: {nickname: '小林', age: 21, interests: ['咖啡'], major: '软件工程', year: '大三'},
  private: {student_id: 'TEST1', whatsapp: 'wx_test01', instagram: 'dy_test01'},
  version: 1,
  visibility: 'published',
  verification: {status: 'approved', expires: 4102444800},
  media: [],
  csrf: 'session-test',
};

const samplePerson = (id: string, nickname: string, shared: string[], rare: string[] = [], extra: Partial<Suggestion> = {}): Suggestion => ({
  id,
  nickname,
  age: 22,
  interests: shared,
  photos: [],
  shared_interests: shared,
  rare_shared_interests: rare,
  liked: false,
  ...extra,
});

let me: Me;
let suggestions: Suggestion[];
let matches: Suggestion[];
let likesBack: boolean;
let events: CampusEvent[];
let chatMessages: ChatMessage[];
const request = vi.spyOn(CampusApi.prototype, 'request');

beforeEach(() => {
  me = {...baseMe, profile: {...baseMe.profile}, private: {...baseMe.private}};
  suggestions = [
    samplePerson('a', 'Amir', ['观鸟', '咖啡'], ['观鸟'], {major: '计算机', year: '大三', mbti: 'ENFP'}),
    samplePerson('b', 'Mei', ['桌游'], [], {major: '金融', year: '大二', mbti: 'ISFJ'}),
  ];
  matches = [];
  likesBack = false;
  events = [];
  chatMessages = [{id: 1, mine: false, body: '周五见！', created_at: 1800000000}];
  localStorage.clear();
  request.mockReset();
  request.mockImplementation(async (path, method = 'GET', data) => {
    const d = data as Record<string, unknown> | undefined;
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test', backend: 'django'};
    if (path === '/me') return me;
    if (path === '/me/user-information' && (method === 'PATCH' || method === 'POST')) {
      const profile = (d?.profile ?? {}) as Me['profile'];
      const priv = (d?.private ?? me.private) as Me['private'];
      me = {...me, user_information_exists: true, version: me.version + 1, profile: {...me.profile, ...profile}, private: priv};
      return me;
    }
    if (path === '/square/posts' && method === 'GET') return {items: [], next_before: null};
    if (path === '/events' && method === 'GET') return {items: events};
    if (path === '/matches/suggestions') return {items: suggestions, method: 'shared-interest-rules', ai: false};
    if (path === '/matches') return {items: matches};
    if (path === '/profiles') return {items: [], next_cursor: null};
    if (path === '/likes' && method === 'POST') {
      const id = (d as {target_id: string}).target_id;
      const target = suggestions.find(p => p.id === id);
      if (likesBack && target) {
        suggestions = suggestions.filter(p => p.id !== id);
        matches = [...matches, target];
      } else {
        suggestions = suggestions.map(p => p.id === id ? {...p, liked: true} : p);
      }
      return {liked: true, matched: likesBack};
    }
    if (path === '/chats' && method === 'GET') {
      return {items: matches.map(m => ({peer: {id: m.id, nickname: m.nickname, photos: []}, last_message: chatMessages[chatMessages.length - 1] || null, unread: 1}))};
    }
    if (path.startsWith('/chats/a') && method === 'GET') {
      return {peer: {id: 'a', nickname: 'Amir', photos: []}, messages: chatMessages, peer_contacts: {}, my_shared: [], shared_interests: ['观鸟']};
    }
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});

it('guides a brand-new user through the inline 7-step onboarding wizard, posts profile data, and enters Campus Square', async () => {
  me = {
    ...baseMe,
    user_information_exists: false,
    profile: {},
    private: {},
    version: 0,
  };
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);

  // Mode 1: inline full-page wizard (no modal dialog)
  expect(await screen.findByText(/01\s*\/\s*07/)).toBeVisible();
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuemax', '7');

  // Step 01 validation rejects blank nickname / invalid age
  await user.click(screen.getByRole('button', {name: /下一步/}));
  expect(await screen.findByRole('alert')).toHaveTextContent('请先填写昵称和有效整数年龄');
  expect(screen.getByText(/01\s*\/\s*07/)).toBeVisible();

  await user.type(screen.getByLabelText('昵称'), '林同学');
  await user.click(screen.getByRole('button', {name: '21'}));
  await user.click(screen.getByRole('button', {name: '金融学院'}));
  await user.click(screen.getByRole('button', {name: '大二'}));
  await user.click(screen.getByRole('button', {name: /下一步/}));

  // Step 02: First impressions
  expect(await screen.findByText(/02\s*\/\s*07/)).toBeVisible();
  await user.click(screen.getByRole('button', {name: '慢热观察员'}));
  await user.click(screen.getByRole('button', {name: /下一步/}));

  // Step 03: Daily hobbies
  expect(screen.getByText(/03\s*\/\s*07/)).toBeVisible();
  await user.click(screen.getByRole('button', {name: '胶片摄影'}));
  await user.click(screen.getByRole('button', {name: /下一步/}));

  // Step 04: Little traits
  expect(screen.getByText(/04\s*\/\s*07/)).toBeVisible();
  await user.click(screen.getByRole('button', {name: '愿意倾听'}));
  await user.click(screen.getByRole('button', {name: /下一步/}));

  // Step 05: Personal boundaries
  expect(screen.getByText(/05\s*\/\s*07/)).toBeVisible();
  await user.click(screen.getByRole('button', {name: '守时重要'}));
  await user.click(screen.getByRole('button', {name: /下一步/}));

  // Step 06: Campus connections
  expect(screen.getByText(/06\s*\/\s*07/)).toBeVisible();
  await user.click(screen.getByRole('button', {name: '约饭搭子'}));
  await user.click(screen.getByRole('button', {name: /下一步/}));

  // Step 07: MBTI 4x4 picker + bio
  expect(screen.getByText(/07\s*\/\s*07/)).toBeVisible();
  await user.click(screen.getByRole('button', {name: /INTJ/}));
  expect(screen.getByText(/建筑师/)).toBeVisible();
  await user.type(screen.getByLabelText('一句话介绍自己（选填）'), '喜欢南湖散步');
  await user.click(screen.getByRole('button', {name: /保存并进入校园广场/}));

  expect(request).toHaveBeenCalledWith(
    '/me/user-information',
    'POST',
    expect.objectContaining({
      version: 0,
      profile: expect.objectContaining({
        nickname: '林同学',
        age: 21,
        major: '金融学院',
        year: '大二',
        bio: '喜欢南湖散步',
        mbti: 'INTJ',
        interests: expect.arrayContaining(['慢热观察员', '胶片摄影', '愿意倾听', '守时重要', '约饭搭子']),
      }),
    }),
  );
  expect(await screen.findByRole('heading', {name: '校园广场'})).toBeVisible();
});

it('opens the modal 7-step wizard from the Profile Homepage, supports Escape close, and saves via PATCH', async () => {
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});

  // Launch modal wizard from '+ 添加', then close with Escape
  await user.click(screen.getByRole('button', {name: '+ 添加'}));
  const firstDialog = await screen.findByRole('dialog', {name: /首次标签引导/});
  expect(within(firstDialog).getByText(/02\s*\/\s*07/)).toBeVisible();
  await user.keyboard('{Escape}');
  expect(screen.queryByRole('dialog', {name: /首次标签引导/})).not.toBeInTheDocument();

  // Reopen from '引导式填写', walk to Step 07, and save via PATCH
  await user.click(screen.getByRole('button', {name: /引导式填写/}));
  const wizard = await screen.findByRole('dialog', {name: /首次标签引导/});
  expect(within(wizard).getByText(/02\s*\/\s*07/)).toBeVisible();
  await user.click(within(wizard).getByRole('button', {name: '慢热观察员'}));
  await user.click(within(wizard).getByRole('button', {name: /下一步/}));

  expect(within(wizard).getByText(/03\s*\/\s*07/)).toBeVisible();
  await user.click(within(wizard).getByRole('button', {name: '胶片摄影'}));
  await user.click(within(wizard).getByRole('button', {name: /跳过本步/})); // -> 04
  await user.click(within(wizard).getByRole('button', {name: /跳过本步/})); // -> 05
  await user.click(within(wizard).getByRole('button', {name: /跳过本步/})); // -> 06
  await user.click(within(wizard).getByRole('button', {name: /跳过本步/})); // -> 07

  expect(within(wizard).getByText(/07\s*\/\s*07/)).toBeVisible();
  await user.click(within(wizard).getByRole('button', {name: /INTJ/}));
  await user.click(within(wizard).getByRole('button', {name: /保存并进入校园广场/}));

  expect(request).toHaveBeenCalledWith(
    '/me/user-information',
    'PATCH',
    expect.objectContaining({
      profile: expect.objectContaining({
        mbti: 'INTJ',
        interests: expect.arrayContaining(['咖啡', '慢热观察员', '胶片摄影']),
      }),
    }),
  );
  expect(await screen.findByRole('heading', {name: '校园广场'})).toBeVisible();
});

it('wires Square dual hero cards and the mobile compose FAB to compose and Events host form', async () => {
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});

  // Mobile FAB jumps to Square and focuses composer textarea
  await user.click(screen.getByRole('button', {name: '发布瞬间'}));
  expect(await screen.findByRole('heading', {name: '校园广场'})).toBeVisible();
  expect(screen.getByLabelText('发一条动态')).toHaveFocus();

  // Right hero card CTA focuses composer textarea again
  const composer = screen.getByLabelText('发一条动态');
  composer.blur();
  expect(composer).not.toHaveFocus();
  await user.click(screen.getByRole('button', {name: /立即发布/}));
  expect(composer).toHaveFocus();

  // Left hero card CTA opens Events directly in host form with kind chips and campus quick-pick spots
  await user.click(screen.getByRole('button', {name: /发起活动/}));
  expect(await screen.findByRole('heading', {name: '一起出发'})).toBeVisible();
  expect(document.querySelector('.kind-chips')).not.toBeNull();
  const spotBtn = screen.getByRole('button', {name: '南湖操场'});
  await user.click(spotBtn);
  expect(screen.getByLabelText('地点')).toHaveValue('南湖操场');
});

it('shows a truthful rule-based Discover planet hero card and interactive spotlight modal without fake stats', async () => {
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});

  await user.click(screen.getByRole('button', {name: '发现同频'}));
  await screen.findByText('为你推荐');

  const hero = document.querySelector('.match-hero-card') as HTMLElement;
  expect(hero).not.toBeNull();
  expect(within(hero).getByText('基于共同兴趣规则 · 2 位可推荐同学')).toBeVisible();
  expect(hero.textContent).not.toContain('1,482');
  expect(hero.textContent).not.toContain('%');

  await user.click(within(hero).getByRole('button', {name: /开始匹配/}));
  const dialog = await screen.findByRole('dialog', {name: '匹配到同频同学'});
  expect(within(dialog).getByText(/Amir/)).toBeVisible();
  expect(within(dialog).getByText('共同兴趣 2 项')).toBeVisible();
  expect(within(dialog).getByText(/你们有 2 个共同爱好：观鸟、咖啡/)).toBeVisible();
  expect(dialog.textContent).not.toContain('%');

  // Cycle to next candidate
  await user.click(within(dialog).getByRole('button', {name: '换一位'}));
  expect(within(dialog).getByText(/Mei/)).toBeVisible();
  expect(within(dialog).getByText('共同兴趣 1 项')).toBeVisible();

  // Escape closes spotlight dialog
  await user.keyboard('{Escape}');
  expect(screen.queryByRole('dialog', {name: '匹配到同频同学'})).not.toBeInTheDocument();
});

it('disables spotlight matching when suggestions are empty and supports mutual match handoff to Chat', async () => {
  suggestions = [];
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});

  await user.click(screen.getByRole('button', {name: '发现同频'}));
  await screen.findByText('暂时没有新的推荐。');
  expect(screen.getByText('基于共同兴趣规则排序')).toBeVisible();
  expect(screen.getByRole('button', {name: /开始匹配/})).toBeDisabled();

  // Re-populate with mutual-match scenario
  suggestions = [samplePerson('a', 'Amir', ['观鸟'], ['观鸟'], {mbti: 'ENFP'})];
  likesBack = true;
  await user.click(screen.getByRole('button', {name: '刷新推荐'}));
  await user.click(await screen.findByRole('button', {name: /开始匹配/}));
  const dialog = await screen.findByRole('dialog', {name: '匹配到同频同学'});
  await user.click(within(dialog).getByRole('button', {name: '关注 +'}));
  const chatNow = await within(dialog).findByRole('button', {name: /聊聊看/});
  await user.click(chatNow);

  const log = await screen.findByRole('log', {name: '消息记录'});
  expect(log.querySelector('.chat-msg-row.theirs')).not.toBeNull();
  expect(Array.from(log.querySelectorAll('.msg-body')).map(el => el.textContent)).toEqual(['周五见！']);
  expect(screen.getByRole('button', {name: '发送'})).toHaveClass('chat-send-circle');
});

it('keeps visual polish CSS rules balanced and renders expected Square & Discover layout hooks', async () => {
  const css = readFileSync(resolve(__dirname, '../app/globals.css'), 'utf8');
  expect((css.match(/\{/g) || []).length).toBe((css.match(/\}/g) || []).length);

  // Dark cosmic file input selector button
  expect(css).toMatch(/\.field input\[type=['"]file['"]\]::file-selector-button\s*\{/);
  // Discover planet ring & non-overlapping perimeter tag rules
  expect(css).toMatch(/\.planet-ring\.r-b\b[^\{]*\{/);
  expect(css).toMatch(/\.planet-tag\.t1\s*\{/);
  expect(css).toMatch(/\.planet-tag\.t2\s*\{/);
  expect(css).toMatch(/\.planet-tag\.t3\s*\{/);
  // Single-line Discover segmented tabs
  expect(css).toMatch(/\.segmented button\s*\{[^}]*white-space:\s*nowrap/);
  // Static inline 7-step onboarding footer (non-occluding)
  expect(css).toMatch(/\.wizard-inline\s+\.wizard-footer\s*\{[^}]*position:\s*static/);
  // Square composer media picker reset
  expect(css).toMatch(/\.media-pickers\s+\.picture-picker[\s\S]*?\.media-pickers\s+\.video-picker\s*\{[^}]*margin-top:\s*0/);

  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});

  // Square composer mounts .media-pickers containing both pickers
  await user.click(screen.getByRole('button', {name: '校园广场'}));
  await screen.findByRole('heading', {name: '校园广场'});
  const mediaPickers = document.querySelector('.media-pickers');
  expect(mediaPickers).not.toBeNull();
  expect(mediaPickers?.querySelector('.picture-picker')).not.toBeNull();
  expect(mediaPickers?.querySelector('.video-picker')).not.toBeNull();

  // Discover mounts .planet-stage with rings, core, and t1/t2/t3 tags
  await user.click(screen.getByRole('button', {name: '发现同频'}));
  await screen.findByText('为你推荐');
  const stage = document.querySelector('.planet-stage');
  expect(stage).not.toBeNull();
  expect(stage?.querySelector('.planet-ring.r-a')).not.toBeNull();
  expect(stage?.querySelector('.planet-ring.r-b')).not.toBeNull();
  expect(stage?.querySelector('.planet-core')).not.toBeNull();
  expect(stage?.querySelector('.planet-tag.t1')).not.toBeNull();
  expect(stage?.querySelector('.planet-tag.t2')).not.toBeNull();
  expect(stage?.querySelector('.planet-tag.t3')).not.toBeNull();
});

it('shows the student-facing penalty banner in Chinese and English only while restricted', async () => {
  const user = userEvent.setup();
  const first = render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  expect(document.querySelector('.penalty-banner')).toBeNull();
  first.unmount();

  me = {
    ...baseMe,
    profile: {...baseMe.profile},
    private: {...baseMe.private},
    penalty: {active: true, until: Math.floor(Date.now() / 1000) + 86400, reason: '刷屏骚扰'},
  };
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});

  const banner = document.querySelector('.penalty-banner') as HTMLElement;
  expect(banner).not.toBeNull();
  expect(banner).toHaveAttribute('role', 'status');
  expect(banner).toBeVisible();
  expect(banner).toHaveTextContent('小黑屋');
  expect(banner).toHaveTextContent('刷屏骚扰');

  await user.click(screen.getByRole('button', {name: 'Switch to English'}));
  expect(banner).toHaveTextContent('temporarily restricted');
  expect(banner).toHaveTextContent('刷屏骚扰');
});
