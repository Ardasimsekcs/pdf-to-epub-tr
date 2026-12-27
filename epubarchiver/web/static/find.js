'use strict';
// The "Bul ve değiştir" screen.
const tellFind = teller('find');
let findTimer = 0, wantsReplacement = false;

function findNow() {
  clearTimeout(findTimer);
  tellFind('search', el('find-text').value, el('find-case').checked, el('find-whole').checked);
}
const thenFind = (name, ...args) => { findNow(); tellFind(name, ...args); };

function openFind(replacing) {
  wantsReplacement = replacing;
  if (shown.screen === 'find') focusFind();
  else if (shown.book) goTo('find');
}
function focusFind() {
  const field = el(wantsReplacement && el('find-text').value ? 'find-new' : 'find-text');
  wantsReplacement = false;
  field.focus();
  field.select();
}

draw.find = s => {
  if (shown?.screen !== 'find') {
    el('find-text').value = s.query;
    queueMicrotask(focusFind);
  }
  const none = !s.total || Boolean(s.busy);
  el('find-count').textContent = s.query ? `${s.total} sonuç` : 'Sonuçlar';
  el('find-hint').textContent = !s.query ? 'Aranan kelimeyi yaz.'
    : /\s/.test(s.query) ? 'Arama tek tek kelimelere bakar; boşluksuz bir parça yaz.'
      : s.total > s.results.length ? `${s.first + 1}–${s.first + s.results.length} arası gösteriliyor.` : s.total ? 'Metinde görmek için sonuca tıkla.' : 'Kitapta bulunamadı.';
  el('replace-all').textContent = `Hepsini değiştir (${s.total})`;
  for (const id of ['replace-all', 'find-next', 'find-previous', 'replace-one']) el(id).disabled = none;
  redraw(el('results'), s.results, (row, i) => {
    const item = make('li'), button = make('button', 'card words');
    button.append(make('span', 'soft', `Sayfa ${row.page}`), make('br'), `${row.before} `, make('mark', '', row.word), ` ${row.after}`);
    button.onclick = () => tellFind('show', s.first + i);
    item.append(button);
    return item;
  });
  [...el('results').children].forEach((item, i) => {
    const now = s.first + i === s.current;
    if (now && !item.hasAttribute('aria-current')) queueMicrotask(() => item.scrollIntoView({ block: 'nearest' }));
    if (now) item.setAttribute('aria-current', 'true'); else item.removeAttribute('aria-current');
  });
};

el('find-text').oninput = () => { clearTimeout(findTimer); findTimer = setTimeout(findNow, 300); };
el('find-case').onchange = el('find-whole').onchange = findNow;
el('find-next').onclick = () => thenFind('step', 1);
el('find-previous').onclick = () => thenFind('step', -1);
el('replace-one').onclick = () => thenFind('replace', el('find-new').value);
el('replace-all').onclick = () => thenFind('replace_all', el('find-new').value);
el('find-text').onkeydown = event => { if (event.key === 'Enter') thenFind('step', event.shiftKey ? -1 : 1); };
el('find-new').onkeydown = event => { if (event.key === 'Enter') el('replace-one').click(); };
shortcuts['ctrl+f'] = () => openFind(false);
shortcuts['ctrl+h'] = () => openFind(true);
browserKeys.add('ctrl+h');
screenKeys.find = {
  'f3': () => thenFind('step', 1), 'shift+f3': () => thenFind('step', -1),
  'ctrl+s': () => call('save'), 'escape': leave, ...undoKeys,
};
