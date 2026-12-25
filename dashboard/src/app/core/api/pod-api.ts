import { Injectable, inject } from '@angular/core';
import { FeedbackStore } from '../../state/feedback.store';

/** Every request to the pod goes through here. Addresses are the ones in pod/server.py. */
@Injectable({ providedIn: 'root' })
export class PodApi {
  private readonly feedback = inject(FeedbackStore);

  async get(url: string) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(response.statusText);
    return response.json();
  }

  /** Sends an action. A problem is shown to the user and the answer is null. In the background no button waits for it. */
  async post(url: string, body: object, background = false) {
    if (!background) this.feedback.sending.set(true);
    this.feedback.error.set('');
    try {
      const response = await this.send(url, body);
      const data = await response.json();
      if (!response.ok) { this.feedback.error.set(data.error); return null; }
      return data;
    } catch {
      this.feedback.error.set('The request did not reach the pod.');
      return null;
    } finally {
      if (!background) this.feedback.sending.set(false);
    }
  }

  /** Asks without touching the messages or the buttons, for checks that run while the user types. */
  async ask(url: string, body: object) {
    return (await this.send(url, body)).json();
  }

  private send(url: string, body: object) {
    // The pod only accepts actions that carry the X-Pod header.
    return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Pod': '1' }, body: JSON.stringify(body) });
  }
}
