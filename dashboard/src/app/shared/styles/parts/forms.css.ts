/** Forms, attached pictures and their spacing. */
export const formsCss = `
.grid.three { grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1fr); align-items: start; }
@media (max-width: 1100px) { .grid.three { grid-template-columns: 1fr; } }
.pick { display: flex; gap: 12px; align-items: flex-end; }
.pick pui-lib-input { flex: 1; min-width: 0; }
.stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; margin-top: 16px; }
.stack > *, .attach { min-width: 0; }
.plan { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 16px; padding: 10px 14px; border-radius: var(--pui-radius-md); background: var(--pui-neutral-100); }
.plan.bad { background: var(--pui-error-50); }
.pui-file-btn { flex-wrap: wrap; max-width: 100%; }
.pui-file-btn__hint { white-space: normal; }
.pui-file-btn__area { flex: 0 1 auto; }
.attach { margin-top: 4px; display: grid; gap: 12px; }
.thumbs { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 8px; }
.thumbs figure { margin: 0; display: grid; gap: 6px; justify-items: start; max-width: 180px; }
.thumbs img { max-width: 180px; max-height: 120px; border: 1px solid var(--pui-neutral-200); border-radius: var(--pui-radius-md); object-fit: cover; }
.thumbs figcaption { font-size: 12px; color: var(--pui-neutral-600); overflow-wrap: anywhere; }
.step-actions { display: flex; gap: 8px; flex-wrap: wrap; }

/* New migration form: the same design, with room to breathe */
.options { display: flex; flex-wrap: wrap; gap: 12px 40px; align-items: center; margin: 28px 0 8px; }
.options + p { margin-top: 12px; }
.options ~ .row { margin-top: 28px; }
`;
