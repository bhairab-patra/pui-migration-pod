// Read-only template scanner. Usage: node scan.mjs <appDir>
// Prints every element that is a candidate for migration, with file and line.
import fs from 'node:fs';
import path from 'node:path';
import ts from 'typescript';
import { parseTemplate } from '@angular/compiler';
import { parse as babel } from '@babel/parser';
import { parse as parseHtml } from 'parse5';

const root = path.resolve(process.argv[2]);
const SKIP = new Set(['node_modules', 'dist', 'build', 'coverage', 'target', 'out', 'out-tsc', 'vendor', 'node', 'e2e']);

const NATIVE = new Set(['button', 'input', 'select', 'textarea', 'table', 'dialog', 'label', 'header', 'nav', 'aside']);
const THIRD_PARTY = /^(mat-|p-|ng-select|ag-grid|nz-|ngb-|cdk-table$)/;
// ngx-bootstrap has no prefix, so these names only count in an app that depends on it.
const NGX = /^(tabset|accordion|alert|progressbar|pagination|pager|rating|timepicker|carousel)$/;
// Pieces of a bigger component (table cells, options, form field wrappers): they move with their parent, so they are not counted.
const PART = /^(mat-(cell|header-cell|footer-cell|row|header-row|footer-row|option|optgroup|label|error|hint|form-field|card-(content|header|actions|title|subtitle|footer|avatar|title-group)|panel-title|panel-description|expansion-panel-header|accordion|divider|tab|radio-button|button-toggle|list-item|sort-header|chip-set|chip-listbox|chip-grid|step|sidenav-container|sidenav-content|drawer-container|drawer-content|toolbar-row|menu-content|datepicker-toggle|datepicker-actions|text-column|grid-tile|tree-node|nested-tree-node|select-trigger|step-header)|p-(column|sortIcon|template|accordiontab|tabpanel|header|footer))$/;
const DIALOG_PART = /^mat-dialog-(content|actions|title|container)$/;
const dialogFiles = new Set();
const modalFiles = new Set();
const CLASS_HINT = /(?:^|[\s_-])(modal|dialog|select|card|badge|chip|spinner|loader|tabs|toast|breadcrumb|pagination|dropdown|sidebar|tooltip|accordion|alert|list-group|progress|popover|offcanvas)(?=$|[\s_-])/;
const REACT_UI = new Set('Button IconButton TextField Select Checkbox Radio RadioGroup Switch DatePicker Autocomplete Input Form Table DataGrid Dialog Modal Tabs Card Chip Snackbar Drawer AppBar Tooltip Pagination CircularProgress Accordion Menu Alert Badge Spinner Nav Navbar Dropdown ProgressBar ListGroup Breadcrumb Offcanvas Toast Popover'.split(' '));

const found = [], errors = [];
let filesScanned = 0;

// attrs: plain object of attribute / binding names to static values ('' for bound ones)
function record(file, line, tag, attrs) {
  const cls = attrs.class ?? attrs.className ?? '';
  const classes = cls.split(/\s+/);
  const has = (pattern) => Object.keys(attrs).some((a) => pattern.test(a));
  const toggle = attrs['data-bs-toggle'] ?? attrs['data-toggle'];
  if (PART.test(tag) || has(/^(mat-menu-item|mat-tab-link|matTabLink)$/)) return;
  const relative = path.relative(root, file).replaceAll('\\', '/');
  const add = (element, kind, bindings = []) => found.push({ element, tag, kind, file: relative, line, bindings });
  if (DIALOG_PART.test(tag) || has(/^mat-dialog-(content|actions)$/)) {  // a dialog is one component however many parts its template has
    if (!dialogFiles.has(relative)) add('mat-dialog', 'third-party');
    dialogFiles.add(relative);
    return;
  }
  // Directives: behaviour put on an element, which has its own library component.
  if (has(/^\[?matTooltip\]?$/)) add('matTooltip', 'third-party');
  if (has(/^\[?matBadge\]?$/)) add('matBadge', 'third-party');
  if (has(/^\[?ngbTooltip\]?$/) || toggle === 'tooltip' || (ngxBootstrap && has(/^\[?tooltip\]?$/))) add('class:tooltip', 'third-party');
  if (has(/^\[?ngbPopover\]?$/) || toggle === 'popover' || (ngxBootstrap && has(/^\[?popover\]?$/))) add('class:popover', 'third-party');
  // Bootstrap dialogs: the wrapper, or the body of a dialog opened from code. One per file.
  if (classes.includes('modal') || classes.includes('modal-body')) {
    if (!modalFiles.has(relative)) add('class:modal', 'class-hint');
    modalFiles.add(relative);
    if (/^(div|section)$/.test(tag)) return;
  }
  let kind = null, element = tag;
  if (tag.startsWith('pui-')) kind = 'migrated';
  else if (has(/^(mat-tab-nav-bar|matTabNavBar)$/)) [element, kind] = ['mat-tab-nav-bar', 'third-party'];
  else if (classes.includes('nav-tabs') || classes.includes('nav-pills') || has(/^ngbNav$/)) [element, kind] = ['class:tabs', 'class-hint'];
  else if (classes.includes('navbar')) [element, kind] = ['header', 'native'];
  else if (classes.some((c) => /^placeholder-(glow|wave)$/.test(c))) [element, kind] = ['class:skeleton', 'class-hint'];
  else if (NATIVE.has(tag)) kind = 'native';
  else if (THIRD_PARTY.test(tag) || REACT_UI.has(tag) || (ngxBootstrap && NGX.test(tag))) kind = 'third-party';
  else if (tag === 'a' && (/\bbtn\b|button/.test(cls) || has(/^(mat-(raised-|flat-|stroked-|icon-)?button|mat-(mini-)?fab|matButton|matIconButton|matFab)$/))) kind = 'native';
  if (!kind && /^(div|span|ul|ol|section|li|a)$/.test(tag)) {
    if (classes.some((c) => /^spinner-(border|grow)$/.test(c))) [element, kind] = ['class:spinner', 'class-hint'];
    else {
      const hint = CLASS_HINT.exec(cls)?.[1];
      // Only the block root counts: "card" yes, "card-title" no.
      if (hint && hint !== 'modal' && classes.some((c) => c === hint || c.endsWith(`-${hint}`) || c === 'loader')) {
        [element, kind] = [`class:${hint}`, 'class-hint'];
      }
    }
  }
  if (!kind) return;
  if (element === 'input') element = `input:${(attrs.type || 'text').toLowerCase()}`;
  if (tag === 'input' && has(/^\[?(matDatepicker|matDateRangeInput|ngbDatepicker|bsDatepicker|bsDaterangepicker)\]?$/)) element = 'input:date';
  if (tag === 'input' && has(/^\[?(ngbTypeahead|typeahead)\]?$/)) element = 'ngbTypeahead';
  if (tag === 'a' && kind === 'native' && element === 'a') element = 'a:button';
  if (attrs.role === 'switch' && (tag === 'button' || tag === 'input')) element = 'switch';
  add(element, kind, Object.keys(attrs).filter((a) => /^(formControlName|formControl|ngModel|type|\(|\[disabled|on[A-Z]|ref$|#)/.test(a)));
}

function angularTemplate(file, source, lineOffset) {
  const parsed = parseTemplate(source, file, { preserveWhitespaces: false });
  if (parsed.errors?.length) errors.push({ file: path.relative(root, file), message: parsed.errors[0].msg });
  const visit = (node) => {
    if (!node) return;
    const tag = node.name && node.attributes ? node.name : null;
    const isTemplate = node.constructor.name.startsWith('Template');
    if (tag && !isTemplate) {
      const attrs = {};
      for (const a of node.attributes) attrs[a.name] = a.value;
      for (const a of node.inputs ?? []) attrs[a.name === 'class' ? 'class' : `[${a.name}]`] = '';
      for (const a of node.outputs ?? []) attrs[`(${a.name})`] = '';
      for (const a of node.references ?? []) attrs[`#${a.name}`] = '';
      record(file, node.sourceSpan.start.line + 1 + lineOffset, tag.replace(/^:\w+:/, ''), attrs);
    }
    for (const key of ['children', 'branches', 'cases', 'groups']) node[key]?.forEach?.(visit);
    for (const key of ['empty', 'placeholder', 'loading', 'error']) {
      if (node[key] && typeof node[key] === 'object') visit(node[key]);
    }
  };
  parsed.nodes.forEach(visit);
}

function inlineTemplates(file, source) {
  const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
  const visit = (node) => {
    if (ts.isPropertyAssignment(node) && node.name.getText() === 'template' && ts.isStringLiteralLike(node.initializer)) {
      filesScanned++;
      angularTemplate(file, node.initializer.text, sf.getLineAndCharacterOfPosition(node.initializer.getStart()).line);
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
}

function jsx(file, source) {
  const ast = babel(source, { sourceType: 'module', plugins: ['jsx', 'typescript'], errorRecovery: true });
  const visit = (node) => {
    if (!node || typeof node.type !== 'string') return;
    if (node.type === 'JSXOpeningElement' && node.name.type === 'JSXIdentifier') {
      const attrs = {};
      for (const a of node.attributes) {
        if (a.type === 'JSXAttribute') attrs[a.name.name] = a.value?.type === 'StringLiteral' ? a.value.value : '';
      }
      record(file, node.loc.start.line, node.name.name, attrs);
    }
    for (const value of Object.values(node)) {
      if (Array.isArray(value)) value.forEach(visit);
      else if (value && typeof value === 'object') visit(value);
    }
  };
  visit(ast.program);
}

function html(file, source) {
  const visit = (node) => {
    if (node.tagName) {
      const attrs = Object.fromEntries(node.attrs.map((a) => [a.name, a.value]));
      record(file, node.sourceCodeLocation?.startLine ?? 0, node.tagName, attrs);
    }
    node.childNodes?.forEach(visit);
    node.content?.childNodes?.forEach(visit);
  };
  visit(parseHtml(source, { sourceCodeLocationInfo: true }));
}

const pkgFile = path.join(root, 'package.json');
const pkg = fs.existsSync(pkgFile) ? JSON.parse(fs.readFileSync(pkgFile, 'utf8').replace(/^\uFEFF/, '')) : null;
const deps = { ...pkg?.dependencies, ...pkg?.devDependencies };
const ngxBootstrap = 'ngx-bootstrap' in deps;
const framework = deps['@angular/core'] ? 'angular' : deps.react ? 'react' : deps.vue ? 'vue' : 'html';

function walk(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name.startsWith('.') || SKIP.has(e.name)) continue;
    const file = path.join(dir, e.name);
    if (e.isDirectory()) { walk(file); continue; }
    if (/\.(spec|test|d)\.[jt]sx?$|\.min\.js$/.test(e.name)) continue;
    const read = () => fs.readFileSync(file, 'utf8');
    try {
      if (framework === 'angular') {
        if (e.name === 'index.html') continue;
        if (e.name.endsWith('.html')) { filesScanned++; angularTemplate(file, read(), 0); }
        else if (e.name.endsWith('.ts')) {
          const code = read();
          inlineTemplates(file, code);
          // Services that show UI: they have no element in a template.
          for (const [element, names] of [['service:snackbar', 'MatSnackBar|ToastrService'], ['service:bottomsheet', 'MatBottomSheet']]) {
            const used = new RegExp(`inject\\(\\s*(${names})\\s*\\)|:\\s*(${names})\\b`).exec(code);
            if (used) found.push({ element, tag: used[1] ?? used[2], kind: 'third-party',
              file: path.relative(root, file).replaceAll('\\', '/'), line: code.slice(0, used.index).split('\n').length, bindings: [] });
          }
        }
      } else if (framework === 'react' && /\.(jsx|tsx|js)$/.test(e.name)) { filesScanned++; jsx(file, read()); }
      else if (framework === 'html' && /\.html?$/.test(e.name)) { filesScanned++; html(file, read()); }
    } catch (err) {
      errors.push({ file: path.relative(root, file), message: String(err.message ?? err) });
    }
  }
}
const src = path.join(root, 'src');
walk(fs.existsSync(src) ? src : root);
console.log(JSON.stringify({ framework, filesScanned, occurrences: found, errors }));
