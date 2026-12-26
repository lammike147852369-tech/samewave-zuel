import {render, screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {I18nProvider} from '../i18n';
import {ApiError, CampusApi, Me, SquarePost, SquareVideo} from '../lib/api';
import {MAX_VIDEO_BYTES, uploadVideo, VIDEO_PIECE_BYTES, videoUrl} from '../lib/videos';

const me: Me = {user_information_exists: true, user: {id: 'me', email: 'student@example.test', campus: 'unm'}, profile: {nickname: '小林', age: 21, interests: ['摄影']}, private: {student_id: 'TEST1', whatsapp: '+60123456789', instagram: 'student_test'}, version: 1, visibility: 'published', verification: {status: 'approved', expires: 4102444800}, media: [], csrf: 'session-test'};
const amir = {id: 'a', nickname: 'Amir', photos: []}, self = {id: 'me', nickname: '小林', photos: []};
const VID = '0000000v-0000-4000-8000-000000000000';
const clipOf = (status: SquareVideo['status'], extra: Partial<SquareVideo> = {}): SquareVideo => ({id: VID, status, width: 720, height: 1280, duration: 12, ...extra});
const movie = (bytes: number, name = 'clip.mov') => new File([new Uint8Array(bytes)], name, {type: 'video/quicktime'});
const messages = {tooBig: 'too big', tooLong: 'too long', failed: 'failed'};
const now = {wait: async () => {}, measure: async () => 12};

/** A fake server for the piece-by-piece upload. */
function fakeApi(options: {failAt?: number; failWith?: unknown; finalStatus?: SquareVideo['status']; processingPolls?: number} = {}) {
  let received = 0, polls = 0, failed = false;
  const calls: string[] = [];
  const api = {request: vi.fn(async (path: string, method = 'GET', data?: unknown) => {
    calls.push(method + ' ' + path);
    if (path === '/square/videos' && method === 'POST') return {video: clipOf('uploading', {received: 0}), chunk_bytes: VIDEO_PIECE_BYTES};
    const piece = path.match(/chunk\?offset=(\d+)$/);
    if (piece) {
      expect(Number(piece[1])).toBe(received);
      expect(data).toBeInstanceOf(Blob);
      if (options.failAt === received && !failed) {failed = true; throw options.failWith;}  // lost before the server stored it
      received = Number(piece[1]) + (data as Blob).size;
      return {video: clipOf('uploading', {received})};
    }
    if (path === `/square/videos/${VID}` && method === 'GET') {
      if (calls.every(c => !c.endsWith('/complete'))) return {video: clipOf('uploading', {received})};
      polls += 1;
      return {video: polls < (options.processingPolls ?? 1) ? clipOf('processing') : clipOf(options.finalStatus || 'ready', {error: 'server says no'})};
    }
    if (path === `/square/videos/${VID}/complete`) return {video: clipOf('processing')};
    throw new Error('unexpected ' + method + ' ' + path);
  })};
  return {api: api as unknown as CampusApi, calls, mock: api.request};
}

it('builds private video addresses and knows the limits', () => {
  expect(videoUrl('abc')).toBe('/api/v1/square/videos/abc/file?kind=video');
  expect(videoUrl('abc', 'poster')).toBe('/api/v1/square/videos/abc/file?kind=poster');
  expect([MAX_VIDEO_BYTES, VIDEO_PIECE_BYTES]).toEqual([50 * 1024 * 1024, 4 * 1024 * 1024]);
});

it('uploads in 4 MB pieces, reports progress and waits until the server has processed it', async () => {
  const {api, calls} = fakeApi({processingPolls: 3});
  const seen: string[] = [];
  const video = await uploadVideo(api, movie(9 * 1024 * 1024), messages, p => seen.push(p.stage === 'uploading' ? `${p.percent}%` : 'processing'), now);
  expect(video.status).toBe('ready');
  expect(calls.filter(c => c.includes('/chunk'))).toEqual([
    `POST /square/videos/${VID}/chunk?offset=0`, `POST /square/videos/${VID}/chunk?offset=${4 * 1024 * 1024}`,
    `POST /square/videos/${VID}/chunk?offset=${8 * 1024 * 1024}`]);
  expect(seen.slice(0, 4)).toEqual(['0%', '44%', '89%', '100%']);
  expect(seen).toContain('processing');
});

it('continues from the position the server confirmed after a dropped connection', async () => {
  const {api, calls} = fakeApi({failAt: 4 * 1024 * 1024, failWith: new TypeError('Failed to fetch')});
  await uploadVideo(api, movie(6 * 1024 * 1024), messages, () => {}, now);
  const pieces = calls.filter(c => c.includes('/chunk'));
  expect(pieces).toEqual([`POST /square/videos/${VID}/chunk?offset=0`, `POST /square/videos/${VID}/chunk?offset=${4 * 1024 * 1024}`,
    `POST /square/videos/${VID}/chunk?offset=${4 * 1024 * 1024}`]);
  expect(calls).toContain(`GET /square/videos/${VID}`);
});

it('refuses too big or too long videos before uploading, and shows the server reason when processing fails', async () => {
  const {api, mock} = fakeApi();
  await expect(uploadVideo(api, movie(MAX_VIDEO_BYTES + 1), messages, () => {}, now)).rejects.toThrow('too big');
  await expect(uploadVideo(api, movie(1000), messages, () => {}, {...now, measure: async () => 61})).rejects.toThrow('too long');
  expect(mock).not.toHaveBeenCalled();
  await expect(uploadVideo(fakeApi({finalStatus: 'failed'}).api, movie(1000), messages, () => {}, now)).rejects.toThrow('server says no');
});

it('does not retry a piece the server refused for a reason other than its position', async () => {
  const {api, calls} = fakeApi({failAt: 0, failWith: new ApiError('视频不存在或已过期，请重新选择。', 404)});
  await expect(uploadVideo(api, movie(1000), messages, () => {}, now)).rejects.toThrow('已过期');
  expect(calls.filter(c => c.includes('/chunk'))).toHaveLength(1);
});

// ---- In the Square ----------------------------------------------------------------------------

let posts: SquarePost[], posted: Record<string, unknown> | null, media: Array<{mockRestore: () => void}> = [];
const request = vi.spyOn(CampusApi.prototype, 'request');
beforeEach(() => {
  posted = null;
  posts = [{id: 2, author: amir, body: '社团表演', tags: [], created_at: 1800000000, likes: 0, liked: false, comments: 0, mine: false, pictures: [], video: clipOf('ready')}];
  localStorage.clear(); request.mockReset();
  vi.stubGlobal('URL', Object.assign(URL, {createObjectURL: vi.fn(() => 'blob:preview'), revokeObjectURL: vi.fn()}));
  // jsdom never loads media: report a 12-second clip as soon as a source is set.
  media = [vi.spyOn(HTMLMediaElement.prototype, 'duration', 'get').mockReturnValue(12),
    vi.spyOn(HTMLMediaElement.prototype, 'src', 'set').mockImplementation(function (this: HTMLMediaElement) {
      setTimeout(() => this.onloadedmetadata?.(new Event('loadedmetadata')));
    })];
  request.mockImplementation(async (path, method = 'GET', data) => {
    const d = data as Record<string, unknown>;
    if (path === '/config') return {development: true, mail_mode: 'development', minimum_age: '18', verification_policy_configured: true, django_csrf: 'test'};
    if (path === '/me') return me;
    if (path === '/square/posts' && method === 'GET') return {items: posts, next_before: null};
    if (path === '/square/videos' && method === 'POST') return {video: clipOf('uploading', {received: 0}), chunk_bytes: VIDEO_PIECE_BYTES};
    if (path.startsWith(`/square/videos/${VID}/chunk`)) return {video: clipOf('uploading', {received: (data as Blob).size})};
    if (path === `/square/videos/${VID}/complete`) return {video: clipOf('ready')};
    if (path === '/square/posts' && method === 'POST') {
      posted = d;
      const post = {id: 3, author: self, body: d.body as string, tags: [], created_at: 1800000200, likes: 0, liked: false, comments: 0, mine: true, pictures: [], video: clipOf('ready')};
      posts = [post, ...posts]; return {post};
    }
    throw new Error('Unexpected API request: ' + method + ' ' + path);
  });
});
afterEach(() => {vi.unstubAllGlobals(); media.forEach(spy => spy.mockRestore());});

async function openSquare() {
  const user = userEvent.setup();
  render(<I18nProvider><CampusPage/></I18nProvider>);
  await screen.findByRole('button', {name: /编辑资料/});
  await user.click(screen.getByRole('button', {name: '校园广场'}));
  await screen.findByRole('heading', {name: '校园广场'});
  return user;
}

it('plays posted videos with a poster and loads nothing until play is pressed', async () => {
  await openSquare();
  const post = await screen.findByRole('article', {name: 'Amir 的动态'});
  const player = within(post).getByLabelText('动态视频') as HTMLVideoElement;
  expect(player.tagName).toBe('VIDEO');
  expect(player.getAttribute('poster')).toBe(videoUrl(VID, 'poster'));
  expect(player.getAttribute('preload')).toBe('none');
  expect(player.hasAttribute('playsinline')).toBe(true);
});

it('posts a video on its own, and a post has pictures or a video, not both', async () => {
  const user = await openSquare();
  await screen.findByRole('article', {name: 'Amir 的动态'});
  expect(screen.getByLabelText('添加图片（最多 4 张）')).toBeTruthy();
  await user.upload(screen.getByLabelText('添加视频（最长 60 秒）'), movie(5000));
  expect(screen.queryByLabelText('添加图片（最多 4 张）')).toBeNull();  // pictures hidden while a video is chosen
  expect(screen.getByLabelText('已选视频预览')).toBeTruthy();
  expect(screen.getByText(/去掉拍摄地点/)).toBeTruthy();
  await user.click(screen.getByRole('button', {name: '发布'}));
  await screen.findByRole('article', {name: '小林 的动态'});
  expect(posted).toMatchObject({video: VID});
  expect(posted && 'pictures' in posted).toBe(false);
  expect(screen.getByLabelText('添加图片（最多 4 张）')).toBeTruthy();  // composer cleared

  await user.upload(screen.getByLabelText('添加图片（最多 4 张）'), new File([new Uint8Array(10)], 'a.jpg', {type: 'image/jpeg'}));
  expect(screen.queryByLabelText('添加视频（最长 60 秒）')).toBeNull();  // and the video picker hides while pictures are chosen
});

it('the chosen video can be removed before posting', async () => {
  const user = await openSquare();
  await screen.findByRole('article', {name: 'Amir 的动态'});
  await user.upload(screen.getByLabelText('添加视频（最长 60 秒）'), movie(5000));
  await user.click(screen.getByRole('button', {name: '移除视频'}));
  expect(screen.queryByLabelText('已选视频预览')).toBeNull();
  expect((screen.getByRole('button', {name: '发布'}) as HTMLButtonElement).disabled).toBe(true);
});
