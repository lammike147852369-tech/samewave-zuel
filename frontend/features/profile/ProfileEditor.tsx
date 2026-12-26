import {useId, useRef, useState} from 'react';
import type {Me, PrivateProfile, Profile} from '../../lib/api';
import type {AppCtx} from '../../lib/app';
import {isApproved} from '../../lib/verification';
import {SIGN_VALUES, useI18n} from '../../i18n';
import {Bubble} from '../../components/Bubble';
import {ProfileCard} from '../../components/ProfileCard';
import {OnboardingWizard, type OnboardingResult} from './OnboardingWizard';
import type {ProfileDraft} from './useProfileDraft';

const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
const PHOTO_MAX_BYTES = 2 * 1024 * 1024;
const MBTI_VALUES = ['INTJ', 'INTP', 'ENTJ', 'ENTP', 'INFJ', 'INFP', 'ENFJ', 'ENFP', 'ISTJ', 'ISFJ', 'ESTJ', 'ESFJ', 'ISTP', 'ISFP', 'ESTP', 'ESFP'];

/** 3-mode profile experience:
 *  1) First-time inline 7-step guided onboarding (`!me.user_information_exists && !editing && !skipAutoGuide`)
 *  2) Clean Profile Homepage (`me.user_information_exists && !editing`)
 *  3) Dedicated `< 编辑资料` sub-view (`editing === true`) */
export function ProfileEditor({
  ctx,
  draft,
  onDelete,
  onEnterSquare,
}: {
  ctx: AppCtx;
  draft: ProfileDraft;
  onDelete: () => void;
  onEnterSquare?: () => void;
}) {
  const {t} = useI18n();
  const {api, busy, config, run, notify, adopt, setMe} = ctx;
  const me = ctx.me!;
  const {profile, setProfile, privateData, setPrivate, interests, setInterests, currentProfile} = draft;
  const [editing, setEditing] = useState(false);
  const [skipAutoGuide, setSkipAutoGuide] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardError, setWizardError] = useState('');
  const formId = useId();
  const avatarInputRef = useRef<HTMLInputElement>(null);

  const dirty = draft.isDirty(me);
  const approved = isApproved(me);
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

  const uploadSingleAvatar = async (file: File) => {
    await run(() => upload([file], 'avatar'));
  };

  const saveProfile = (returnHome = false) => run(async () => {
    adopt(await api.request<Me>('/me/user-information', me.user_information_exists ? 'PATCH' : 'POST', {version: me.version, profile: currentProfile, private: privateData}));
    if (returnHome) setEditing(false);
    notify(t.editor.saved);
  });

  const saveAndPublish = () => run(async () => {
    if (dirty || !me.user_information_exists) {
      const saved = await api.request<Me>('/me/user-information', me.user_information_exists ? 'PATCH' : 'POST', {version: me.version, profile: currentProfile, private: privateData});
      adopt(saved);
    }
    adopt(await api.request<Me>('/me/profile/publish', 'POST', {}));
    setEditing(false);
    notify(t.editor.published);
  });

  const completeWizard = async (result: OnboardingResult, closeModal: boolean) => {
    setWizardError('');
    const cleanTags = Array.from(new Set(result.interests.map(tag => tag.trim()).filter(Boolean))).slice(0, 20);
    const trimmedNick = result.nickname.trim();
    const ageNum = /^\d+$/.test(result.age.trim()) ? Number(result.age.trim()) : null;
    const nextProfile: Profile = {
      ...profile,
      nickname: trimmedNick,
      age: ageNum,
      major: result.major.trim(),
      year: result.year.trim(),
      bio: result.bio.trim(),
      mbti: result.mbti.trim().toUpperCase(),
      interests: cleanTags,
    };
    const nextPrivate: PrivateProfile = {
      ...privateData,
      student_id: result.studentId.trim(),
      whatsapp: result.wechat.trim(),
      instagram: result.douyin.trim(),
    };
    setProfile(nextProfile);
    setPrivate(nextPrivate);
    setInterests(cleanTags.join('，'));
    if (!trimmedNick || !ageNum || ageNum < 1 || ageNum > 120) {
      setWizardError(t.wizard.needBasic);
      return;
    }
    await run(async () => {
      try {
        const saved = await api.request<Me>(
          '/me/user-information',
          me.user_information_exists ? 'PATCH' : 'POST',
          {version: me.version, profile: nextProfile, private: nextPrivate},
        );
        adopt(saved);
        if (closeModal) setWizardOpen(false);
        notify(t.editor.saved);
        onEnterSquare?.();
      } catch (e) {
        setWizardError(e instanceof Error ? e.message : t.genericError);
        throw e;
      }
    });
  };

  const isPublished = me.visibility === 'published' && !dirty;
  const avatarId = me.media.find(m => m.kind === 'avatar' && ['processing', 'approved', 'rejected'].includes(m.status))?.id;
  const activeMediaCount = me.media.filter(m => m.status !== 'deleted').length;
  const heroMeta = [t.profileHero.campusDefault, currentProfile.major, currentProfile.year, currentProfile.mbti].filter(Boolean).join(' · ');

  const openModalWizard = () => {
    setWizardError('');
    setWizardOpen(true);
  };

  const wizardSharedProps = {
    initialNickname: profile.nickname || '',
    initialAge: profile.age !== undefined && profile.age !== null ? String(profile.age) : '',
    initialMajor: profile.major || '',
    initialYear: profile.year || '',
    initialBio: profile.bio || '',
    initialStudentId: privateData.student_id || '',
    initialWechat: privateData.whatsapp || '',
    initialDouyin: privateData.instagram || '',
    initialTags: currentProfile.interests,
    initialMbti: profile.mbti || '',
    avatarId,
    userId: me.user.id,
    onUploadAvatar: uploadSingleAvatar,
    avatarBusy: busy,
    canSaveAndEnter: true,
    busy,
    error: wizardError,
  };

  // Mode 1: First-time guided inline onboarding (01 / 07 -> 07 / 07)
  if (!me.user_information_exists && !editing && !skipAutoGuide) {
    return <>
      <div className="info-banner">
        {t.editor.verification(t.status[me.verification.status] || me.verification.status)}
        {!config?.minimum_age ? t.editor.noAge : ''}{!config?.verification_policy_configured ? t.editor.noPolicy : ''}
      </div>
      <OnboardingWizard
        mode="page"
        initialStep={0}
        {...wizardSharedProps}
        onSwitchToForm={() => {
          setWizardError('');
          setSkipAutoGuide(true);
          setEditing(true);
        }}
        onComplete={result => completeWizard(result, false)}
      />
    </>;
  }

  const field = (name: keyof Profile, label: string, required = false, maxLength = 50) =>
    <label className="field" key={name}><span>{label}</span>
      <input name={name} required={required} maxLength={maxLength} value={String(profile[name] ?? '')} onChange={e => update(name, e.target.value)}/>
    </label>;
  const fileInput = (label: string, kind: 'avatar' | 'photo') =>
    <label className="field"><span>{label}</span>
      <input type="file" multiple={kind === 'photo'} accept={PHOTO_TYPES.join(',')}
        onChange={e => {const files = Array.from(e.target.files || []); e.target.value = ''; void run(() => upload(files, kind));}}/>
    </label>;
  const privateFields = [
    ['student_id', t.editor.studentId, 40, ''],
    ['whatsapp', t.editor.whatsapp, 30, t.editor.whatsappPlaceholder],
    ['instagram', t.editor.instagram, 30, t.editor.instagramPlaceholder],
  ] as const;

  const modalWizard = wizardOpen && (
    <OnboardingWizard
      mode="modal"
      initialStep={1}
      {...wizardSharedProps}
      onClose={() => {
        setWizardError('');
        setWizardOpen(false);
      }}
      onComplete={result => completeWizard(result, true)}
    />
  );

  // Mode 3: Dedicated `< 编辑资料` sub-view
  if (editing) {
    return <>
      <div className="edit-topbar">
        <button
          type="button"
          className="edit-back-btn outline"
          disabled={busy}
          onClick={() => {
            setEditing(false);
            if (!me.user_information_exists) setSkipAutoGuide(false);
          }}
        >
          {t.profileHero.backHome}
        </button>
        <h2 className="edit-topbar-title">{t.profileHero.editHeading}</h2>
        <button type="submit" form={formId} disabled={busy} className="edit-save-btn primary">
          {t.editor.save}
        </button>
      </div>

      <form id={formId} onSubmit={e => {e.preventDefault(); void saveProfile(true);}}>
        <fieldset disabled={busy} className="edit-card-rows">
          <section className="form-card edit-card-section">
            <span className="step-label">YOUR PROFILE</span>
            <h3>{t.editor.heading}</h3>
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
                  {MBTI_VALUES.map(value => (
                    <option key={value} value={value}>{value}</option>
                  ))}
                </select>
              </label>
            </div>

            <div className="field">
              <label htmlFor={`${formId}-major`}><span>{t.editor.major}</span></label>
              <input id={`${formId}-major`} name="major" maxLength={80} value={String(profile.major ?? '')} onChange={e => update('major', e.target.value)}/>
              <div className="wizard-chip-grid">
                {t.wizard.colleges.map(college => {
                  const active = profile.major === college;
                  return (
                    <button
                      key={college}
                      type="button"
                      aria-pressed={active}
                      className={'wizard-choice-chip' + (active ? ' selected' : '')}
                      onClick={() => update('major', active ? '' : college)}
                    >
                      {college}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="field">
              <label htmlFor={`${formId}-year`}><span>{t.editor.year}</span></label>
              <input id={`${formId}-year`} name="year" maxLength={20} value={String(profile.year ?? '')} onChange={e => update('year', e.target.value)}/>
              <div className="wizard-chip-grid">
                {t.wizard.years.map(option => {
                  const active = profile.year === option;
                  return (
                    <button
                      key={option}
                      type="button"
                      aria-pressed={active}
                      className={'wizard-choice-chip' + (active ? ' selected' : '')}
                      onClick={() => update('year', active ? '' : option)}
                    >
                      {option}
                    </button>
                  );
                })}
              </div>
            </div>

            <label className="field"><span>{t.editor.bio}</span>
              <textarea maxLength={500} rows={3} value={profile.bio || ''} onChange={e => update('bio', e.target.value)} placeholder={t.editor.bioPlaceholder}/>
            </label>
          </section>

          <section className="form-card edit-card-section">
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
              <div className="button-row">
                <button type="button" className="outline" onClick={openModalWizard}>{t.profileHero.reopenGuide}</button>
              </div>
              <p className="small">{t.editor.interestsHint}</p>
            </div>
          </section>

          <section className="form-card edit-card-section">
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
              <button type="button" disabled={busy || isPublished} className="outline" onClick={() => void saveAndPublish()}>
                {isPublished ? t.editor.publishedButton : (dirty || !me.user_information_exists) ? t.editor.publishSaveAndGo : t.editor.publish}
              </button>
            </div>
          </section>
        </fieldset>
      </form>
      {modalWizard}
    </>;
  }

  // Mode 2: Clean Profile Homepage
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

    <section className="profile-hero-card" aria-label={t.profileHero.eyebrow}>
      <div className="profile-wave-banner" aria-hidden="true"/>
      <div className="profile-hero-top">
        <div className="profile-hero-avatar">
          <input
            ref={avatarInputRef}
            type="file"
            accept={PHOTO_TYPES.join(',')}
            hidden
            onChange={e => {
              const file = e.target.files?.[0];
              e.target.value = '';
              if (file) void uploadSingleAvatar(file);
            }}
          />
          <button
            type="button"
            className="wizard-avatar-btn"
            aria-label={t.editor.avatarAlt}
            disabled={busy}
            onClick={() => avatarInputRef.current?.click()}
          >
            <Bubble id={me.user.id} name={currentProfile.nickname} photo={avatarId} size="big" alt={t.editor.avatarAlt}/>
          </button>
          <span className={'profile-online-badge ' + (approved ? 'online' : 'pending')}>
            <span className="dot" aria-hidden="true"/>
            {approved ? t.profileHero.online : t.profileHero.pending}
          </span>
        </div>
        <button type="button" className="profile-hero-edit outline" onClick={() => setEditing(true)}>
          ✎ {t.profileHero.editBtn}
        </button>
      </div>
      <p className="eyebrow">{t.profileHero.eyebrow}</p>
      <h2 className="profile-hero-name">
        {currentProfile.nickname || t.card.nickname}
        {currentProfile.age ? <small> {currentProfile.age}</small> : null}
      </h2>
      <p className="profile-meta-pill">{heroMeta}</p>
      {currentProfile.bio && <p className="profile-card-bio">{currentProfile.bio}</p>}
      <div className="profile-stats">
        <div>
          <strong>{currentProfile.interests.length}</strong>
          <span>{t.profileHero.statTags}</span>
        </div>
        <div>
          <strong>{activeMediaCount}</strong>
          <span>{t.profileHero.statPhotos}</span>
        </div>
        <div>
          <strong>{me.version}</strong>
          <span>{t.profileHero.statVersion}</span>
        </div>
      </div>
      <div className="profile-hero-tags">
        {currentProfile.interests.map(tag => (
          <span className="profile-tag-pill" key={tag}>{tag}</span>
        ))}
        <button type="button" className="profile-tag-add" disabled={busy} onClick={openModalWizard}>
          {t.profileHero.addTag}
        </button>
        <button type="button" className="profile-tag-add outline" disabled={busy} onClick={openModalWizard}>
          {t.profileHero.reopenGuide}
        </button>
      </div>
      <details className="profile-private-details">
        <summary>{t.profileHero.privateDetails}</summary>
        <div className="edit-card-rows">
          <p className="small">
            {t.editor.studentId}：{privateData.student_id ? t.profileHero.setLabel : t.profileHero.unsetLabel}
          </p>
          <p className="small">
            {t.editor.whatsapp}：{privateData.whatsapp ? t.profileHero.setLabel : t.profileHero.unsetLabel}
          </p>
          <p className="small">
            {t.editor.instagram}：{privateData.instagram ? t.profileHero.setLabel : t.profileHero.unsetLabel}
          </p>
        </div>
      </details>
    </section>

    <div className="editor-layout">
      <div>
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

    {modalWizard}
  </>;
}
