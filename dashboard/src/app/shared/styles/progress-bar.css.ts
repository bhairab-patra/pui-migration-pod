/** Goes into the library progress bar through [customCss]: a thicker bar, and moving stripes while the run is working. */
export const barCss = `.pui-up__track { height: 10px; } .pui-up__fill { position: relative; overflow: hidden; }`;
export const barBusyCss = barCss + ` .pui-up__fill { background-image: linear-gradient(45deg, rgba(255,255,255,.3) 25%, transparent 25%, transparent 50%, rgba(255,255,255,.3) 50%, rgba(255,255,255,.3) 75%, transparent 75%); background-size: 28px 28px; animation: pod-stripes 1s linear infinite; }
@keyframes pod-stripes { from { background-position: 28px 0; } to { background-position: 0 0; } }
@media (prefers-reduced-motion: reduce) { .pui-up__fill { animation: none; } }`;
