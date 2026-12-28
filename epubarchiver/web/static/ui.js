'use strict';
// Python sends the whole state (ui.show); this file only draws it and reports what the user
// did. Book text and file names go in through textContent only, never as HTML.
const el = id => document.getElementById(id);
const api = () => window.pywebview.api;

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function look(colour, theme) {
  document.documentElement.dataset.renk = colour;
  document.documentElement.dataset.tema = theme;
}

let bookAction = null, questionReturn = null;

function restoreBookFocus(s) {
  if (!bookAction || !s || s.screen !== 'start' || s.busy || el('question').open || questions.length) return;
  const still = s.books.findIndex(b => b.path === bookAction.path);
  if (still >= 0 && !bookAction.pending) return;
  const at = still >= 0 ? still : bookAction.at;
  bookAction = null;
  const rows = el('books').children;
  if (rows.length) {
    const target = rows[Math.min(at, rows.length - 1)];
    const btn = target.querySelector('.book-more') || target.querySelector('button');
    if (btn && !btn.disabled) btn.focus();
  } else if (!el('pick').disabled) {
    el('pick').focus();
  }
}

const draw = {
  welcome(s) {
    el('intro').hidden = !s.intro;
    el('consent').hidden = !s.consent;
    el('begin').hidden = s.consent;
  },

  start(s) {
    el('pick').disabled = Boolean(s.busy);
    el('library').hidden = !s.books.length;
    el('update-card').hidden = !s.update;
    el('update-new').textContent = `Yeni sürüm hazır: ${s.update}`;
    el('update-look').disabled = Boolean(s.busy);
    const busy = Boolean(s.busy);
    redraw(el('books'), s.books.map(book => ({ ...book, busy })), (book, index) => {
      const item = make('li'), cover = make('div', 'cover'), open = make('button', '', book.action);
      const more = make('button', 'book-more', '⋯');
      let wasOpen = false;
      const openBookMenu = place => openMenu(place, [
        ['Listeden kaldır', () => { bookAction = { path: book.path, at: index, pending: true }; api().remove_recent(book.path); }],
        ['Proje dosyasını da sil…', () => { bookAction = { path: book.path, at: index, pending: false }; api().delete_recent(book.path); }],
      ], more);
      more.type = 'button';
      more.setAttribute('aria-haspopup', 'menu');
      more.setAttribute('aria-label', `${book.title}: diğer işlemler`);
      more.title = 'Diğer işlemler';
      more.disabled = book.busy;
      more.onpointerdown = () => { wasOpen = el('page-menu').matches(':popover-open'); };
      more.onclick = () => {
        if (book.busy) return;
        const closes = wasOpen;
        wasOpen = false;
        if (!closes) {
          const at = more.getBoundingClientRect();
          openBookMenu({ clientX: at.left, clientY: at.bottom + 4 });
        }
      };
      cover.append(make('span', '', book.title), more);
      open.setAttribute('aria-label', `${book.title}: ${book.action}`);
      open.disabled = book.busy;
      open.onclick = () => api().open_recent(book.path);
      item.title = book.path;
      item.oncontextmenu = event => {
        event.preventDefault();
        if (!book.busy) openBookMenu(event);
      };
      item.append(cover, make('strong', '', book.pending), open);
      if (book.epub) {
        const folder = make('button', '', 'Klasörde göster');
        folder.setAttribute('aria-label', `${book.title}: EPUB'ı klasörde göster`);
        folder.onclick = () => api().show_epub(book.path);
        item.append(folder);
      }
      return item;
    });
    if (s.busy && bookAction) bookAction.pending = true;
    restoreBookFocus(s);
  },

  scan(s) {
    const known = s.total > 0, bar = document.querySelector('#scan .progress');
    el('phase').textContent = s.phase;
    el('counts').hidden = !known;
    el('count').textContent = `${s.done} / ${s.total}`;
    el('eta').textContent = s.eta;
    bar.classList.toggle('unknown', !known);
    bar.firstElementChild.style.width = known ? `${100 * s.done / s.total}%` : '';
    bar.setAttribute('aria-valuemax', s.total);
    if (known) bar.setAttribute('aria-valuenow', s.done); else bar.removeAttribute('aria-valuenow');
    el('notes').hidden = !s.notes.length;
    el('notes').replaceChildren(...s.notes.map(note => make('li', '', note)));
    el('hint').textContent = s.hint;
    el('hint').hidden = !s.hint;
    el('scan-look').disabled = !s.look;
    const button = el('scan-button');
    button.hidden = !s.button;
    button.textContent = s.button;
    button.disabled = s.stopping;
    button.className = s.running ? '' : 'primary';
    button.onclick = () => s.running ? api().stop() : api().resume_scan();
  },
};

const nameOf = screen => screen.dataset.screen || screen.id;
const questions = [];
let shown = null, drawn = '', noticeTimer = 0;

function nextQuestion() {
  const box = el('question');
  if (box.open || !questions.length) return;
  const q = questions[0];
  if (bookAction) bookAction.pending = true;
  if (!questionReturn && shown?.screen === 'start') {
    const active = document.activeElement;
    if (active && active !== document.body && !box.contains(active)) questionReturn = active;
  }
  el('question-title').textContent = q.title;
  el('question-text').textContent = q.text;
  const focus = q.primary || q.cancel;
  el('question-choices').replaceChildren(...q.choices.map(c => {
    const button = make('button', c.key === q.primary ? 'primary' : '', c.label);
    button.onclick = () => answer(c.key);
    button.autofocus = c.key === focus;
    return button;
  }));
  box.showModal();
}

function answer(key) {
  const q = questions.shift();
  el('question').close();
  api().answer(q.id, key);
  nextQuestion();
  if (!questions.length && !el('question').open && key !== 'yes' && shown?.screen === 'start') {
    const hadBook = Boolean(bookAction);
    restoreBookFocus(shown);
    const back = questionReturn;
    questionReturn = null;
    if (!hadBook && back?.isConnected && back.offsetParent && !back.disabled) back.focus();
  }
}

window.ui = {
  show(state) {
    const text = JSON.stringify(state);
    if (text === drawn) return;
    drawn = text;
    draw[state.screen](state);
    if (state.screen !== 'settings') look(...state.look);  // there the choice is tried out
    for (const name of document.querySelectorAll('.book-title')) name.textContent = state.title || '';
    for (const info of document.querySelectorAll('.book-info')) info.textContent = state.info || '';
    for (const button of document.querySelectorAll('.home, .menu, .back')) button.disabled = Boolean(state.running || state.busy);
    if (state.busy) ui.notice(state.busy, true);
    else if (shown && shown.busy) el('notice').hidden = true;
    const moved = !shown || shown.screen !== state.screen;
    shown = state;
    if (moved && state.screen !== 'start') bookAction = questionReturn = null;
    if (!moved) return;
    for (const screen of document.querySelectorAll('.screen')) screen.hidden = nameOf(screen) !== state.screen;
    // the first heading takes the focus, so that a screen reader says where we are
    [...document.querySelectorAll('.screen:not([hidden]) h2[tabindex]')].find(h => h.offsetParent)?.focus();
  },
  notice(text, stays = false) {
    clearTimeout(noticeTimer);
    el('notice').textContent = text;
    el('notice').hidden = false;
    if (!stays) noticeTimer = setTimeout(() => { el('notice').hidden = true; }, 6000);
  },
  ask(question) {
    questions.push(question);
    nextQuestion();
  },
};

el('scan-look').onclick = () => api().look();
el('pick').onclick = () => api().pick_pdf();
el('manual').onclick = () => api().manual();
for (const home of document.querySelectorAll('.home')) home.onclick = () => api().home();
el('begin').onclick = () => api().welcomed(false);
el('deny').onclick = () => api().welcomed(false);
el('allow').onclick = () => api().welcomed(true);
el('question').addEventListener('cancel', event => { event.preventDefault(); answer(questions[0].cancel); });

let menuReturn = null;

function openMenu(event, items, returnTo = null) {
  const menu = el('page-menu');
  if (!items.length) return;
  menuReturn = returnTo;
  menu.replaceChildren(...items.map(([label, action]) => {
    const button = make('button', '', label);
    button.setAttribute('role', 'menuitem');
    button.onclick = () => { menuReturn = null; menu.hidePopover(); action(); };
    return button;
  }));
  menu.style.left = 0;  // room to be as wide as it needs
  menu.showPopover();
  menu.style.left = `${Math.min(event.clientX, innerWidth - menu.offsetWidth - 8)}px`;
  menu.style.top = `${Math.min(event.clientY, innerHeight - menu.offsetHeight - 8)}px`;
  menu.firstElementChild.focus();
}
el('page-menu').addEventListener('toggle', event => {
  if (event.newState === 'closed' && menuReturn) {
    const back = menuReturn;
    menuReturn = null;
    if (back.isConnected && back.offsetParent) back.focus();
  }
});
el('page-menu').addEventListener('keydown', event => {
  const next = { ArrowDown: 'nextElementSibling', ArrowUp: 'previousElementSibling' }[event.key];
  if (next) { event.preventDefault(); document.activeElement[next]?.focus(); }
});

// the "Menü" button of every screen: name of the screen, label, whether it needs an open book
const places = [
  ['chapters', 'Bölümler', true], ['layout', 'Sayfa düzeni', true], ['terms', 'Sözlük', true], ['find', 'Bul', true],
  ['template', 'Şablon', true], ['settings', 'Ayarlar', false], ['report', 'Hata bildir', false],
];
const settle = {};  // by screen: sends what was typed there, before anything else happens

function goTo(screen) {
  settle[shown.screen]?.();
  if (shown.screen === 'check') act('go', screen); else call('go', screen);
}

// from a screen of the menu to where the user was
function leave() {
  settle[shown.screen]?.();
  call('back');
}
for (const button of document.querySelectorAll('.back')) button.onclick = leave;

// Rows are made again only when they have changed, so that a click never lands on one just
// replaced; the row that had the focus keeps it.
function redraw(list, rows, build) {
  const key = JSON.stringify(rows);
  if (list.drawn === key) return;
  list.drawn = key;
  const at = [...list.children].findIndex(row => row.contains(document.activeElement));
  const which = at < 0 ? 0 : [...list.children[at].querySelectorAll('button')].indexOf(document.activeElement);
  list.replaceChildren(...rows.map(build));
  if (at >= 0) list.children[Math.min(at, rows.length - 1)]?.querySelectorAll('button')[which]?.focus();
}

const showKeys = () => el('keys').showModal();
const help = () => [
  ['Kısayollar (F1)', showKeys],
  ['Kullanım kılavuzu', () => api().manual()],
  ...(shown.screen === 'update' ? [] : [['Güncelleme', () => goTo('update')]]),
  ['Günlük klasörünü aç', () => api().logs()],
  ...(shown.book ? [['Eğitim verisini dışa aktar', () => { settle[shown.screen]?.(); call('export_training'); }]] : []),
];
el('keys-hint').onclick = showKeys;
el('keys-close').onclick = () => el('keys').close();
el('update-look').onclick = () => goTo('update');

function openSceneBreak() {
  settle[shown.screen]?.();
  if (shown.screen === 'check') act('open_scene_break');
  else call('open_scene_break');
}

for (const header of document.querySelectorAll('.screen:not(#welcome) > header')) {
  const button = make('button', 'menu', 'Menü');
  let wasOpen = false;
  button.setAttribute('aria-haspopup', 'menu');
  button.onpointerdown = () => { wasOpen = el('page-menu').matches(':popover-open'); };
  button.onclick = () => {
    const at = button.getBoundingClientRect(), closes = wasOpen;
    wasOpen = false;
    const place = { clientX: at.left, clientY: at.bottom + 4 };
    const bookPlaces = places.filter(([name, , book]) => book && name !== shown.screen);
    const otherPlaces = places.filter(([name, , book]) => !book && name !== shown.screen);
    if (!closes) openMenu(place, [
      ...(shown.book ? [...bookPlaces.map(([name, label]) => [label, () => goTo(name)]), ['Sahne geçişi', openSceneBreak]] : []),
      ...otherPlaces.map(([name, label]) => [label, () => goTo(name)]),
      ['Yardım', () => openMenu(place, help())],
    ]);
  };
  header.append(button);
}

const shortcuts = {
  'f1': showKeys,
  'ctrl+o': () => api().pick_pdf(),
  'ctrl+shift+o': () => api().pick_project(),
  'ctrl+shift+s': () => { if (shown.book) { settle[shown.screen]?.(); call('save_as'); } },
  'ctrl+shift+t': () => { if (shown.book) { settle[shown.screen]?.(); call('scan_rest'); } },
  'ctrl+q': () => api().quit(),
  'escape': () => { if (shown.screen === 'scan' && shown.running) api().stop(); },
};
const screenKeys = {};  // shortcuts of one screen only, by its name
// away from the text: a name being typed keeps its own undo
const undoKeys = Object.fromEntries([['ctrl+z', false], ['ctrl+y', true], ['ctrl+shift+z', true]].map(([key, redo]) => [key, () => {
  if (document.activeElement.matches('input:not([type="checkbox"], [type="radio"])')) document.execCommand(redo ? 'redo' : 'undo');
  else act('undo', redo);
}]));
const browserKeys = new Set(['f1', 'f3', 'shift+f3', 'f5', 'f7', 'ctrl+f', 'ctrl+g', 'ctrl+j', 'ctrl+p', 'ctrl+r', 'ctrl+s', 'ctrl+t', 'ctrl+u',
  'ctrl++', 'ctrl+-', 'ctrl+=', 'ctrl+0', 'ctrl+shift++', 'ctrl+shift+r', 'ctrl+f5', 'alt+arrowleft', 'alt+arrowright']);

window.addEventListener('keydown', event => {
  // on a Turkish keyboard Ctrl+Alt is AltGr: it types characters and is never a shortcut
  if (event.ctrlKey && event.altKey) return;
  const key = (event.ctrlKey ? 'ctrl+' : '') + (event.altKey ? 'alt+' : '') + (event.shiftKey ? 'shift+' : '') + event.key.toLowerCase();
  if (browserKeys.has(key)) event.preventDefault();
  if (key === 'escape' && shown?.stoppable && !document.querySelector('dialog[open], :popover-open')) { api().stop(); return; }
  const action = screenKeys[shown?.screen]?.[key] || shortcuts[key];
  if (!action || !shown || document.querySelector('dialog[open], :popover-open')) return;
  event.preventDefault();
  if (!event.repeat) action();
});
window.addEventListener('wheel', event => { if (event.ctrlKey) event.preventDefault(); }, { passive: false });

// Files: Python hears the drop itself, only it can see the path (web/app.py)
let dragTimer = 0;
for (const name of ['dragover', 'drop']) document.addEventListener(name, event => {
  event.preventDefault();
  clearTimeout(dragTimer);
  const files = event.dataTransfer?.types.includes('Files');
  el('drop-here').hidden = !(name === 'dragover' && files && !shown?.busy && !shown?.running && !el('question').open);
  dragTimer = setTimeout(() => { el('drop-here').hidden = true; }, 250);
});

window.addEventListener('error', event => window.pywebview?.api?.log_error?.(`${event.message} (${event.filename}:${event.lineno})`));
window.addEventListener('unhandledrejection', event => window.pywebview?.api?.log_error?.(String(event.reason?.stack || event.reason)));
