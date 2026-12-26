'use client';
import {useEffect, useId, useRef, useState} from 'react';
import {useI18n} from '../../i18n';
import {Bubble} from '../../components/Bubble';

const MAX_TAGS = 20;
const MAX_TAG_LENGTH = 30;
const QUICK_AGES = [18, 19, 20, 21, 22, 23, 24];

type TagItem = {value: string; en: string};
type TagGroup = {id: string; zh: string; en: string; items: TagItem[]};
type CardStep = {kind: 'card'; labelZh: string; labelEn: string};
type TagStep = {
  kind: 'tags';
  labelZh: string;
  labelEn: string;
  eyebrow: string;
  titleZh: string;
  titleEn: string;
  subZh: string;
  subEn: string;
  groups: TagGroup[];
};
type MbtiStep = {
  kind: 'mbti';
  labelZh: string;
  labelEn: string;
  eyebrow: string;
  titleZh: string;
  titleEn: string;
  subZh: string;
  subEn: string;
};
type WizardStep = CardStep | TagStep | MbtiStep;

const STEPS: WizardStep[] = [
  {
    kind: 'card',
    labelZh: '基础名片',
    labelEn: 'Campus card',
  },
  {
    kind: 'tags',
    labelZh: '出场人设',
    labelEn: 'First impressions',
    eyebrow: 'FIRST IMPRESSIONS',
    titleZh: '刚认识时，你是哪一派？',
    titleEn: "When we first meet, what's your vibe?",
    subZh: '挑几个像你的样子，让别人更容易开口。',
    subEn: "Pick a few that sound like you so it's easier to say hello.",
    groups: [
      {
        id: 'group',
        zh: '01 刚进新群',
        en: '01 New group chat',
        items: [
          {value: '慢热观察员', en: 'Quiet observer'},
          {value: '气氛组', en: 'Vibe maker'},
          {value: '先打招呼', en: 'Says hi first'},
          {value: '擅长接梗', en: 'Quick with jokes'},
          {value: '话题发起人', en: 'Topic starter'},
          {value: '熟了话多', en: 'Talkative once close'},
        ],
      },
      {
        id: 'outing',
        zh: '02 一起出门',
        en: '02 Going out together',
        items: [
          {value: '随手拍担当', en: 'Photo taker'},
          {value: '负责带路', en: 'Navigator'},
          {value: '发起饭局', en: 'Dinner organizer'},
          {value: '攻略达人', en: 'Plan maker'},
          {value: '准点集合', en: 'Always on time'},
          {value: '负责点菜', en: 'Menu picker'},
        ],
      },
      {
        id: 'campus',
        zh: '03 在校园里',
        en: '03 Around campus',
        items: [
          {value: '图书馆常驻', en: 'Library regular'},
          {value: '社团达人', en: 'Club regular'},
          {value: '操场夜跑', en: 'Night runner'},
          {value: '咖啡续命', en: 'Coffee powered'},
          {value: '干饭先驱', en: 'Canteen scout'},
          {value: '早八特种兵', en: '8 a.m. survivor'},
        ],
      },
    ],
  },
  {
    kind: 'tags',
    labelZh: '日常爱好',
    labelEn: 'Daily hobbies',
    eyebrow: 'DAILY HOBBIES',
    titleZh: '课余时间，你最常沉浸在什么里？',
    titleEn: 'Outside class, what do you lose track of time doing?',
    subZh: '选几个你真正喜欢的爱好，更容易遇到同频同学。',
    subEn: 'Choose hobbies you genuinely love to find classmates on your wave.',
    groups: [
      {
        id: 'sports',
        zh: '01 运动与户外',
        en: '01 Sports & outdoors',
        items: [
          {value: '足球', en: 'Football'},
          {value: '羽毛球', en: 'Badminton'},
          {value: '徒步', en: 'Hiking'},
          {value: '骑行', en: 'Cycling'},
          {value: '游泳', en: 'Swimming'},
          {value: '滑板', en: 'Skateboarding'},
        ],
      },
      {
        id: 'arts',
        zh: '02 文艺与创作',
        en: '02 Arts & culture',
        items: [
          {value: '胶片摄影', en: 'Film photography'},
          {value: '独立音乐', en: 'Indie music'},
          {value: '阅读', en: 'Reading'},
          {value: '绘画', en: 'Drawing'},
          {value: '看展', en: 'Exhibitions'},
          {value: '观鸟', en: 'Birdwatching'},
        ],
      },
      {
        id: 'daily',
        zh: '03 桌面与日常',
        en: '03 Tabletop & everyday',
        items: [
          {value: '桌游', en: 'Board games'},
          {value: '咖啡', en: 'Coffee'},
          {value: '烹饪', en: 'Cooking'},
          {value: '电影', en: 'Movies'},
          {value: '播客', en: 'Podcasts'},
          {value: '黑胶唱片', en: 'Vinyl records'},
        ],
      },
    ],
  },
  {
    kind: 'tags',
    labelZh: '灵魂特质',
    labelEn: 'Little traits',
    eyebrow: 'LITTLE TRAITS',
    titleZh: '熟悉你的人会怎么说？',
    titleEn: 'How would close friends describe you?',
    subZh: '想想朋友真的说过的那句话。',
    subEn: 'Think of the things friends have actually said about you.',
    groups: [
      {
        id: 'people',
        zh: '01 和人相处',
        en: '01 With people',
        items: [
          {value: '愿意倾听', en: 'Good listener'},
          {value: '善于共情', en: 'Empathetic'},
          {value: '有话直说', en: 'Straightforward'},
          {value: '容易被逗笑', en: 'Easy to laugh'},
          {value: '记得小细节', en: 'Notices small details'},
          {value: '很会夸人', en: 'Warm complimenter'},
        ],
      },
      {
        id: 'habits',
        zh: '02 做事习惯',
        en: '02 How you do things',
        items: [
          {value: '说到做到', en: 'Keeps promises'},
          {value: '喜欢计划', en: 'Likes planning'},
          {value: '随遇而安', en: 'Go with the flow'},
          {value: '慢慢打磨', en: 'Careful crafter'},
          {value: '遇事冷静', en: 'Calm under pressure'},
          {value: '爱做笔记', en: 'Note taker'},
        ],
      },
      {
        id: 'inner',
        zh: '03 内心偏好',
        en: '03 Inside out',
        items: [
          {value: '享受独处', en: 'Enjoys solo time'},
          {value: '好奇心强', en: 'Curious mind'},
          {value: '慢热真诚', en: 'Slow & sincere'},
          {value: '热爱探索', en: 'Loves exploring'},
          {value: '仪式感', en: 'Loves little rituals'},
          {value: '乐观派', en: 'Optimistic'},
        ],
      },
    ],
  },
  {
    kind: 'tags',
    labelZh: '雷区绕走',
    labelEn: 'Personal boundaries',
    eyebrow: 'PERSONAL BOUNDARIES',
    titleZh: '哪些事，你会介意？',
    titleEn: 'What matters most for your comfort?',
    subZh: '只选你在意的。这一步不填也可以继续。',
    subEn: 'Only pick what matters to you. You can skip this step anytime.',
    groups: [
      {
        id: 'chat',
        zh: '01 聊天习惯',
        en: '01 Chat habits',
        items: [
          {value: '别催回复', en: 'No rushing replies'},
          {value: '语音前先问', en: 'Ask before voice notes'},
          {value: '不爱连环问', en: 'No rapid-fire questions'},
          {value: '深夜不来电', en: 'No late-night calls'},
          {value: '不强求秒回', en: 'Okay with slow replies'},
          {value: '别连续刷屏', en: 'No message flooding'},
        ],
      },
      {
        id: 'privacy',
        zh: '02 隐私边界',
        en: '02 Privacy boundaries',
        items: [
          {value: '合照先问', en: 'Ask before group photos'},
          {value: '别转发聊天', en: 'Do not forward chats'},
          {value: '不打听住址', en: 'Keep address private'},
          {value: '不代发动态', en: 'Do not post for me'},
          {value: '先别问真名', en: 'No real name right away'},
          {value: '不追问感情史', en: 'No dating history talk'},
        ],
      },
      {
        id: 'meet',
        zh: '03 见面相处',
        en: '03 Meeting in person',
        items: [
          {value: '守时重要', en: 'Be punctual'},
          {value: '尊重AA', en: 'Split bills fairly'},
          {value: '不抽烟味', en: 'Smoke-free'},
          {value: '公共场所见', en: 'Meet in public'},
          {value: '保持距离感', en: 'Personal space'},
          {value: '提前约时间', en: 'Plan ahead'},
        ],
      },
    ],
  },
  {
    kind: 'tags',
    labelZh: '社交心愿',
    labelEn: 'Campus connections',
    eyebrow: 'CAMPUS CONNECTIONS',
    titleZh: '想找个人，一起做什么？',
    titleEn: 'What would you like to do with someone?',
    subZh: '从下周就能约的一件小事开始。',
    subEn: 'Start with something small you could plan for next week.',
    groups: [
      {
        id: 'buddy',
        zh: '01 找个日常搭子',
        en: '01 Everyday buddy',
        items: [
          {value: '约饭搭子', en: 'Meal buddy'},
          {value: '自习搭子', en: 'Study buddy'},
          {value: '课后散步', en: 'After-class walk'},
          {value: '一起练口语', en: 'Speaking practice'},
          {value: '期末复习', en: 'Finals prep'},
          {value: '互相叫早', en: 'Morning wake-up'},
        ],
      },
      {
        id: 'activity',
        zh: '02 约一场活动',
        en: '02 Plan an outing',
        items: [
          {value: '周末踢球', en: 'Weekend football'},
          {value: '凑桌游局', en: 'Board game night'},
          {value: '看场电影', en: 'Catch a movie'},
          {value: '去听演出', en: 'Live gig'},
          {value: '约场羽毛球', en: 'Badminton match'},
          {value: '校园拍照', en: 'Campus photo walk'},
        ],
      },
      {
        id: 'slow',
        zh: '03 慢慢认识',
        en: '03 Take it slow',
        items: [
          {value: '线下聊天', en: 'Coffee chat'},
          {value: '逛展探店', en: 'Galleries & cafes'},
          {value: '分享歌单', en: 'Swap playlists'},
          {value: '交换书单', en: 'Swap reading lists'},
          {value: '探索武汉', en: 'Explore Wuhan'},
          {value: '结交新朋友', en: 'Make new friends'},
        ],
      },
    ],
  },
  {
    kind: 'mbti',
    labelZh: 'MBTI',
    labelEn: 'MBTI',
    eyebrow: 'PERSONALITY TYPE',
    titleZh: '你的 MBTI 是哪一种？',
    titleEn: "What's your MBTI type?",
    subZh: '知道就选一个，还没测过也能直接进广场。',
    subEn: 'Pick one if you know it, or head straight to the Square.',
  },
];

const MBTI_TYPES: Array<{code: string; zh: string; en: string}> = [
  {code: 'INTJ', zh: '建筑师', en: 'Architect'},
  {code: 'INTP', zh: '逻辑学家', en: 'Logician'},
  {code: 'ENTJ', zh: '指挥官', en: 'Commander'},
  {code: 'ENTP', zh: '辩论家', en: 'Debater'},
  {code: 'INFJ', zh: '提倡者', en: 'Advocate'},
  {code: 'INFP', zh: '调停者', en: 'Mediator'},
  {code: 'ENFJ', zh: '主人公', en: 'Protagonist'},
  {code: 'ENFP', zh: '竞选者', en: 'Campaigner'},
  {code: 'ISTJ', zh: '物流师', en: 'Logistician'},
  {code: 'ISFJ', zh: '守卫者', en: 'Defender'},
  {code: 'ESTJ', zh: '总经理', en: 'Executive'},
  {code: 'ESFJ', zh: '执政官', en: 'Consul'},
  {code: 'ISTP', zh: '鉴赏家', en: 'Virtuoso'},
  {code: 'ISFP', zh: '探险家', en: 'Adventurer'},
  {code: 'ESTP', zh: '企业家', en: 'Entrepreneur'},
  {code: 'ESFP', zh: '表演者', en: 'Performer'},
];

const TAG_LABEL_EN = new Map<string, string>(
  STEPS.flatMap(step =>
    step.kind === 'tags'
      ? step.groups.flatMap(group => group.items.map(item => [item.value, item.en] as const))
      : [],
  ),
);

const normalizeTagList = (tags: string[]) =>
  Array.from(new Set(tags.map(tag => tag.trim()).filter(Boolean))).slice(0, MAX_TAGS);

function parseValidAge(raw: string): number | null {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const n = Number(trimmed);
  return Number.isInteger(n) && n >= 1 && n <= 120 ? n : null;
}

export type OnboardingResult = {
  nickname: string;
  age: string;
  major: string;
  year: string;
  bio: string;
  studentId: string;
  wechat: string;
  douyin: string;
  interests: string[];
  mbti: string;
};

type Props = {
  mode?: 'modal' | 'page';
  initialStep?: number;
  initialNickname?: string;
  initialAge?: string;
  initialMajor?: string;
  initialYear?: string;
  initialBio?: string;
  initialStudentId?: string;
  initialWechat?: string;
  initialDouyin?: string;
  initialTags: string[];
  initialMbti?: string;
  avatarId?: string;
  avatarUrl?: string;
  userId?: string;
  onUploadAvatar?: (file: File) => Promise<void> | void;
  avatarBusy?: boolean;
  canSaveAndEnter?: boolean;
  busy?: boolean;
  error?: string;
  onClose?: () => void;
  onSwitchToForm?: () => void;
  onComplete: (result: OnboardingResult) => Promise<void> | void;
};

/** 7-step guided onboarding flow (01 / 07 -> 07 / 07). Supports inline `page` mode and accessible `modal` mode. */
export function OnboardingWizard({
  mode = 'modal',
  initialStep = 0,
  initialNickname = '',
  initialAge = '',
  initialMajor = '',
  initialYear = '',
  initialBio = '',
  initialStudentId = '',
  initialWechat = '',
  initialDouyin = '',
  initialTags,
  initialMbti = '',
  avatarId,
  avatarUrl,
  userId,
  onUploadAvatar,
  avatarBusy = false,
  canSaveAndEnter = true,
  busy = false,
  error = '',
  onClose,
  onSwitchToForm,
  onComplete,
}: Props) {
  const {t, lang} = useI18n();
  const isEn = lang === 'en';
  const isModal = mode === 'modal';
  const uid = useId();
  const nicknameId = `${uid}-nickname`;
  const ageId = `${uid}-age`;
  const majorId = `${uid}-major`;
  const yearId = `${uid}-year`;
  const bioId = `${uid}-bio`;
  const studentIdInputId = `${uid}-student-id`;
  const wechatId = `${uid}-wechat`;
  const douyinId = `${uid}-douyin`;

  const [step, setStep] = useState(() => Math.min(Math.max(initialStep, 0), STEPS.length - 1));
  const [nickname, setNickname] = useState(initialNickname);
  const [age, setAge] = useState(initialAge);
  const [major, setMajor] = useState(initialMajor);
  const [year, setYear] = useState(initialYear);
  const [bio, setBio] = useState(initialBio);
  const [studentId, setStudentId] = useState(initialStudentId);
  const [wechat, setWechat] = useState(initialWechat);
  const [douyin, setDouyin] = useState(initialDouyin);
  const [selected, setSelected] = useState<string[]>(() => normalizeTagList(initialTags));
  const [mbti, setMbti] = useState(() => initialMbti.trim().toUpperCase());
  const [customInput, setCustomInput] = useState('');
  const [limitNotice, setLimitNotice] = useState(false);
  const [localError, setLocalError] = useState('');

  const dialogRef = useRef<HTMLElement>(null);
  const avatarInputRef = useRef<HTMLInputElement>(null);
  const nicknameRef = useRef<HTMLInputElement>(null);
  const busyRef = useRef(busy);
  busyRef.current = busy;
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!isModal) return;
    const previous = document.activeElement as HTMLElement | null;
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialogRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busyRef.current) {
        event.preventDefault();
        onCloseRef.current?.();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = Array.from(
        dialogRef.current?.querySelectorAll<HTMLElement>(
          'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [href]',
        ) || [],
      );
      const first = items[0];
      const last = items[items.length - 1];
      if (!first) {
        event.preventDefault();
        return;
      }
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialogRef.current)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialogRef.current)) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = oldOverflow;
      previous?.focus();
    };
  }, [isModal]);

  const current = STEPS[step];
  const atLimit = selected.length >= MAX_TAGS;
  const stepCode = `${String(step + 1).padStart(2, '0')} / ${String(STEPS.length).padStart(2, '0')}`;
  const validAge = parseValidAge(age);
  const displayError = localError || error;

  function validateBasics(): boolean {
    if (!nickname.trim() || validAge === null) {
      setLocalError(t.wizard.needBasic);
      return false;
    }
    setLocalError('');
    return true;
  }

  function stepAge(delta: number) {
    const base = validAge ?? 20;
    const next = Math.min(120, Math.max(1, base + delta));
    setAge(String(next));
    if (localError) setLocalError('');
  }

  function toggleTag(value: string) {
    setSelected(prev => {
      if (prev.includes(value)) {
        setLimitNotice(false);
        return prev.filter(item => item !== value);
      }
      if (prev.length >= MAX_TAGS) {
        setLimitNotice(true);
        return prev;
      }
      setLimitNotice(false);
      return [...prev, value];
    });
  }

  function addCustomTag() {
    const clean = customInput.trim().slice(0, MAX_TAG_LENGTH);
    if (!clean) return;
    if (selected.includes(clean)) {
      setCustomInput('');
      setLimitNotice(false);
      return;
    }
    if (selected.length >= MAX_TAGS) {
      setLimitNotice(true);
      return;
    }
    setSelected(prev => [...prev, clean]);
    setCustomInput('');
    setLimitNotice(false);
  }

  async function submitFinish() {
    if (!validateBasics()) {
      setStep(0);
      nicknameRef.current?.focus();
      return;
    }
    await onComplete({
      nickname: nickname.trim(),
      age: String(validAge),
      major: major.trim(),
      year: year.trim(),
      bio: bio.trim(),
      studentId: studentId.trim(),
      wechat: wechat.trim(),
      douyin: douyin.trim(),
      interests: selected,
      mbti,
    });
  }

  function handleSkip() {
    if (step === 0) {
      if (!validateBasics()) return;
      setStep(1);
      return;
    }
    if (step < STEPS.length - 1) {
      setLocalError('');
      setStep(s => s + 1);
      return;
    }
    void submitFinish();
  }

  function handleNext() {
    if (step === 0) {
      if (!validateBasics()) return;
      setStep(1);
      return;
    }
    if (step < STEPS.length - 1) {
      setLocalError('');
      setStep(s => s + 1);
      return;
    }
    void submitFinish();
  }

  const labelOf = (value: string) => (isEn ? TAG_LABEL_EN.get(value) || value : value);

  const shellContent = (
    <section
      ref={isModal ? dialogRef : undefined}
      tabIndex={isModal ? -1 : undefined}
      className={isModal ? 'wizard-shell' : 'wizard-shell wizard-inline'}
      role={isModal ? 'dialog' : undefined}
      aria-modal={isModal ? true : undefined}
      aria-label={t.wizard.badge}
    >
      <div className="wizard-topbar">
        <div className="wizard-step-meta">
          <span className="pill">{t.wizard.badge}</span>
          <span className="wizard-step-count">
            {stepCode} · {isEn ? current.labelEn : current.labelZh}
          </span>
        </div>
        <div className="wizard-top-actions">
          {step > 0 && (
            <button type="button" className="outline" disabled={busy} onClick={handleSkip}>
              {t.wizard.skip}
            </button>
          )}
          {isModal && onClose && (
            <button type="button" className="outline" disabled={busy} onClick={onClose}>
              {t.wizard.close}
            </button>
          )}
        </div>
      </div>

      <div
        className="wizard-progress"
        role="progressbar"
        aria-label={t.wizard.badge}
        aria-valuemin={1}
        aria-valuemax={STEPS.length}
        aria-valuenow={step + 1}
      >
        {STEPS.map((item, index) => (
          <span
            key={item.labelEn}
            className={'wizard-progress-seg' + (index < step ? ' done' : index === step ? ' active' : '')}
          />
        ))}
      </div>

      {current.kind === 'card' ? (
        <>
          <div className="wizard-header">
            <p className="eyebrow">{t.wizard.cardEyebrow}</p>
            <h2>{t.wizard.cardTitle}</h2>
            <p className="subtitle">{t.wizard.cardSubtitle}</p>
          </div>

          <div className="wizard-body">
            {onUploadAvatar && (
              <div className="wizard-avatar-picker">
                <input
                  ref={avatarInputRef}
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={e => {
                    const file = e.target.files?.[0];
                    e.target.value = '';
                    if (file) void onUploadAvatar(file);
                  }}
                />
                <button
                  type="button"
                  className="wizard-avatar-btn"
                  disabled={busy || avatarBusy}
                  onClick={() => avatarInputRef.current?.click()}
                >
                  {avatarUrl ? (
                    <img src={avatarUrl} alt={t.editor.avatarAlt}/>
                  ) : (
                    <Bubble id={userId} name={nickname} photo={avatarId} size="big" alt={t.editor.avatarAlt}/>
                  )}
                </button>
                <span className="small">{t.wizard.avatarOptional}</span>
              </div>
            )}

            <label className="field" htmlFor={nicknameId}>
              <span>{t.editor.nickname}</span>
              <input
                ref={nicknameRef}
                id={nicknameId}
                type="text"
                required
                maxLength={30}
                disabled={busy}
                value={nickname}
                onChange={e => {
                  setNickname(e.target.value);
                  if (localError) setLocalError('');
                }}
              />
            </label>

            <div className="field">
              <label htmlFor={ageId}>
                <span>{t.editor.age}</span>
              </label>
              <div className="wizard-age-row">
                <button
                  type="button"
                  className="stepper-btn"
                  aria-label="-"
                  disabled={busy || (validAge !== null && validAge <= 1)}
                  onClick={() => stepAge(-1)}
                >
                  −
                </button>
                <input
                  id={ageId}
                  type="number"
                  min={1}
                  max={120}
                  required
                  disabled={busy}
                  value={age}
                  onChange={e => {
                    setAge(e.target.value);
                    if (localError) setLocalError('');
                  }}
                />
                <button
                  type="button"
                  className="stepper-btn"
                  aria-label="+"
                  disabled={busy || (validAge !== null && validAge >= 120)}
                  onClick={() => stepAge(1)}
                >
                  +
                </button>
              </div>
              <div className="wizard-age-pills" role="group" aria-label={t.wizard.ageQuickLabel}>
                {QUICK_AGES.map(value => {
                  const active = age.trim() === String(value);
                  return (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={active}
                      disabled={busy}
                      className={'wizard-age-pill' + (active ? ' is-selected' : '')}
                      onClick={() => {
                        setAge(String(value));
                        if (localError) setLocalError('');
                      }}
                    >
                      {value}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="field">
              <label htmlFor={majorId}>
                <span>{t.editor.major}</span>
              </label>
              <input
                id={majorId}
                type="text"
                maxLength={80}
                disabled={busy}
                value={major}
                onChange={e => setMajor(e.target.value)}
              />
              <div className="wizard-chip-grid">
                {t.wizard.colleges.map(college => {
                  const active = major === college;
                  return (
                    <button
                      key={college}
                      type="button"
                      aria-pressed={active}
                      disabled={busy}
                      className={'wizard-choice-chip' + (active ? ' selected' : '')}
                      onClick={() => setMajor(prev => (prev === college ? '' : college))}
                    >
                      {college}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="field">
              <label htmlFor={yearId}>
                <span>{t.editor.year}</span>
              </label>
              <input
                id={yearId}
                type="text"
                maxLength={20}
                disabled={busy}
                value={year}
                onChange={e => setYear(e.target.value)}
              />
              <div className="wizard-chip-grid">
                {t.wizard.years.map(option => {
                  const active = year === option;
                  return (
                    <button
                      key={option}
                      type="button"
                      aria-pressed={active}
                      disabled={busy}
                      className={'wizard-choice-chip' + (active ? ' selected' : '')}
                      onClick={() => setYear(prev => (prev === option ? '' : option))}
                    >
                      {option}
                    </button>
                  );
                })}
              </div>
            </div>

            {!isModal && onSwitchToForm && (
              <button type="button" className="wizard-switch-link" disabled={busy} onClick={onSwitchToForm}>
                {t.wizard.switchForm}
              </button>
            )}
          </div>
        </>
      ) : current.kind === 'tags' ? (
        <>
          <div className="wizard-header">
            <p className="eyebrow">
              {current.eyebrow} · {isEn ? current.labelEn : current.labelZh}
            </p>
            <h2>{isEn ? current.titleEn : current.titleZh}</h2>
            <p className="subtitle">{isEn ? current.subEn : current.subZh}</p>
          </div>

          <div className="wizard-body">
            <div className="wizard-count-row">
              <span className="small">{t.wizard.recommended}</span>
              <span className="pill" aria-live="polite">
                {t.wizard.selectedCount(selected.length, MAX_TAGS)}
              </span>
            </div>
            {limitNotice && (
              <p className="small unsaved" role="status">
                {isEn
                  ? `Up to ${MAX_TAGS} tags allowed. Deselect one to add another.`
                  : `最多可选择 ${MAX_TAGS} 个标签，先取消一个再继续添加。`}
              </p>
            )}
            {current.groups.map(group => (
              <div className="wizard-group" key={group.id}>
                <h3 className="wizard-group-title">{isEn ? group.en : group.zh}</h3>
                <div className="wizard-tags">
                  {group.items.map(item => {
                    const isSelected = selected.includes(item.value);
                    return (
                      <button
                        key={item.value}
                        type="button"
                        aria-pressed={isSelected}
                        disabled={busy || (!isSelected && atLimit)}
                        className={'wizard-tag' + (isSelected ? ' selected' : '')}
                        onClick={() => toggleTag(item.value)}
                      >
                        {isSelected ? '✓ ' : ''}
                        {labelOf(item.value)}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
            <form
              className="wizard-custom"
              onSubmit={e => {
                e.preventDefault();
                addCustomTag();
              }}
            >
              <input
                type="text"
                maxLength={MAX_TAG_LENGTH}
                value={customInput}
                disabled={busy}
                aria-label={t.wizard.customPlaceholder}
                placeholder={t.wizard.customPlaceholder}
                onChange={e => setCustomInput(e.target.value)}
              />
              <button
                type="submit"
                className="outline"
                disabled={busy || !customInput.trim() || (atLimit && !selected.includes(customInput.trim().slice(0, MAX_TAG_LENGTH)))}
              >
                {t.wizard.customAdd}
              </button>
            </form>
          </div>
        </>
      ) : (
        <>
          <div className="wizard-header">
            <p className="eyebrow">
              {current.eyebrow} · {isEn ? current.labelEn : current.labelZh}
            </p>
            <h2>{isEn ? current.titleEn : current.titleZh}</h2>
            <p className="subtitle">{isEn ? current.subEn : current.subZh}</p>
          </div>

          <div className="wizard-body">
            <div className="wizard-count-row">
              <span className="pill">{t.wizard.mbtiBadge}</span>
              <span className="small">
                {t.wizard.mbtiPick} · {t.wizard.mbtiHint}
              </span>
            </div>
            <div className="mbti-grid" role="group" aria-label={t.wizard.mbtiPick}>
              {MBTI_TYPES.map(item => {
                const isSelected = mbti === item.code;
                return (
                  <button
                    key={item.code}
                    type="button"
                    aria-pressed={isSelected}
                    disabled={busy}
                    className={'mbti-card' + (isSelected ? ' selected' : '')}
                    onClick={() => setMbti(prev => (prev === item.code ? '' : item.code))}
                  >
                    <strong>{item.code}</strong>
                    <span>{isEn ? item.en : item.zh}</span>
                  </button>
                );
              })}
            </div>

            <label className="field wizard-bio-field" htmlFor={bioId}>
              <span>{t.wizard.bioLabel}</span>
              <textarea
                id={bioId}
                maxLength={500}
                rows={3}
                disabled={busy}
                value={bio}
                placeholder={t.editor.bioPlaceholder}
                onChange={e => setBio(e.target.value)}
              />
            </label>

            <details className="wizard-private-details">
              <summary>{t.wizard.privateOptionalTitle}</summary>
              <div className="wizard-private-fields">
                <label className="field" htmlFor={studentIdInputId}>
                  <span>{t.editor.studentId}{t.editor.optional}</span>
                  <input
                    id={studentIdInputId}
                    type="text"
                    autoComplete="off"
                    maxLength={40}
                    disabled={busy}
                    value={studentId}
                    onChange={e => setStudentId(e.target.value)}
                  />
                </label>
                <label className="field" htmlFor={wechatId}>
                  <span>{t.editor.whatsapp}{t.editor.optional}</span>
                  <input
                    id={wechatId}
                    type="text"
                    autoComplete="off"
                    maxLength={30}
                    disabled={busy}
                    value={wechat}
                    placeholder={t.editor.whatsappPlaceholder}
                    onChange={e => setWechat(e.target.value)}
                  />
                </label>
                <label className="field" htmlFor={douyinId}>
                  <span>{t.editor.instagram}{t.editor.optional}</span>
                  <input
                    id={douyinId}
                    type="text"
                    autoComplete="off"
                    maxLength={30}
                    disabled={busy}
                    value={douyin}
                    placeholder={t.editor.instagramPlaceholder}
                    onChange={e => setDouyin(e.target.value)}
                  />
                </label>
              </div>
            </details>
          </div>
        </>
      )}

      {displayError && (
        <p className="wizard-error" role="alert">
          {displayError}
        </p>
      )}

      <div className="wizard-footer">
        <button
          type="button"
          className="wizard-back-btn"
          aria-label={t.wizard.back}
          disabled={step === 0 || busy}
          onClick={() => {
            setLocalError('');
            setStep(s => Math.max(0, s - 1));
          }}
        >
          &lt;
        </button>
        <button type="button" className="wizard-next-btn" disabled={busy} onClick={handleNext}>
          {step < STEPS.length - 1
            ? `${t.wizard.next} →`
            : `${canSaveAndEnter ? t.wizard.finishSave : t.wizard.finishApply} →`}
        </button>
      </div>
    </section>
  );

  if (!isModal) return shellContent;

  return (
    <div
      className="wizard-overlay"
      onClick={e => {
        if (e.target === e.currentTarget && !busy) onClose?.();
      }}
    >
      {shellContent}
    </div>
  );
}
