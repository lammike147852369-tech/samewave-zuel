import type {Me} from '../../lib/api';
import type {AppCtx} from '../../lib/app';
import {waitingReason} from '../../lib/verification';
import {useI18n} from '../../i18n';

/**
 * Shown after sign-in until the owner approves the school email (owner-confirmed 2026-12-10).
 * Step 1 sign in, step 2 wait here, step 3 fill in the profile. Nothing else opens before approval.
 */
export function WaitingView({ctx, onApproved, onDelete}: {ctx: AppCtx; onApproved: () => void; onDelete: () => void}) {
  const {t} = useI18n();
  const {api, busy, run, notify, adopt} = ctx;
  const me = ctx.me!;
  const reason = waitingReason(me);
  const check = () => run(async () => {
    const fresh = await api.request<Me>('/me');
    adopt(fresh);
    if (fresh.verification.status === 'approved' && waitingReason(fresh) !== 'expired') {notify(t.waiting.approved); onApproved();}
    else notify(t.waiting.stillWaiting);
  });
  const ask = () => run(async () => {
    await api.request('/me/verification', 'POST', {});
    adopt(await api.request<Me>('/me'));
    notify(t.waiting.asked);
  });
  const steps: [string, 'done' | 'now' | 'next'][] = [[t.waiting.step1, 'done'], [t.waiting.step2, 'now'], [t.waiting.step3, 'next']];
  return <section className="form-card waiting-card" aria-labelledby="waiting-title">
    <span className="step-label">STEP 2 OF 3</span>
    <h1 id="waiting-title">{t.waiting.title[reason]}</h1>
    <p className="small account-email">{t.editor.account(me.user.student_id || me.user.email)}</p>
    <ol className="waiting-steps">
      {steps.map(([label, state]) => <li key={label} className={'waiting-step ' + state} aria-current={state === 'now' ? 'step' : undefined}>
        <span aria-hidden="true">{state === 'done' ? '✓' : state === 'now' ? '…' : '○'}</span>{label}
      </li>)}
    </ol>
    <p>{t.waiting.explain[reason]}</p>
    <div className="button-row">
      {reason === 'pending'
        ? <button className="primary" disabled={busy} onClick={() => void check()}>{t.waiting.check}</button>
        : <button className="primary" disabled={busy} onClick={() => void ask()}>{t.waiting.ask}</button>}
    </div>
    <p className="small footer-note">{t.waiting.privacy}</p>
    <section className="account-controls">
      <h3>{t.editor.accountTitle}</h3>
      <button className="danger" disabled={busy} onClick={onDelete}>{t.editor.deleteAccount}</button>
    </section>
  </section>;
}
