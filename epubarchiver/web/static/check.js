'use strict';
// The "Kontrol et" screen. The text being typed lives here until it is sent, paragraph by
// paragraph; whatever comes back in ui.text is how the book has it. Paragraphs are counted by
// their place among the children of #text, letters with single spaces between the words.
const text = el('text'), title = el('chapter-title'), article = el('sheet-of-text'), view = el('page-view');
const changed = new Set();   // paragraphs typed in since they were last sent
let calls = Promise.resolve();
let answers = 0;             // actions Python has not finished yet
let ahead = '';              // typed meanwhile
let sendTimer = 0, moveTimer = 0, lastParagraph = null, bookTitle = '';

// pywebview answers every call in a thread of its own: only waiting for each keeps their order
const call = (name, ...args) => { calls = calls.then(() => api()[name](...args)).catch(e => api().log_error(String(e))); };

function act(name, ...args) {
  sendTyped();
  answers++;
  call('act', name, args);
}

// --- between the page and the text

const paragraphOf = node => {
  while (node && node.parentNode !== text) node = node.parentNode;
  return node;
};
const numberOf = p => Array.prototype.indexOf.call(text.children, p);
const plain = runs => runs.map(run => run[0]).join('');

function pieces(p) {
  const found = [], walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) found.push(walker.currentNode);
  return found;
}

function runsOf(p) {
  return pieces(p).map(node => {
    const span = node.parentElement.closest('[data-s]');
    // a style still waiting for an answer is not a style of the word yet
    return [node.data, span && span.dataset.m !== 'pending' ? span.dataset.s : 'normal'];
  });
}

function before(p, node, offset) {
  const range = document.createRange();
  range.setStart(p, 0);
  range.setEnd(node, offset);
  return range.toString();
}

function place(node, offset) {
  let p = paragraphOf(node);
  if (!p) {
    p = text.children[Math.min(offset, text.children.length - 1)];
    if (!p) return null;
    node = p;
    offset = 0;
  }
  const raw = p.matches('p') ? before(p, node, offset) : '';
  return { p, number: numberOf(p), raw, column: raw.replace(/\s+/g, ' ').trimStart().length };
}

function selected() {
  const selection = getSelection();
  if (!selection.rangeCount || !text.contains(selection.anchorNode)) return null;
  const range = selection.getRangeAt(0);
  const start = place(range.startContainer, range.startOffset), end = place(range.endContainer, range.endOffset);
  return start && end && { start, end, collapsed: range.collapsed };
}

function pointAt(p, column) {
  const nodes = pieces(p);
  for (const node of nodes) {
    if (column <= node.length) return [node, column];
    column -= node.length;
  }
  const last = nodes.at(-1);
  return last ? [last, last.length] : [p, 0];
}

function select(p, from, to = from) {
  getSelection().setBaseAndExtent(...pointAt(p, from), ...pointAt(p, to));
}

function reveal(target) {
  const box = target.getBoundingClientRect(), room = article.getBoundingClientRect();
  if (box.top < room.top + 40 || box.bottom > room.bottom - 40) article.scrollTop += box.top - room.top - room.height / 2.5;
}

// --- showing the text

function runNodes(runs) {
  return runs.map(([words, style, mark]) => {
    if (style === 'normal' && !mark) return document.createTextNode(words);
    const span = make('span', '', words);
    span.dataset.s = style;
    if (mark) span.dataset.m = mark;
    return span;
  });
}

function build({ kind, runs }) {
  if (kind === 'paragraph') {
    const p = make('p');
    p.append(...runNodes(runs));
    return p;
  }
  const row = make('div', kind === 'scene' ? 'scene' : 'gap');
  row.contentEditable = 'false';
  if (kind === 'scene') {
    row.textContent = '* * *';
    return row;
  }
  const add = make('button', '', 'Ekle'), remove = make('button', '', 'Kaldır');
  add.onclick = () => act('scene', numberOf(row), true);
  remove.onclick = () => act('scene', numberOf(row), false);
  row.append(make('span', 'space', kind === 'gap' ? 'Sahne geçişi' : 'Burada sahne geçişi olabilir'));
  row.append(...(kind === 'gap' ? [remove] : [add, remove]));
  return row;
}

function fill(p, runs) {
  const selection = getSelection(), inside = selection.rangeCount && p.contains(selection.anchorNode) && p.contains(selection.focusNode);
  const kept = inside && [before(p, selection.anchorNode, selection.anchorOffset).length, before(p, selection.focusNode, selection.focusOffset).length];
  p.replaceChildren(...runNodes(runs));
  p.later = null;
  if (kept) select(p, ...kept);
}

// what was typed comes back with its marks; never under the hands of someone still typing
function update(p, runs) {
  if (changed.has(p) || (p === paragraphOf(getSelection().anchorNode) && p.textContent !== plain(runs))) p.later = runs;
  else fill(p, runs);
}

ui.text = t => {
  const kept = !t.whole && !t.caret && document.activeElement === text && selected();
  if (t.whole) {
    changed.clear();
    text.replaceChildren(...t.paragraphs.map(build));
    article.scrollTop = 0;
  } else {
    const old = [...text.children].slice(t.first, t.first + t.removed);
    if (t.typed && old.length === t.paragraphs.length && old.every(p => p.matches('p'))) {
      old.forEach((p, i) => update(p, t.paragraphs[i].runs));
    } else {
      const next = text.children[t.first + t.removed] || null;
      for (const paragraph of t.paragraphs) text.insertBefore(build(paragraph), next);
      for (const p of old) { changed.delete(p); p.remove(); }
    }
  }
  bookTitle = t.title;
  if (document.activeElement !== title) title.textContent = t.title;
  if (t.named) title.contentEditable = 'plaintext-only'; else title.removeAttribute('contenteditable');
  if (kept && !(kept.start.p.isConnected && kept.end.p.isConnected)) {
    const from = text.children[kept.start.number], to = text.children[kept.end.number];
    if (from && to) getSelection().setBaseAndExtent(...pointAt(from, kept.start.column), ...pointAt(to, kept.end.column));
  }
  if (t.caret) {
    const [number, from, to] = t.caret, p = text.children[number];
    if (p?.matches('p')) {
      text.focus({ preventScroll: true });
      select(p, from, to);
      reveal(getSelection().getRangeAt(0).getClientRects().length ? getSelection().getRangeAt(0) : p);
    } else if (p) {
      reveal(p);
    }
  }
  markItem();
};

ui.ready = () => {
  answers = Math.max(0, answers - 1);
  if (answers || !ahead) return;
  const typed = ahead;
  ahead = '';
  document.execCommand('insertText', false, typed);
};

ui.flush = number => {
  sendTyped();
  sendTitle();
  call('flushed', number);
};

function markItem() {
  CSS.highlights.delete('now');
  for (const row of text.querySelectorAll('.now')) row.classList.remove('now');
  const item = shown?.item, p = item && text.children[item.paragraph];
  if (!p) return;
  if (!p.matches('p')) {
    p.classList.add('now');
    return;
  }
  const range = document.createRange();
  range.setStart(...pointAt(p, item.start));
  range.setEnd(...pointAt(p, item.end));
  CSS.highlights.set('now', new Highlight(range));
}

// --- typing

function sendTyped(resting = false) {
  clearTimeout(sendTimer);
  const here = paragraphOf(getSelection().anchorNode);
  for (const p of [...changed]) {
    // an emptied paragraph is deleted, but perhaps the user is about to write it anew
    if (resting && p === here && !p.textContent.trim()) continue;
    changed.delete(p);
    if (p.isConnected) call('act', 'edit', [numberOf(p), runsOf(p)]);
  }
}

function sendTitle() {
  const name = title.textContent.trim();
  if (name && name !== bookTitle) {
    bookTitle = name;
    act('rename', name);
  } else if (!name) {
    title.textContent = bookTitle;
  }
}

text.addEventListener('input', () => {
  const p = paragraphOf(getSelection().anchorNode);
  if (!p) return;
  if (!changed.has(p)) call('typing');
  changed.add(p);
  clearTimeout(sendTimer);
  sendTimer = setTimeout(() => sendTyped(true), 350);
});

text.addEventListener('beforeinput', event => {
  const kind = event.inputType;
  const typed = (event.data ?? event.dataTransfer?.getData('text/plain') ?? '').replace(/\s+/g, ' ');
  if (answers) {
    event.preventDefault();
    if (kind === 'insertText') ahead += typed;
    return;
  }
  const s = selected();
  if (!s || /^(history|format)|Drop$|Drag$/.test(kind)) {
    event.preventDefault();
    return;
  }
  const { start, end, collapsed } = s, across = start.p !== end.p;
  const breaks = kind === 'insertParagraph' || kind === 'insertLineBreak';
  if (across || (breaks && !collapsed)) {
    event.preventDefault();
    act('replace', start.number, start.column, end.number, end.column, kind.startsWith('insert') && !breaks ? typed : '');
    if (breaks) act('split', start.number, start.column);
  } else if (breaks) {
    event.preventDefault();
    act('split', start.number, start.column);
  } else if (collapsed && /^delete.*Backward$/.test(kind) && !start.raw.trim()) {
    event.preventDefault();
    if (start.number > 0) act('merge', start.number);
  } else if (collapsed && /^delete.*Forward$/.test(kind) && !start.p.textContent.slice(start.raw.length).trim()) {
    event.preventDefault();
    if (start.p.nextElementSibling) act('merge', start.number + 1);
  } else if (kind === 'insertFromPaste') {
    event.preventDefault();
    document.execCommand('insertText', false, typed);
  }
});
text.addEventListener('dragstart', event => event.preventDefault());

document.addEventListener('selectionchange', () => {
  const p = paragraphOf(getSelection().anchorNode);
  if (!p || !text.contains(p)) return;
  if (p !== lastParagraph) {
    if (lastParagraph?.isConnected && changed.has(lastParagraph)) sendTyped();
    else if (lastParagraph?.later) fill(lastParagraph, lastParagraph.later);
    lastParagraph = p;
  }
  const range = getSelection().getRangeAt(0);
  const node = range.collapsed || range.startOffset < (range.startContainer.length ?? 0) ? range.startContainer : range.endContainer;
  const style = (node.nodeType === Node.TEXT_NODE ? node.parentElement : node).closest('[data-s]')?.dataset.s || '';
  el('bold').setAttribute('aria-pressed', style.startsWith('bold'));
  el('italic').setAttribute('aria-pressed', style.endsWith('italic'));
  clearTimeout(moveTimer);
  moveTimer = setTimeout(() => {
    const s = !answers && selected();
    if (s) call('act', 'move', [s.start.number, s.start.column]);
  }, 80);
});

title.addEventListener('input', () => call('typing'));
title.addEventListener('blur', sendTitle);
title.addEventListener('keydown', event => {
  if (event.key === 'Escape') title.textContent = bookTitle;
  if (event.key !== 'Enter' && event.key !== 'Escape') return;
  event.preventDefault();
  title.blur();
});

function style(kind) {
  const s = selected();
  if (s) act('style', kind, s.start.number, s.start.column, s.end.number, s.end.column);
}

// --- the PDF page

let zoom = 'page', ratio = 0.7, boxesDrawn = '';

function fitPage() {
  const width = zoom === 'page' ? Math.min(view.clientWidth, view.clientHeight * ratio) : zoom === 'width' ? view.clientWidth : zoom;
  view.className = typeof zoom === 'string' ? `fit-${zoom}` : '';
  el('sheet').style.width = `${Math.floor(width)}px`;
}

function setZoom(value) {
  const sheet = el('sheet'), old = sheet.offsetWidth;
  const x = view.scrollLeft + view.clientWidth / 2, y = view.scrollTop + view.clientHeight / 2;
  zoom = typeof value === 'number' ? Math.min(6000, Math.max(120, old * value)) : value;
  fitPage();
  const grown = sheet.offsetWidth / old;
  view.scrollTo(x * grown - view.clientWidth / 2, y * grown - view.clientHeight / 2);
}

function showBoxes() {
  const image = el('page-image');
  el('boxes').hidden = !image.complete;
  const box = el('boxes').firstElementChild;
  if (!box || !image.complete) return;
  const at = box.getBoundingClientRect(), room = view.getBoundingClientRect();
  if (at.top < room.top || at.bottom > room.bottom) view.scrollTop += at.top - room.top - room.height / 2.5;
  if (at.left < room.left || at.right > room.right) view.scrollLeft += at.left - room.left - 20;
}

function drawPage(page) {
  const image = el('page-image');
  ratio = page.ratio;
  el('page-label').textContent = page.label;
  el('page-message').textContent = page.error || (page.src ? '' : 'Sayfa hazırlanıyor…');
  el('sheet').hidden = !page.src;
  if (page.src && image.getAttribute('src') !== page.src) {
    image.src = page.src;
    image.alt = page.label;
    if (zoom !== 'page') view.scrollTo(0, turnedBack ? view.scrollHeight : 0);
    turnedBack = false;
  }
  fitPage();
  const key = JSON.stringify([page.src, page.boxes]);
  if (key === boxesDrawn) return;
  boxesDrawn = key;
  el('boxes').replaceChildren(...page.boxes.map(([x, y, width, height]) => {
    const box = make('div');
    Object.assign(box.style, { left: `${100 * x}%`, top: `${100 * y}%`, width: `${100 * width}%`, height: `${100 * height}%` });
    return box;
  }));
  showBoxes();
}

let edge = 0, edgeAt = 0, turnedBack = false, drag = null;
function turn(by) {
  turnedBack = by < 0;
  act('step_page', by);
}
el('page-image').onload = showBoxes;
new ResizeObserver(fitPage).observe(view);
view.addEventListener('wheel', event => {
  if (event.ctrlKey) {
    setZoom(event.deltaY < 0 ? 1.15 : 1 / 1.15);
    return;
  }
  // at the edge of the page the second turn of the wheel goes to the next one
  const by = Math.sign(event.deltaY), end = by > 0 ? view.scrollTop + view.clientHeight >= view.scrollHeight - 1 : view.scrollTop <= 0;
  if (!by || !end) {
    edge = 0;
  } else if (event.timeStamp - edgeAt > 120) {
    edgeAt = event.timeStamp;
    if (edge === by) turn(by);
    edge = edge === by ? 0 : by;
  }
}, { passive: true });
view.addEventListener('pointerdown', event => {
  if (event.button === 0) drag = { x: event.clientX, y: event.clientY, left: view.scrollLeft, top: view.scrollTop, moved: false };
});
window.addEventListener('pointermove', event => {
  if (!drag) return;
  const x = event.clientX - drag.x, y = event.clientY - drag.y;
  if (Math.hypot(x, y) > 4) drag.moved = true;
  if (drag.moved) view.scrollTo(drag.left - x, drag.top - y);
});
window.addEventListener('pointerup', event => {
  const clicked = drag && !drag.moved, sheet = el('page-image').getBoundingClientRect();
  drag = null;
  const x = (event.clientX - sheet.left) / sheet.width, y = (event.clientY - sheet.top) / sheet.height;
  if (clicked && x >= 0 && x <= 1 && y >= 0 && y <= 1) act('page_clicked', x, y);
});

// --- the rest of the screen

draw.check = s => {
  const list = el('chapters');
  // kept and changed in place, so that a click never lands on a button just replaced
  while (list.children.length > s.chapters.length) list.lastElementChild.remove();
  while (list.children.length < s.chapters.length) {
    const item = make('li'), button = make('button'), index = list.children.length;
    button.append(make('span'), make('span'));
    button.onclick = () => act('go_chapter', index);
    item.append(button);
    list.append(item);
  }
  s.chapters.forEach((chapter, i) => {
    const button = list.children[i].firstElementChild, [name, mark] = button.children;
    const count = chapter.waiting === null ? '' : chapter.waiting || '✓';
    name.textContent = chapter.title;
    mark.textContent = `${chapter.suspect ? '⚠ ' : ''}${count}`;
    mark.title = chapter.suspect ? 'Bölüm adı doğru okunmamış olabilir' : '';
    mark.setAttribute('aria-label', `${chapter.suspect ? 'adı şüpheli, ' : ''}${chapter.waiting ? `${chapter.waiting} yer bekliyor` : count && 'tamam'}`);
    button.className = chapter.level > 1 ? 'part' : '';
    if (i !== s.section) button.removeAttribute('aria-current');
    else if (!button.hasAttribute('aria-current')) {
      button.setAttribute('aria-current', 'true');
      button.scrollIntoView({ block: 'nearest' });
    }
  });
  const asks = s.bar.yes;
  if (s.term !== el('term-text').textContent) el('term-everywhere').checked = false;
  el('term').hidden = !s.term;
  el('term-text').textContent = s.term;
  el('undo').disabled = !s.undo;
  el('undo').title = `Geri al (Ctrl+Z)${s.undo && `: ${s.undo}`}`;
  el('redo').disabled = !s.redo;
  el('redo').title = `Yinele (Ctrl+Y)${s.redo && `: ${s.redo}`}`;
  el('waiting').textContent = s.waiting === null ? 'Bekleyen …' : `Bekleyen ${s.waiting}`;
  el('waiting').disabled = !s.waiting;
  // one main button at a time: the answer, else the next place, else the book
  el('waiting').className = !asks && s.waiting && !s.auto_mode ? 'primary' : '';
  el('to-export').className = s.waiting === 0 && !asks ? 'primary' : '';
  el('autos').textContent = s.autos === null ? 'Otomatik onaylı …' : `Otomatik onaylı ${s.autos}`;
  el('autos').disabled = !s.autos && !s.auto_mode;
  el('autos').setAttribute('aria-pressed', s.auto_mode);
  el('approve-all').disabled = !s.pending;
  el('ask-text').textContent = s.bar.text;
  el('ask-place').textContent = s.bar.place;
  el('yes').className = asks ? 'primary' : '';
  el('yes').hidden = !asks;
  el('no').hidden = !s.bar.no;
  el('sentence').hidden = !s.bar.sentence;
  el('sentence').title = s.bar.sentence;
  el('previous').disabled = el('next').disabled = !(s.auto_mode ? s.autos : s.waiting);
  drawPage(s.page);
  queueMicrotask(markItem);  // after ui.show has kept the new state
};

function toExport() {
  sendTitle();
  act('to_export');
}

const buttons = {
  undo: () => act('undo'),
  redo: () => act('undo', true),
  bold: () => style('bold'),
  italic: () => style('italic'),
  'make-title': () => act('make_title'),
  waiting: () => act(shown.auto_mode ? 'show_autos' : 'step'),
  autos: () => act('show_autos'),
  'approve-all': () => act('approve_all'),
  yes: () => act('decide', 'yes'),
  no: () => act('decide', 'no'),
  sentence: () => act('decide', 'sentence'),
  'add-term': () => act('add_term', el('term-everywhere').checked),
  'dismiss-term': () => act('dismiss_term'),
  'to-export': toExport,
  'step-export': toExport,
  previous: () => act('step', true),
  next: () => act('step'),
  'zoom-in': () => setZoom(1.25),
  'zoom-out': () => setZoom(0.8),
  'zoom-fit': () => setZoom('page'),
};
for (const [id, action] of Object.entries(buttons)) {
  const button = document.getElementById(id);
  button.onclick = action;
  button.addEventListener('mousedown', event => event.preventDefault());  // the selection stays in the text
}

screenKeys.check = {
  'ctrl+z': buttons.undo, 'ctrl+y': buttons.redo, 'ctrl+shift+z': buttons.redo,
  'ctrl+b': buttons.bold, 'ctrl+i': buttons.italic, 'ctrl+ı': buttons.italic,
  'ctrl+enter': buttons.yes, 'ctrl+shift+enter': buttons.no, 'alt+enter': buttons.sentence,
  'f4': buttons.next, 'f3': buttons.next, 'shift+f4': buttons.previous, 'shift+f3': buttons.previous,
  'alt+pageup': () => act('step_chapter', -1), 'alt+pagedown': () => act('step_chapter', 1),
  'ctrl+pageup': () => turn(-1), 'ctrl+pagedown': () => turn(1),
  'ctrl+s': () => { sendTyped(); sendTitle(); call('save'); },
  'ctrl+0': () => setZoom('page'), 'ctrl+9': () => setZoom('width'),
  'ctrl++': buttons['zoom-in'], 'ctrl+=': buttons['zoom-in'], 'ctrl+shift++': buttons['zoom-in'], 'ctrl+-': buttons['zoom-out'],
};
