import {useState} from 'react';
import {ApiError, type Me} from '../../lib/api';
import type {AppCtx} from '../../lib/app';
import {useI18n} from '../../i18n';
import {OrbitFrame, ringPositions} from '../../components/Orbit';

type AuthMode = 'login' | 'register';

function normalizeStudentId(value: string): string {
  return value.normalize('NFKC').trim();
}

/** Student ID + password login and registration. */
export function LoginView({ctx, onLoggedIn}: {ctx: AppCtx; onLoggedIn: () => void}) {
  const {t} = useI18n();
  const {api, busy, config, run, notify, adopt} = ctx;
  const [mode, setMode] = useState<AuthMode>('login');
  const [studentId, setStudentId] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [formError, setFormError] = useState('');

  const switchMode = (next: AuthMode) => {
    setMode(next);
    setFormError('');
    setConfirmPassword('');
  };

  const submit = () => run(async () => {
    const cleanId = normalizeStudentId(studentId);
    setStudentId(cleanId);
    if (!/^[A-Za-z0-9_-]{1,40}$/.test(cleanId)) {
      setFormError(t.login.studentIdInvalid);
      return;
    }
    if (password.length < 6 || password.length > 128) {
      setFormError(t.login.passwordTooShort);
      return;
    }
    if (mode === 'register' && password !== confirmPassword) {
      setFormError(t.login.passwordMismatch);
      return;
    }
    setFormError('');
    try {
      const endpoint = mode === 'register' ? '/auth/register' : '/auth/login';
      const result = await api.request<{csrf: string}>(endpoint, 'POST', {student_id: cleanId, password});
      api.setSession(result.csrf);
      adopt(await api.request<Me>('/me'));
      setPassword('');
      setConfirmPassword('');
      onLoggedIn();
      notify(mode === 'register' ? t.login.registered : t.login.loggedIn);
    } catch (error) {
      if (error instanceof ApiError && (error.status === 400 || error.status === 401 || error.status === 403 || error.status === 409)) {
        setFormError(error.message);
        return;
      }
      throw error;
    }
  });

  const wordPositions = ringPositions([1, 2, 1, 2, 1, 2, 2]);
  return <div className="register-layout">
    <section className="register-intro">
      <p className="eyebrow">SAME CAMPUS. SAME WAVELENGTH.</p>
      <h1>{t.login.title1}<br/>{t.login.title2Before}<span className="highlight">{t.login.title2Highlight}</span>{t.login.title2After}</h1>
      <p className="intro-copy">{t.login.intro}</p>
      <OrbitFrame centre="∿">
        {t.popular.slice(0, 7).map((word, i) => <span key={word} className="orbit-word tag" style={wordPositions[i]!}>{word}</span>)}
      </OrbitFrame>
      <div className="intro-points">{t.login.points.map(point => <p key={point}>{point}</p>)}</div>
    </section>
    <section className="form-card">
      <span className="step-label">FIRST, SAY HELLO</span>
      <h2>{t.login.heading}</h2>
      <p className="small">{t.login.explain}</p>
      <div className="segmented" role="tablist" aria-label={t.nav.login} style={{marginBottom: '1rem'}}>
        {(['login', 'register'] as const).map(key => (
          <button key={key} type="button" role="tab" aria-selected={mode === key}
            className={mode === key ? 'active' : ''} onClick={() => switchMode(key)}>
            {t.login.tabs[key]}
          </button>
        ))}
      </div>
      <form onSubmit={e => {e.preventDefault(); void submit();}}>
        <fieldset disabled={busy || !config}>
          <label className="field"><span>{t.login.studentId}</span>
            <input type="text" name="student_id" autoComplete="username" autoCapitalize="none" spellCheck={false}
              placeholder={t.login.studentIdPlaceholder} required maxLength={40} value={studentId}
              aria-invalid={formError ? true : undefined} aria-describedby={formError ? 'auth-error' : undefined}
              onChange={e => {setStudentId(e.target.value); setFormError('');}}/>
          </label>
          <label className="field"><span>{t.login.password}</span>
            <input type="password" name="password"
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              placeholder={t.login.passwordPlaceholder} required minLength={6} maxLength={128} value={password}
              onChange={e => {setPassword(e.target.value); setFormError('');}}/>
          </label>
          {mode === 'register' && (
            <label className="field"><span>{t.login.confirmPassword}</span>
              <input type="password" name="confirm_password" autoComplete="new-password"
                placeholder={t.login.confirmPasswordPlaceholder} required minLength={6} maxLength={128} value={confirmPassword}
                onChange={e => {setConfirmPassword(e.target.value); setFormError('');}}/>
            </label>
          )}
          {formError && <p id="auth-error" className="field-error" role="alert">{formError}</p>}
          <button className="primary wide" type="submit">
            {mode === 'register' ? t.login.submitRegister : t.login.submitLogin}
          </button>
        </fieldset>
      </form>
      <p className="small footer-note">{t.login.privacy}</p>
    </section>
  </div>;
}
