export type Profile = {nickname?: string; age?: number | null; country?: string; zodiac?: string; mbti?: string; major?: string; year?: string; bio?: string; interests?: string[]; country_visible?: boolean; zodiac_visible?: boolean};
export type PrivateProfile = {student_id?: string; whatsapp?: string; instagram?: string};
export type Media = {id: string; kind: 'avatar' | 'photo'; status: string};
export type PenaltyInfo = {active: boolean; until: number; reason?: string};
export type Me = {user_information_exists: boolean; user: {id: string; email: string; student_id?: string | null; campus: string}; profile: Profile; private: PrivateProfile; version: number; visibility: string; verification: {status: string; expires: number | null}; media: Media[]; csrf?: string; penalty?: PenaltyInfo | null};
/** `following` / `mutual` come with single profiles and the Everyone list (2026-12-11); a follow is private until mutual. */
export type PublicProfile = Profile & {id: string; photos: string[]; following?: boolean; mutual?: boolean};
export type Suggestion = PublicProfile & {shared_interests: string[]; rare_shared_interests?: string[]; liked?: boolean};
export type EventBrief = {id: number; title: string; kind: string; place: string; starts_at: number};
export type ChatMessage = {id: number; mine: boolean; body: string; created_at: number; invite?: boolean; event?: EventBrief | null};
export type ChatPeer = {id: string; nickname?: string; photos?: string[]};
export type Conversation = {peer: ChatPeer; last_message: ChatMessage | null; unread: number};
export type ChatThread = {peer: ChatPeer; messages: ChatMessage[]; peer_contacts: {whatsapp?: string; instagram?: string}; my_shared: string[]; shared_interests?: string[]};
export type SquarePicture = {id: string; width: number; height: number};
export type SquareVideo = {id: string; status: 'uploading' | 'processing' | 'ready' | 'failed'; width: number; height: number; duration: number; received?: number; size?: number; error?: string};
export type SquarePost = {id: number; author: ChatPeer; body: string; tags: string[]; created_at: number; likes: number; liked: boolean; comments: number; mine: boolean; pictures?: SquarePicture[]; video?: SquareVideo | null};
export type SquareComment = {id: number; author: ChatPeer; body: string; created_at: number; mine: boolean};
export type RoomLine = SquareComment & {picture?: SquarePicture | null};
export type CampusEvent = {id: number; title: string; kind: string; description: string; place: string; starts_at: number; capacity: number; going: number; full: boolean; joined: boolean; mine: boolean; host: ChatPeer; members?: ChatPeer[]; tags?: string[]; shared_tags?: string[]; matches_going?: ChatPeer[]};
export type NearbyPerson = PublicProfile & {distance: 'within_500m' | 'within_1km' | 'within_2km'; shared_interests: string[]; liked?: boolean};
export type NearbyResult = {status: {enabled: boolean; expires_at: number | null}; items: NearbyPerson[]; outside_campus?: boolean};
export type Config = {development: boolean; mail_mode: string; minimum_age: string | null; verification_policy_configured: boolean; allowed_email_domains?: string[]; django_csrf: string; backend: string};
export class ApiError extends Error {constructor(message: string, public status: number) {super(message);}}
export class CampusApi {
  private djangoCsrf = '';
  private sessionCsrf = '';
  setConfig(config: Config) {this.djangoCsrf = config.django_csrf;}
  setSession(csrf?: string) {if (csrf !== undefined) this.sessionCsrf = csrf;}
  clearSession() {this.sessionCsrf = '';}
  async request<T>(path: string, method = 'GET', data?: unknown): Promise<T> {
    if (!path.startsWith('/') || path.startsWith('//')) throw new Error('无效接口路径');
    const headers: Record<string, string> = {};
    let body: BodyInit | undefined;
    if (method !== 'GET') {
      headers['X-CSRFToken'] = this.djangoCsrf;
      headers['X-Campus-CSRF'] = this.sessionCsrf;
    }
    if (data instanceof Blob) {body = data; headers['Content-Type'] = data.type || 'application/octet-stream';}
    else if (data !== undefined) {body = JSON.stringify(data); headers['Content-Type'] = 'application/json';}
    const response = await fetch('/api/v1' + path, {method, headers, body, credentials: 'same-origin', cache: 'no-store'});
    const result = await response.json().catch(() => {throw new ApiError('服务返回异常，请稍后重试。', response.status);});
    if (!response.ok) throw new ApiError(result.error || '请求失败，请重试。', response.status);
    return result as T;
  }
}
export const labels: Record<string, string> = {draft:'草稿',published:'已发布',paused:'已暂停',unsubmitted:'未提交',pending:'待审核',approved:'已通过',rejected:'未通过',processing:'待照片审核',deleted:'已删除'};
export function splitInterests(value: string) {return value.split(/[,，\n]/).map(s=>s.trim()).filter(Boolean);}
