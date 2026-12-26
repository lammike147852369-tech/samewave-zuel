import type {Media, Profile} from '../lib/api';
import {signLabel, useI18n} from '../i18n';
import {Bubble} from './Bubble';

type Props = {profile: Profile & {id?: string; photos?: string[]}; media?: Media[]; own?: boolean; onOpen?: () => void; footer?: React.ReactNode};
/** Public profile card. It only ever receives public fields. */
export function ProfileCard({profile, media, own = false, onOpen, footer}: Props) {
  const {t} = useI18n();
  const photo = media?.find(m => m.kind === 'avatar' && ['processing', 'approved', 'rejected'].includes(m.status))?.id || profile.photos?.[0];
  const meta = [
    (!own || profile.country_visible) && profile.country,
    (!own || profile.zodiac_visible) && signLabel(profile.zodiac, t),
    profile.mbti,
    profile.major, profile.year,
  ].filter(Boolean).join(' · ');
  return <article className="person-card live-card">
    {photo && <img className="profile-cover" src={'/api/v1/media/' + photo} alt={own ? t.editor.avatarAlt : t.card.photoOf(profile.nickname || '')}/>}
    <div className="person-info">
      <div className="person-head">
        {!photo && <Bubble id={profile.id} name={profile.nickname}/>}
        <div>
          <span className="small">{own ? t.card.own : t.card.other}</span>
          <h3>{profile.nickname || t.card.nickname} {profile.age && <small>{profile.age}</small>}</h3>
        </div>
      </div>
      <p className="small profile-card-meta">{meta || t.card.metaEmpty}</p>
      <p className="profile-card-bio">{profile.bio || t.card.bioEmpty}</p>
      <div className="tags">{profile.interests?.map(tag => <span className="tag" key={tag}>{tag}</span>)}</div>
      {footer}
      {onOpen && <button className="outline" onClick={onOpen}>{t.card.open}</button>}
    </div>
  </article>;
}
