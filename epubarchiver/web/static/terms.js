'use strict';
// The "Sözlük ve adlar" screen.
const tellTerms = teller('terms');
let termForm = null, nameForm = null, searchTimer = 0;

function termRow({ right, wrong }) {
  const item = make('li', 'card'), words = make('button', 'words'), remove = make('button', '', 'Sil');
  words.append(make('strong', '', right), make('span', 'soft', wrong ? `yanlış okunan: ${wrong}` : ''));
  words.title = 'Değiştirmek için tıkla';
  words.onclick = () => tellTerms('edit', right);
  remove.setAttribute('aria-label', `${right}: Sil`);
  remove.onclick = () => tellTerms('remove', right);
  item.append(words, remove);
  return item;
}

function nameRow(name) {
  const item = make('li', 'card'), remove = make('button', '', 'Sil');
  remove.setAttribute('aria-label', `${name}: Sil`);
  remove.onclick = () => tellTerms('remove_name', name);
  item.append(make('strong', '', name), remove);
  return item;
}

draw.terms = s => {
  const busy = Boolean(s.busy);
  el('terms-book').setAttribute('aria-pressed', !s.everywhere);
  el('terms-all').setAttribute('aria-pressed', s.everywhere);
  redraw(el('term-list'), s.terms, termRow);
  [...el('term-list').children].forEach((item, i) => {
    const now = s.terms[i].right === s.editing;
    if (now) item.setAttribute('aria-current', 'true'); else item.removeAttribute('aria-current');
  });
  el('term-none').hidden = s.terms.length > 0;
  el('term-none').textContent = s.unreadable ? 'Genel sözlük dosyası okunamadı; bozulmasın diye üstüne yazılmıyor.'
    : s.total ? 'Aramana uyan kayıt yok.' : 'Sözlük boş. Hep yanlış okunan bir kelimeyi aşağıya yaz.';
  if (termForm !== s.form[0]) {
    [termForm, el('term-right').value, el('term-wrong').value] = s.form;
    if (el('term-wrong').value) queueMicrotask(() => el('term-right').focus());
  }
  el('term-save').textContent = s.editing ? 'Değişikliği kaydet' : 'Sözlüğe ekle';
  el('term-save').disabled = busy || s.unreadable;
  if (document.activeElement !== el('term-search')) el('term-search').value = s.query;
  el('term-fuzzy').checked = s.fuzzy;
  el('term-fuzzy').disabled = busy || s.unreadable;
  const names = s.everywhere && !s.editing;
  el('term-move').textContent = names ? `Özel adları bu kitaba taşı (${s.proper})` : s.everywhere ? 'Bu kitaba taşı' : 'Tüm kitaplara taşı';
  el('term-move').disabled = busy || (names ? !s.proper : !s.editing);
  el('term-move').title = s.editing ? '' : 'Tek bir kaydı taşımak için önce listede ona tıkla';
  redraw(el('name-list'), s.names, nameRow);
  if (nameForm !== s.name_form[0]) [nameForm, el('new-name').value] = s.name_form;
  el('add-name').disabled = el('find-names').disabled = busy;
};

const saveTerm = () => tellTerms('add', el('term-right').value, el('term-wrong').value);
const saveName = () => tellTerms('add_name', el('new-name').value);
el('terms-book').onclick = () => tellTerms('scope', false);
el('terms-all').onclick = () => tellTerms('scope', true);
el('term-save').onclick = saveTerm;
el('term-right').onkeydown = el('term-wrong').onkeydown = event => { if (event.key === 'Enter') el('term-save').click(); };
el('term-search').oninput = () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => tellTerms('search', el('term-search').value), 200);
};
el('term-fuzzy').onchange = event => tellTerms('fuzzy', event.target.checked);
el('term-move').onclick = () => tellTerms('move');
el('add-name').onclick = saveName;
el('new-name').onkeydown = event => { if (event.key === 'Enter') el('add-name').click(); };
el('find-names').onclick = () => tellTerms('find_names');
screenKeys.terms = { 'ctrl+s': () => call('save'), 'escape': leave, ...undoKeys };
