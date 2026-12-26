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

const draw = {
  welcome(s) {
    el('intro').hidden = !s.intro;
    el('consent').hidden = !s.consent;
    el('begin').hidden = s.consent;
  },

  start(s) {
    el('pick').disabled = Boolean(s.busy);
    el('library').hidden = !s.books.length;
    el('books').replaceChildren(...s.books.map(book => {
      const item = make('li'), cover = make('div', 'cover'), open = make('button', '', book.action);
      cover.append(make('span', '', book.title));
      open.setAttribute('aria-label', `${book.title}: ${book.action}`);
      open.disabled = Boolean(s.busy);
      open.onclick = () => api().open_recent(book.path);
      item.title = book.path;
      item.append(cover, make('strong', '', book.pending), open);
      if (book.epub) {
        const folder = make('button', '', 'Klasörde göster');
        folder.setAttribute('aria-label', `${book.title}: EPUB'ı klasörde göster`);
        folder.onclick = () => api().show_epub(book.path);
        item.append(folder);
      }
      return item;
    }));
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
}

window.ui = {
  show(state) {
    const text = JSON.stringify(state);
    if (text === drawn) return;
    drawn = text;
    draw[state.screen](state);
    for (const name of document.querySelectorAll('.book-title')) name.textContent = state.title || '';
    for (const info of document.querySelectorAll('.book-info')) info.textContent = state.info || '';
    for (const home of document.querySelectorAll('.home')) home.disabled = Boolean(state.running || state.busy);
    if (state.busy) ui.notice(state.busy, true);
    else if (shown && shown.busy) el('notice').hidden = true;
    const moved = !shown || shown.screen !== state.screen;
    shown = state;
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

const shortcuts = {
  'ctrl+o': () => api().pick_pdf(),
  'ctrl+shift+o': () => api().pick_project(),
  'ctrl+q': () => api().quit(),
  'escape': () => { if (shown.screen === 'scan' && shown.running) api().stop(); },
};
const screenKeys = {};  // shortcuts of one screen only, by its name
// away from the text: a name being typed keeps its own undo
const undoKeys = Object.fromEntries([['ctrl+z', false], ['ctrl+y', true], ['ctrl+shift+z', true]].map(([key, redo]) => [key, () => {
  if (document.activeElement.matches('input:not([type="checkbox"], [type="radio"])')) document.execCommand(redo ? 'redo' : 'undo');
  else act('undo', redo);
}]));
const browserKeys = new Set(['f3', 'shift+f3', 'f5', 'f7', 'ctrl+f', 'ctrl+g', 'ctrl+j', 'ctrl+p', 'ctrl+r', 'ctrl+s', 'ctrl+u',
  'ctrl++', 'ctrl+-', 'ctrl+=', 'ctrl+0', 'ctrl+shift++', 'ctrl+shift+r', 'ctrl+f5', 'alt+arrowleft', 'alt+arrowright']);

window.addEventListener('keydown', event => {
  // on a Turkish keyboard Ctrl+Alt is AltGr: it types characters and is never a shortcut
  if (event.ctrlKey && event.altKey) return;
  const key = (event.ctrlKey ? 'ctrl+' : '') + (event.altKey ? 'alt+' : '') + (event.shiftKey ? 'shift+' : '') + event.key.toLowerCase();
  if (browserKeys.has(key)) event.preventDefault();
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
