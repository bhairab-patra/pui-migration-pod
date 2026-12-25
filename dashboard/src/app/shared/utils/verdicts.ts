import { Label, Verdict } from '../../core/models';

/** In plain words: how far a page is from the original. */
export function shotVerdict(p: { changedPercent?: number; percent?: number; blank?: boolean }): Verdict {
  const percent = p.changedPercent ?? p.percent;
  if (p.blank) return { level: 'blank', label: 'Page is blank', color: 'warning' };
  if (percent === undefined) return { level: 'same', label: 'No comparison yet', color: 'info' };
  if (percent < 1) return { level: 'same', label: 'Looks the same', color: 'success' };
  if (percent < 10) return { level: 'small', label: 'Small differences', color: 'info' };
  return { level: 'big', label: 'Looks different', color: 'warning' };
}

/** One word for what became of an answer: the checks decide when they have run, else what the pod did with it. */
export function aiVerdict(c: any): Label {
  if (c.verdict === 'passed') return { label: 'passed', color: 'success' };
  if (c.verdict === 'failed') return { label: 'failed checks', color: 'danger' };
  if (['failed', 'refused', 'unreadable', 'cut off', 'declined', 'stopped'].includes(c.outcome)) return { label: c.outcome, color: 'danger' };
  return { label: c.outcome, color: c.outcome === 'waiting' ? 'warning' : 'info' };
}
