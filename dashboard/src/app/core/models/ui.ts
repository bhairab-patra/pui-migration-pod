/** The two halves of the page: moving an app to the library, or writing a new UI. */
export type Mode = 'migrate' | 'generate';

/** The colours of a library badge. */
export type Tone = 'success' | 'warning' | 'danger' | 'info';

/** A label with its badge colour. */
export interface Label { label: string; color: Tone }

/** A picture attached to a request, as a data URL. */
export interface Picture { name: string; data: string }
