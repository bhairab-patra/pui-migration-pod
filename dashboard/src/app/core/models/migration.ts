import { Label } from './ui';

/** The New migration form. The names are the ones the pod expects. */
export interface MigrationForm {
  source: string;
  branch: string;
  appDir: string;
  audit: boolean;
  allowAi: boolean;
}

/** The calls to the AI model of one run, and the totals per model. */
export interface AiCalls { calls: any[]; models: any[] }

/** One call to the AI model, opened to read. */
export interface OpenedAiCall { call: any; prompt: string; answer: string }

/** How far a page is from the original. */
export interface Verdict extends Label { level: 'same' | 'small' | 'big' | 'blank' }

/** A screenshot shown large. */
export interface ZoomedShot { src: string; title: string }
