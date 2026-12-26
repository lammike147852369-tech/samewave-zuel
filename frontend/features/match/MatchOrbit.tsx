import type {Suggestion} from '../../lib/api';
import {useI18n} from '../../i18n';
import {initialOf} from '../../lib/avatar';
import {Bubble} from '../../components/Bubble';
import {fillRings, OrbitFrame, ringPositions} from '../../components/Orbit';

/** Classmates float around you: the more interests you share, the closer they are. */
export function MatchOrbit({people, myName, onOpen}: {people: Suggestion[]; myName?: string; onOpen: (person: Suggestion) => void}) {
  const {t} = useI18n();
  const rings = fillRings(people.map(p => p.shared_interests.length >= 2 ? 0 : p.shared_interests.length === 1 ? 1 : 2));
  const positions = ringPositions(rings);
  return <>
    <OrbitFrame centre={<span className="planet-core orbit-planet-core" aria-hidden="true">{initialOf(myName)}</span>} label={t.match.orbitLabel}>
      {people.map((p, i) => positions[i] && <button key={p.id} className="orbit-item" style={positions[i]!} onClick={() => onOpen(p)}
        aria-label={t.match.orbitPerson(p.nickname || '', p.shared_interests.length)}>
        <Bubble id={p.id} name={p.nickname} photo={p.photos?.[0]} size={rings[i] === 0 ? 'big' : rings[i] === 2 ? 'small' : undefined} same={p.shared_interests.length > 0}/>
        <span className="name" aria-hidden="true">{p.nickname}</span>
      </button>)}
    </OrbitFrame>
    <p className="orbit-caption">{t.match.orbitCaption}</p>
  </>;
}
