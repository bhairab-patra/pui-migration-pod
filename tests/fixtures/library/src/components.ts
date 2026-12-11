import { Component, EventEmitter, Input, Output, input, model } from '@angular/core';
@Component({ selector: 'pui-lib-button', template: '' })
export class ButtonComponent { @Input() variant: string = 'primary'; @Output() buttonClick = new EventEmitter<void>(); }
@Component({ selector: 'pui-lib-input', template: '' })
export class PuiInputComponent { label = input<string>(''); value = model<string>(''); }
@Component({ selector: 'pui-lib-textarea', template: '' })
export class PuiTextareaComponent { label = input<string>(''); }
