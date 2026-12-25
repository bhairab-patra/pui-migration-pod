import { Tone } from '../../core/models';

/** The last part of a path: the folder or file name. */
export function folderName(path: string): string {
  return (path ?? '').split(/[\\/]/).filter(Boolean).pop() ?? '';
}

/** The badge colour for a status word. */
export function tone(status?: string): Tone {
  if (['passed', 'committed', 'completed', 'ready'].includes(status ?? '')) return 'success';
  if (['failed', 'rolled_back', 'rejected', 'reverted'].includes(status ?? '')) return 'danger';
  if (['waiting', 'running', 'interrupted'].includes(status ?? '')) return 'warning';
  return 'info';
}

/** The model name without the provider in front of it. */
export function shortModel(name: string): string {
  return name.replace(/^.*?(?=claude-)/, '');
}

/** A diff as lines, each marked as added, removed or a heading. */
export function diffLines(diff: string) {
  return diff.split('\n').map((text) => ({
    text, kind: text.startsWith('@@') ? 'hunk' : text.startsWith('+') ? 'add' : text.startsWith('-') ? 'del' : '',
  }));
}
