const STEP_NAMES: Record<string, string> = {
  'switch-library': 'Switch library',
  clone: 'Copy the app', discovery: 'Detect technology', analyse: 'Check dependencies and scan UI',
  prepare: 'Install and take baseline', library: 'Add the UI library',
};

/** The title of a step that has none of its own. */
export function stepTitle(key: string): string {
  if (STEP_NAMES[key]) return STEP_NAMES[key];
  const [kind, what] = key.split('-');
  return kind === 'upgrade' ? `Upgrade Angular to ${what}` : `Migrate ${what} elements`;
}
