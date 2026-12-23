// Platform UI form bridge, added by the migration.
// The <pui-lib-*> fields take part in a form by themselves (keep their name), but three things every page expects of
// native controls are missing. This adds them, so existing listeners and forms go on working:
//  1. a 'change' event from fields;
//  2. <pui-lib-button type="submit|reset"> submits or resets its form;
//  3. Enter in a text field submits the form;
//  4. a card that does nothing does not look like a button.
(function () {
  if (window.__puiForms) return;
  window.__puiForms = true;
  var TEXT = /^PUI-LIB-(INPUT|TEXTAREA|SEARCH|PASSWORD-INPUT)$/;
  var HAS_CHANGE = /^PUI-LIB-(COMBOBOX|DATEPICKER|MULTISELECT|PASSWORD-INPUT)$/; // these send it themselves
  var BUTTON = 'pui-lib-button, pui-lib-icon-button';
  var typed = new WeakSet();
  function isField(el) { return el && el.tagName && /^PUI-LIB-/.test(el.tagName); }
  function off(el) { return el.disabled === true || el.disabled === '' || el.disabled === 'true'; }
  function change(el) { el.dispatchEvent(new Event('change', { bubbles: true })); }
  function typeOf(el) { return el.getAttribute('type') || el.type; }
  function submitter(form) {
    return Array.prototype.find.call(form.querySelectorAll('button, input, ' + BUTTON), function (el) {
      return (el.tagName === 'BUTTON' ? el.type : typeOf(el)) === 'submit';
    });
  }
  // Text: like the browser, when the field is left after typing. Others: at once.
  document.addEventListener('valueChange', function (e) {
    if (!isField(e.target) || HAS_CHANGE.test(e.target.tagName)) return;
    if (TEXT.test(e.target.tagName)) typed.add(e.target); else change(e.target);
  }, true);
  document.addEventListener('checkedChange', function (e) { if (isField(e.target)) change(e.target); }, true);
  function left(el) { if (typed.has(el)) { typed.delete(el); change(el); } }
  document.addEventListener('focusout', function (e) { if (isField(e.target)) left(e.target); }, true);
  document.addEventListener('click', function (e) {
    var button = e.target.closest && e.target.closest(BUTTON);
    var form = button && button.closest('form');
    if (!form || off(button) || button.loading === true || e.defaultPrevented) return;
    if (typeOf(button) === 'submit') form.requestSubmit();
    else if (typeOf(button) === 'reset') form.reset();
  });
  // 4. The library shows every card as a button (hand cursor, tab stop, role) even when it does nothing. Only cards with
  //    `clickable` are left that way.
  function calm(card) {
    var box = card.shadowRoot && card.shadowRoot.querySelector('.pui-card');
    if (!box || card.clickable === true || (card.hasAttribute('clickable') && card.getAttribute('clickable') !== 'false')) return;
    box.removeAttribute('role');
    box.removeAttribute('tabindex');
    box.classList.remove('pui-card--clickable');
  }
  function calmLater(node) {
    if (node.nodeType !== 1) return;
    var cards = node.tagName === 'PUI-LIB-CARD' ? [node] : node.querySelectorAll('pui-lib-card');
    Array.prototype.forEach.call(cards, function (card) { [50, 300, 1000].forEach(function (ms) { setTimeout(calm, ms, card); }); });
  }
  customElements.whenDefined('pui-lib-card').then(function () {
    calmLater(document.documentElement);
    new MutationObserver(function (changes) {
      changes.forEach(function (c) { Array.prototype.forEach.call(c.addedNodes, calmLater); });
    }).observe(document.documentElement, { childList: true, subtree: true });
  });
  document.addEventListener('keydown', function (e) {
    var el = e.target;
    if (e.key !== 'Enter' || e.isComposing || e.defaultPrevented || !isField(el) || !TEXT.test(el.tagName) || el.tagName === 'PUI-LIB-TEXTAREA') return;
    var form = el.closest('form');
    if (!form) return;
    left(el);
    var button = submitter(form);
    if (button ? !off(button) : form.querySelectorAll('input, pui-lib-input').length === 1) form.requestSubmit();
  });
})();
