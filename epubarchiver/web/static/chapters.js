'use strict';
// The "Bölümler" screen.
const tellChapters = teller('chapters');
const chapterPage = pageViewer(el('chapter-page'), { turn: by => chapterDoes('step', by) });
let formOf = null;  // the chapter the form was filled for

function saveChapter() {
  if (formOf === null || shown.selected !== formOf) return;
  const name = el('chapter-name').value.trim(), level = Number(el('chapter-level').value);
  if ((name && name !== shown.name) || level !== shown.level) tellChapters('save', name || shown.name, level);
}

settle.chapters = saveChapter;

// what was typed is kept, whatever is pressed next
function chapterDoes(name, ...args) {
  saveChapter();
  formOf = null;
  tellChapters(name, ...args);
}

draw.chapters = s => {
  el('toc').hidden = !s.toc;
  el('toc-text').textContent = s.toc;
  el('toc-button').hidden = !s.missing.length;
  el('toc-button').setAttribute('aria-expanded', s.show_missing);
  el('missing').hidden = !s.show_missing || !s.missing.length;
  el('missing').replaceChildren(...s.missing.map(entry => {
    const item = make('li'), button = make('button', '', entry.title);
    button.title = 'İçindekiler sayfasını göster';
    button.onclick = () => chapterDoes('show_page', entry.page);
    item.append(button, make('span', 'soft', entry.ref));
    return item;
  }));
  const list = el('chapter-list');
  while (list.children.length > s.chapters.length) list.lastElementChild.remove();
  while (list.children.length < s.chapters.length) {
    const item = make('li', 'card'), words = make('div'), edit = make('button', '', 'Düzenle'), index = list.children.length;
    words.append(make('strong'), make('span', 'soft'));
    edit.onclick = () => { chapterDoes('select', index); el('chapter-name').focus(); };
    item.append(words, edit);
    list.append(item);
  }
  s.chapters.forEach((chapter, i) => {
    const item = list.children[i], [name, where] = item.firstElementChild.children, now = i === s.selected;
    name.textContent = `${chapter.note ? '⚠ ' : ''}${chapter.title || 'Adsız bölüm'}`;
    where.textContent = `Sayfa ${chapter.page ?? '?'}${chapter.level === 1 ? ' · kısım' : ''}${chapter.note && ` · ${chapter.note}`}`;
    item.classList.toggle('part', chapter.level > 1);
    if (now && !item.hasAttribute('aria-current')) queueMicrotask(() => item.scrollIntoView({ block: 'nearest' }));
    if (now) item.setAttribute('aria-current', 'true'); else item.removeAttribute('aria-current');
    item.lastElementChild.setAttribute('aria-label', `${chapter.title}: Düzenle`);
  });
  const key = s.selected === null ? null : s.selected;
  if (key !== formOf || (document.activeElement !== el('chapter-name') && document.activeElement !== el('chapter-level'))) {
    el('chapter-name').value = s.name;
    el('chapter-level').value = s.level;
  }
  formOf = key;
  el('chapter-heading').textContent = s.name || 'Bölüm';
  el('chapter-form').disabled = s.selected === null || Boolean(s.busy);
  el('save-chapter').disabled = el('remove-chapter').disabled = s.selected === null || Boolean(s.busy);
  el('add-chapter').disabled = !s.can_add || Boolean(s.busy);
  el('chapter-page-label').textContent = s.page.label;
  chapterPage.draw(s.page);
};

el('toc-button').onclick = () => chapterDoes('show_missing');
el('save-chapter').onclick = saveChapter;
el('chapter-name').onkeydown = event => { if (event.key === 'Enter') saveChapter(); };
el('add-chapter').onclick = () => { chapterDoes('add'); el('chapter-name').focus(); };
el('remove-chapter').onclick = () => { formOf = null; tellChapters('remove'); };
el('chapters-back').onclick = () => chapterDoes('back');
screenKeys.chapters = {
  'ctrl+s': () => { saveChapter(); call('save'); },
  'ctrl+pageup': () => chapterPage.turn(-1), 'ctrl+pagedown': () => chapterPage.turn(1),
  'f5': () => chapterDoes('find_again'), 'escape': () => chapterDoes('back'),
  ...undoKeys, ...chapterPage.keys,
};
