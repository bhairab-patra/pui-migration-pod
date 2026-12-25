import { Injectable, effect, signal } from '@angular/core';

/** What the page tells the user: the error, the information message, and whether a request is on its way. */
@Injectable({ providedIn: 'root' })
export class FeedbackStore {
  readonly error = signal('');
  readonly message = signal('');
  readonly sending = signal(false);

  constructor() {
    // An information message goes away by itself after a few seconds (errors stay until dismissed).
    effect((onCleanup) => {
      if (!this.message()) return;
      const timer = setTimeout(() => this.message.set(''), 7000);
      onCleanup(() => clearTimeout(timer));
    });
  }

  clear() {
    this.message.set('');
    this.error.set('');
  }
}
