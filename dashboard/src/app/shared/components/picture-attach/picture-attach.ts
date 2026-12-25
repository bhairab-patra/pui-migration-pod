import { Component, inject, input, WritableSignal } from '@angular/core';
import { ButtonComponent, FileUploadButtonComponent } from '@solifi/platform-ui-lib';
import { Picture } from '../../../core/models';
import { contentCss } from '../../../shared/styles/content.css';
import { FeedbackStore } from '../../../state/feedback.store';
import { addPictures } from '../../utils/pictures';

/** Attach screenshots to a request, and see or remove the ones attached. */
@Component({
  selector: 'app-picture-attach',
  imports: [ButtonComponent, FileUploadButtonComponent],
  templateUrl: './picture-attach.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class PictureAttach {
  protected readonly css = contentCss;

  /** The list itself, so it can be filled and emptied from here. */
  readonly pictures = input.required<WritableSignal<Picture[]>>();
  private readonly feedback = inject(FeedbackStore);

  async attach(files: FileList) {
    const list = this.pictures();
    list.set(await addPictures(files, list, (text) => this.feedback.error.set(text)));
  }

  remove(index: number) {
    this.pictures().update((items) => items.filter((_, i) => i !== index));
  }
}
