/** Tables, and the step list drawn as one. */
export const tablesCss = `
table { border-collapse: collapse; width: 100%; }
th, td { border-bottom: 1px solid var(--line); padding: 10px 12px; text-align: left; vertical-align: middle; overflow-wrap: anywhere; }
th { font-weight: 600; white-space: nowrap; overflow-wrap: normal; }
tr:last-child > th, tr:last-child > td { border-bottom: 0; }
tr.child th { font-weight: 400; }
tr.child td { color: var(--muted); }
tr.off { opacity: .55; }
.tight { white-space: nowrap; width: 1%; }
pre.ai-text { max-height: 340px; white-space: pre-wrap; word-break: break-word; }
@media (max-width: 1200px) { tr.child th, tr.child ~ tr th, tr:has(~ tr.child) th { white-space: normal; min-width: 150px; } }
th.todo { width: 38%; }`;
