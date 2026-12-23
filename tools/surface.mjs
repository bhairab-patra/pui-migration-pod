// Behaviour surface of Angular templates: what a template DOES, not how it looks.
// stdin : {"units": [{"id": "src/app/x/x.component.ts", "template": "<html>", "name": "x.component.html"}]}
// stdout: {"units": {"<id>": {elements, events, exprs, models, controls, links, conds, loops, texts, labels, errors}}}
// The validation agent compares this surface before and after a migration step: a handler, a two-way binding, a form
// control, a link or a feature flag that was in the template before must still be reachable after it.
import fs from 'node:fs';
import { parseTemplate } from '@angular/compiler';

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const ROW = /^(mat-row|tr|p-tablebody)$/i;

function surface(unit) {
  const out = { elements: [], events: [], exprs: [], models: [], controls: [], links: [], conds: [], loops: [], texts: [], labels: [], errors: [] };
  const source = unit.template ?? '';
  let parsed;
  try {
    parsed = parseTemplate(source, unit.name ?? unit.id, { preserveWhitespaces: false });
  } catch (error) {
    out.errors.push(String(error.message ?? error).slice(0, 300));
    return out;
  }
  for (const e of parsed.errors ?? []) out.errors.push(String(e.msg ?? e).slice(0, 300));
  const line = (node) => (node?.sourceSpan?.start?.line ?? 0) + 1;
  const src = (ast) => (ast?.source ?? ast?.toString?.() ?? '').trim();
  const text = (node) => (node?.sourceSpan ? source.slice(node.sourceSpan.start.offset, node.sourceSpan.end.offset) : '');

  const element = (node, tag, inRow, structural) => {
    const attrs = [];
    for (const a of node.attributes ?? []) attrs.push({ n: a.name, k: 'a', v: a.value ?? '' });
    for (const i of node.inputs ?? []) attrs.push({ n: i.name, k: 'i', v: src(i.value) });
    for (const o of node.outputs ?? []) {
      attrs.push({ n: o.name, k: 'o', v: src(o.handler) });
      out.events.push({ tag, event: o.name, expr: src(o.handler), line: line(o), row: inRow || ROW.test(tag) });
      out.exprs.push(src(o.handler));
    }
    for (const t of structural ?? []) attrs.push(t);
    for (const i of node.inputs ?? []) {
      const value = src(i.value);
      out.exprs.push(value);
      if (/^\[\(/.test(text(i).trim()) || /^ngModel$/.test(i.name)) {
        if (/^\[\(/.test(text(i).trim())) out.models.push(value);
      }
      if (i.name === 'formControl' || i.name === 'formGroup') out.controls.push(value);
      if (i.name === 'routerLink') out.links.push(value);
      if (/^(placeholder|title|label|ariaLabel)$/.test(i.name) || i.name === 'attr.aria-label') out.labels.push(`{${value}}`);
    }
    for (const a of node.attributes ?? []) {
      if (a.name === 'formControlName' || a.name === 'formGroupName' || a.name === 'formArrayName') out.controls.push(a.value);
      // <link href> and <base href> load a file or set the root: they are not somewhere a person can go.
      if (a.name === 'routerLink' || (a.name === 'href' && !/^(link|base)$/i.test(tag))) out.links.push(a.value);
      if (/^(placeholder|title|label|aria-label)$/.test(a.name) && a.value) out.labels.push(a.value);
    }
    out.elements.push({ tag, line: line(node), attrs, row: inRow || ROW.test(tag) || attrs.some((x) => x.n === 'matRowDef' || x.n === 'cdkRowDef') });
  };

  const walk = (nodes, inRow, quiet = false) => {
    for (const node of nodes ?? []) {
      const kind = node?.constructor?.name;
      if (kind === 'Element') {
        element(node, node.name, inRow, []);
        // An icon's text is a glyph name ('delete'), not something a person reads.
        const icon = /^mat-icon$/i.test(node.name) || (node.attributes ?? []).some((a) => a.name === 'class' && /material-|(^|\s)(fa[srb]?|bi)(\s|$)/.test(a.value));
        walk(node.children, inRow || ROW.test(node.name), quiet || icon);
      } else if (kind === 'Template') {
        const structural = [];
        for (const t of node.templateAttrs ?? []) {
          const value = t.value?.source ?? t.value ?? '';
          structural.push({ n: '*' + t.name, k: 'a', v: String(value) });
          if (typeof value === 'string' || value) {
            if (/^(ngIf|if)$/i.test(t.name)) out.conds.push(String(value));
            if (/^ngForOf$|^ngFor$/i.test(t.name)) out.loops.push(String(value));
            out.exprs.push(String(value));
          }
          if (/^(matRowDef|cdkRowDef|matHeaderRowDef|matFooterRowDef|matNoDataRow|matCellDef|matHeaderCellDef|matColumnDef)$/.test(t.name)) structural.push({ n: t.name, k: 'a', v: '' });
        }
        const tag = node.tagName ?? 'ng-template';
        if (tag === 'ng-template' || tag === null) element(node, 'ng-template', inRow, structural);
        else out.elements.push({ tag: '*' + tag, line: line(node), attrs: structural, row: inRow });
        walk(node.children, inRow || structural.some((s) => s.n === 'matRowDef' || s.n === 'cdkRowDef'), quiet);
      } else if (kind === 'IfBlock') {
        for (const b of node.branches) {
          if (b.expression) { out.conds.push(src(b.expression)); out.exprs.push(src(b.expression)); }
          walk(b.children, inRow, quiet);
        }
      } else if (kind === 'ForLoopBlock') {
        out.loops.push(src(node.expression)); out.exprs.push(src(node.expression));
        walk(node.children, inRow, quiet); walk(node.empty?.children, inRow, quiet);
      } else if (kind === 'SwitchBlock') {
        out.exprs.push(src(node.expression));
        for (const c of node.cases) { if (c.expression) out.exprs.push(src(c.expression)); walk(c.children, inRow, quiet); }
      } else if (kind === 'DeferredBlock') {
        walk(node.children, inRow, quiet); walk(node.placeholder?.children, inRow, quiet); walk(node.loading?.children, inRow, quiet); walk(node.error?.children, inRow, quiet);
      } else if (kind === 'BoundText') {
        const value = src(node.value);
        for (const m of value.matchAll(/\{\{([\s\S]*?)\}\}/g)) out.exprs.push(m[1].trim());
        const stat = value.replace(/\{\{[\s\S]*?\}\}/g, ' ').replace(/\s+/g, ' ').trim();
        if (stat.length > 1 && !quiet) out.texts.push(stat);
      } else if (kind === 'Text') {
        const value = (node.value ?? '').replace(/\s+/g, ' ').trim();
        if (value.length > 1 && !quiet) out.texts.push(value);
      } else if (node?.children) {
        walk(node.children, inRow, quiet);
      }
    }
  };
  walk(parsed.nodes, false);
  return out;
}

const units = {};
for (const unit of input.units ?? []) units[unit.id] = surface(unit);
console.log(JSON.stringify({ units }));
