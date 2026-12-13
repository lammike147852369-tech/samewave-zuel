import type {Me, Profile} from '../../lib/api';
import type {AppCtx} from '../../lib/app';
import {SIGN_VALUES, useI18n} from '../../i18n';
import {ProfileCard} from '../../components/ProfileCard';
import type {ProfileDraft} from './useProfileDraft';

const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
const PHOTO_MAX_BYTES = 2 * 1024 * 1024;

/** Profile form, photos and publishing, opened once the school email is approved. Only nickname and age are required
 * (owner-confirmed 2026-12-10). The server decides every rule; this only sends requests. */
export function ProfileEditor({ctx, draft, onDelete}: {ctx: AppCtx; draft: ProfileDraft; onDelete: () => void}) {
  const {t} = useI18n();
  const {api, busy, config, run, notify, adopt, setMe} = ctx;
  const me = ctx.me!;
  const {profile, setProfile, privateData, setPrivate, interests, setInterests, currentProfile} = draft;
  const dirty = draft.isDirty(me);
  const update = (name: keyof Profile, value: string | number | boolean) => setProfile(p => ({...p, [name]: value}));
  const refreshMedia = async () => {const fresh = await api.request<Me>('/me'); setMe(prev => prev ? {...prev, media: fresh.media} : prev);};

  async function upload(files: File[], kind: 'avatar' | 'photo') {
    for (const file of files) {
      if (!PHOTO_TYPES.includes(file.type) || file.size > PHOTO_MAX_BYTES) throw new Error(t.editor.photoInvalid);
      const intent = await api.request<{id: string}>('/media/upload-intents', 'POST', {kind});
      try {await api.request('/media/' + intent.id + '/complete', 'POST', file);}
      catch (e) {await api.request('/media/' + intent.id, 'DELETE', {}).catch(() => {}); throw e;}
    }
    await refreshMedia();
    notify(t.editor.photoUploaded);
  }
  const save = () => run(async () => {
    adopt(await api.request<Me>('/me/user-information', me.user_information_exists ? 'PATCH' : 'POST', {version: me.version, profile: currentProfile, private: privateData}));
    notify(t.editor.saved);
  });
  const saveAndPublish = () => run(async () => {
    if (dirty || !me.user_information_exists) {
      const saved = await api.request<Me>('/me/user-information', me.user_information_exists ? 'PATCH' : 'POST', {version: me.version, profile: currentProfile, private: privateData});
      adopt(saved);
    }
    adopt(await api.request<Me>('/me/profile/publish', 'POST', {}));
    notify(t.editor.published);
  });
  const isPublished = me.visibility === 'published' && !dirty;
  const field = (name: keyof Profile, label: string, required = false, maxLength = 50) =>
    <label className="field" key={name}><span>{label}</span>
      <input name={name} required={required} maxLength={maxLength} value={String(profile[name] ?? '')} onChange={e => update(name, e.target.value)}/>
    </label>;
  const fileInput = (label: string, kind: 'avatar' | 'photo') =>
    <label className="field"><span>{label}</span>
      <input type="file" multiple={kind === 'photo'} accept={PHOTO_TYPES.join(',')}
        onChange={e => {const files = Array.from(e.target.files || []); e.target.value = ''; void run(() => upload(files, kind));}}/>
    </label>;
  const privateFields = [['student_id', t.editor.studentId, 40, ''], ['whatsapp', t.editor.whatsapp, 30, t.editor.whatsappPlaceholder], ['instagram', t.editor.instagram, 30, t.editor.instagramPlaceholder]] as const;

  return <>
    <div className="page-heading">
      <div>
        <p className="eyebrow">A LITTLE ABOUT YOU</p>
        <h1>{t.editor.titleBefore}<span className="highlight">{t.editor.titleHighlight}</span></h1>
        <p className="subtitle">{t.editor.subtitle}</p>
      </div>
      <span className="pill">{t.editor.version(t.status[me.visibility] || me.visibility, me.version)}</span>
    </div>
    <div className="info-banner">
      {t.editor.verification(t.status[me.verification.status] || me.verification.status)}
      {!config?.minimum_age ? t.editor.noAge : ''}{!config?.verification_policy_configured ? t.editor.noPolicy : ''}
    </div>
    <div className="editor-layout">
      <div>
        <form className="form-card" onSubmit={e => {e.preventDefault(); void save();}}>
          <fieldset disabled={busy}>
            <span className="step-label">YOUR PROFILE</span>
            <h2>{t.editor.heading}</h2>
            <p className="small account-email">{t.editor.account(me.user.student_id || me.user.email)}</p>
            <div className="form-grid">
              {field('nickname', t.editor.nickname, true, 30)}
              <label className="field"><span>{t.editor.age}</span>
                <input type="number" min={1} max={120} required value={profile.age ?? ''} onChange={e => update('age', e.target.value === '' ? '' : Number(e.target.value))}/>
              </label>
              {field('country', t.editor.country)}
              <label className="field"><span>{t.editor.zodiac}</span>
                <select value={profile.zodiac || ''} onChange={e => update('zodiac', e.target.value)}>
                  <option value="">{t.editor.zodiacNone}</option>
                  {SIGN_VALUES.map((value, i) => <option key={value} value={value}>{t.signs[i]}</option>)}
                </select>
              </label>
              <label className="field"><span>{t.editor.mbti}</span>
                <select value={profile.mbti || ''} onChange={e => update('mbti', e.target.value)}>
                  <option value="">{t.editor.zodiacNone}</option>
                  {['INTJ', 'INTP', 'ENTJ', 'ENTP', 'INFJ', 'INFP', 'ENFJ', 'ENFP', 'ISTJ', 'ISFJ', 'ESTJ', 'ESFJ', 'ISTP', 'ISFP', 'ESTP', 'ESFP'].map(value => (
                    <option key={value} value={value}>{value}</option>
                  ))}
                </select>
              </label>
              {field('major', t.editor.major, false, 80)}
              {field('year', t.editor.year, false, 20)}
            </div>
            <label className="field"><span>{t.editor.bio}</span>
              <textarea maxLength={500} rows={3} value={profile.bio || ''} onChange={e => update('bio', e.target.value)} placeholder={t.editor.bioPlaceholder}/>
            </label>
            <div className="interest-section">
              <label className="field"><span>{t.editor.interests}</span>
                <textarea rows={2} value={interests} onChange={e => setInterests(e.target.value)} placeholder={t.editor.interestsPlaceholder}/>
              </label>
              <div className="tags">{t.popular.map(tag => {
                const selected = currentProfile.interests.includes(tag);
                return <button className={'tag ' + (selected ? 'selected' : '')} type="button" key={tag}
                  onClick={() => setInterests((selected ? currentProfile.interests.filter(i => i !== tag) : [...currentProfile.interests, tag]).join('，'))}>
                  {selected ? '✓ ' : '＋ '}{tag}
                </button>;
              })}</div>
              <p className="small">{t.editor.interestsHint}</p>
            </div>
            <div className="private-panel">
              <h3>{t.editor.privateTitle}</h3>
              <p className="small">{t.editor.privateNote}</p>
              {privateFields.map(([key, label, max, placeholder]) => <label className="field" key={key}><span>{label}{t.editor.optional}</span>
                <input name={key} autoComplete="off" maxLength={max} value={privateData[key] || ''} onChange={e => setPrivate(p => ({...p, [key]: e.target.value}))} placeholder={placeholder}/>
              </label>)}
            </div>
            <div className="checks">
              <label><input type="checkbox" checked={!!profile.country_visible} onChange={e => update('country_visible', e.target.checked)}/>{t.editor.showCountry}</label>
              <label><input type="checkbox" checked={!!profile.zodiac_visible} onChange={e => update('zodiac_visible', e.target.checked)}/>{t.editor.showZodiac}</label>
            </div>
            <div className="button-row">
              <button type="submit" className="primary">{t.editor.save}</button>
              <button className="outline" type="button" onClick={() => void run(async () => {adopt(await api.request<Me>('/me')); notify(t.editor.reloaded);})}>{t.editor.reload}</button>
            </div>
          </fieldset>
        </form>
        <section className="form-card spaced">
          <h2>{t.editor.photosTitle}</h2>
          <p className="small">{t.editor.photosNote}</p>
          <fieldset disabled={busy}>
            <div className="form-grid">{fileInput(t.editor.uploadAvatar, 'avatar')}{fileInput(t.editor.uploadPhotos, 'photo')}</div>
            <div className="media-grid">{me.media.map(m => <div className="media-item" key={m.id}>
              {m.status !== 'pending' && <img src={'/api/v1/media/' + m.id} alt={m.kind === 'avatar' ? t.editor.avatarAlt : t.editor.photoAlt}/>}
              <p className="small">{m.kind === 'avatar' ? t.editor.avatarWord : t.editor.photoWord} · {t.status[m.status] || m.status}</p>
              <button className="outline" onClick={() => void run(async () => {await api.request('/media/' + m.id, 'DELETE', {}); await refreshMedia(); notify(t.editor.photoRemoved);})}>{t.editor.removePhoto}</button>
            </div>)}</div>
          </fieldset>
        </section>
        <section className="form-card spaced">
          <h2>{t.editor.visibilityTitle}</h2>
          <p className="small">{t.editor.visibilityNote}</p>
          <div className="info-banner">
            {isPublished ? t.editor.publishedBanner(me.version) : t.editor.unpublishedBanner(t.status[me.visibility] || me.visibility)}
          </div>
          <div className="button-row">
            <button disabled={busy || isPublished} className="primary" onClick={() => void saveAndPublish()}>
              {isPublished ? t.editor.publishedButton : (dirty || !me.user_information_exists) ? t.editor.publishSaveAndGo : t.editor.publish}
            </button>
            {me.visibility === 'published' && (
              <button disabled={busy} className="outline" onClick={() => void run(async () => {const fresh = await api.request<Me>('/me/profile/pause', 'POST', {}); setMe(fresh); notify(t.editor.paused);})}>{t.editor.pause}</button>
            )}
          </div>
        </section>
        <section className="account-controls">
          <h3>{t.editor.accountTitle}</h3>
          <p className="small">{t.editor.accountNote}</p>
          <button className="danger" disabled={busy} onClick={onDelete}>{t.editor.deleteAccount}</button>
        </section>
      </div>
      <aside className="preview-column">
        <p className="eyebrow">PROFILE PREVIEW</p>
        <ProfileCard profile={currentProfile} media={me.media} own/>
        <div className="mini-note"><strong>{t.editor.previewStrong}</strong>{t.editor.previewNote}</div>
        {dirty && <p className="small unsaved">{t.editor.unsaved}</p>}
      </aside>
    </div>
  </>;
}
