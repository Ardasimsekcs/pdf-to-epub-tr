'use strict';
// The "Kontrol et" screen. The text being typed lives here until it is sent, paragraph by
// paragraph; whatever comes back in ui.text is how the book has it. Paragraphs are counted by
// their place among the children of #text, letters with single spaces between the words.
const text = el('text'), title = el('chapter-title'), article = el('sheet-of-text');
const changed = new Set();   // paragraphs typed in since they were last sent
let answers = 0;             // actions Python has not finished yet
let ahead = '';              // typed meanwhile
let sendTimer = 0, moveTimer = 0, lastParagraph = null, bookTitle = '';
let lastSceneMark = null, lastSceneMarkKey = '';
let sbTimer = 0, sbChanged = false, sbRevision = null, sbReturn = null, lastTextSelection = null;

const SB_TAGS = {
  p: 'span', div: 'span', span: 'span', br: 'br', hr: 'span',
  b: 'b', i: 'i', em: 'em', strong: 'strong', small: 'small', sup: 'sup', sub: 'sub',
};

function buildSceneNodes(nodes) {
  const out = [];
  for (const item of nodes || []) {
    if (typeof item === 'string') {
      out.push(document.createTextNode(item));
    } else if (Array.isArray(item) && item.length === 2) {
      const [tag, children] = item, mapped = SB_TAGS[tag];
      if (!mapped) continue;
      const node = make(mapped, tag === 'hr' ? 'sb-hr' : (tag === 'p' || tag === 'div') ? 'sb-block' : '');
      if (tag !== 'br' && tag !== 'hr') node.append(...buildSceneNodes(children));
      out.push(node);
    }
  }
  return out;
}

function fillSceneMark(btn, mark, slot) {
  if (!mark) {
    btn.textContent = slot === 'scene' ? '* * *' : 'Sahne geçişi';
    return;
  }
  if (mark.kind === 'code') btn.replaceChildren(...buildSceneNodes(mark[slot]));
  else btn.textContent = mark[slot];
}

function updateSceneMarks(mark) {
  const key = JSON.stringify(mark);
  lastSceneMark = mark;
  if (key === lastSceneMarkKey) return;
  lastSceneMarkKey = key;
  for (const btn of text.querySelectorAll('button.scene-mark')) fillSceneMark(btn, mark, btn.dataset.slot);
}

function captureTextSelection() {
  const s = selected();
  if (!s || !s.start.p.matches('p') || !s.end.p.matches('p')) return null;
  return {
    startEl: s.start.p,
    endEl: s.end.p,
    startCol: s.start.column,
    endCol: s.end.column,
  };
}

function validSavedSelection(sel) {
  return Boolean(sel && sel.startEl?.isConnected && sel.endEl?.isConnected && sel.startEl.matches('p') && sel.endEl.matches('p'));
}

function openSceneDialogFrom(trigger) {
  const active = document.activeElement;
  const sel = captureTextSelection() || (validSavedSelection(lastTextSelection) ? lastTextSelection : null);
  const focus = active === text || active === document.body ? (sel ? text : null) : (active || trigger);
  sbReturn = { focus, selection: focus === text ? sel : null, scroll: article.scrollTop };
  settle.check();
  act('open_scene_break');
}

function sceneMarkButton(slot) {
  const btn = make('button', 'scene-mark');
  btn.type = 'button';
  btn.dataset.slot = slot;
  btn.title = 'Sahne geçişini değiştir';
  btn.setAttribute('aria-label', 'Sahne geçişini değiştir');
  btn.addEventListener('mousedown', event => event.preventDefault());
  btn.onclick = event => { event.stopPropagation(); openSceneDialogFrom(btn); };
  fillSceneMark(btn, lastSceneMark, slot);
  return btn;
}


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
    row.append(sceneMarkButton('scene'));
    return row;
  }
  const remove = make('button', '', 'Kaldır');
  remove.type = 'button';
  remove.addEventListener('mousedown', event => event.preventDefault());
  remove.onclick = () => act('scene', numberOf(row), false);
  if (kind === 'gap') {
    const wrap = make('span', 'space');
    wrap.append(sceneMarkButton('gap'));
    row.append(wrap, remove);
    return row;
  }
  const add = make('button', '', 'Ekle');
  add.type = 'button';
  add.addEventListener('mousedown', event => event.preventDefault());
  add.onclick = () => act('scene', numberOf(row), true);
  row.append(make('span', 'space', 'Burada sahne geçişi olabilir'), add, remove);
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
    lastTextSelection = null;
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
      const saved = { startEl: p, endEl: p, startCol: from, endCol: to };
      lastTextSelection = saved;
      if (el('scene-dialog').open) {
        reveal(p);
        sbReturn = { focus: text, selection: saved, scroll: article.scrollTop };
      } else {
        text.focus({ preventScroll: true });
        select(p, from, to);
        reveal(getSelection().getRangeAt(0).getClientRects().length ? getSelection().getRangeAt(0) : p);
      }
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
  settle.check();
  settle[shown.screen]?.();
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
  lastTextSelection = captureTextSelection() || lastTextSelection;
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
  const cap = captureTextSelection();
  if (cap) lastTextSelection = cap;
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
  el('page-label').textContent = s.page.label;
  viewer.draw(s.page);
  updateSceneMarks(s.scene_mark);
  drawSceneDialog(s.scene_dialog);
  queueMicrotask(markItem);  // after ui.show has kept the new state
};

function sendSceneDraft() {
  clearTimeout(sbTimer);
  if (!sbChanged) return;
  sbChanged = false;
  const mode = el('sb-mode-code').checked ? 'code' : el('sb-mode-text').checked ? 'text' : 'space';
  act('edit_scene_break', mode, el('sb-text').value, el('sb-code').value);
}

function restoreAfterSceneDialog(saved) {
  if (!saved) {
    if (document.activeElement === text) text.blur();
    return;
  }
  const scroll = saved.scroll;
  if (saved.focus === text) {
    if (validSavedSelection(saved.selection) && text.offsetParent) {
      const sel = saved.selection;
      text.focus({ preventScroll: true });
      getSelection().setBaseAndExtent(...pointAt(sel.startEl, sel.startCol), ...pointAt(sel.endEl, sel.endCol));
      article.scrollTop = scroll;
    } else if (document.activeElement === text) {
      text.blur();
    }
    return;
  }
  if (saved.focus?.isConnected && saved.focus.offsetParent) {
    saved.focus.focus({ preventScroll: true });
    article.scrollTop = scroll;
  } else if (document.activeElement === text) {
    text.blur();
  }
}

function drawSceneDialog(d) {
  const dialog = el('scene-dialog');
  if (!d) {
    if (dialog.open) {
      clearTimeout(sbTimer);
      sbChanged = false;
      sbRevision = null;
      dialog.close();
      const saved = sbReturn;
      sbReturn = null;
      restoreAfterSceneDialog(saved);
    }
    return;
  }
  if (d.revision !== sbRevision) {
    sbRevision = d.revision;
    sbChanged = false;
    el('sb-text').value = d.text;
    el('sb-code').value = d.code;
  }
  const trimmed = d.text.trim();
  el('sb-preset-asterisks').setAttribute('aria-pressed', d.mode === 'text' && trimmed === '* * *');
  el('sb-preset-asterism').setAttribute('aria-pressed', d.mode === 'text' && trimmed === '⁂');
  el('sb-preset-space').setAttribute('aria-pressed', d.mode === 'space');
  el('sb-mode-text').checked = d.mode === 'text';
  el('sb-mode-code').checked = d.mode === 'code';
  el('sb-text-wrap').hidden = d.mode !== 'text';
  el('sb-code-wrap').hidden = d.mode !== 'code';
  const status = el('sb-status');
  const note = d.error || d.warning;
  status.hidden = !note;
  status.textContent = note;
  el('sb-apply').disabled = !d.ok;
  if (d.preview && el('sb-preview').srcdoc !== d.preview) el('sb-preview').srcdoc = d.preview;
  if (!dialog.open) {
    if (!sbReturn) {
      const sel = captureTextSelection() || (validSavedSelection(lastTextSelection) ? lastTextSelection : null);
      sbReturn = { focus: sel ? text : null, selection: sel, scroll: article.scrollTop };
    }
    dialog.showModal();
    if (d.mode === 'text') el('sb-text').focus();
    else if (d.mode === 'code') el('sb-code').focus();
    else el('sb-preset-space').focus();
  }
}

function queueSceneDraft() {
  sbChanged = true;
  clearTimeout(sbTimer);
  sbTimer = setTimeout(sendSceneDraft, 200);
}

function changeSceneMode(mode) {
  clearTimeout(sbTimer);
  sbChanged = false;
  act('edit_scene_break', mode, el('sb-text').value, el('sb-code').value);
}

function applySceneBreak() {
  sendSceneDraft();
  act('apply_scene_break');
}

function cancelSceneBreak() {
  clearTimeout(sbTimer);
  sbChanged = false;
  act('close_scene_break');
}

el('sb-preset-asterisks').onclick = () => { sendSceneDraft(); act('preset_scene_break', 'asterisks'); };
el('sb-preset-asterism').onclick = () => { sendSceneDraft(); act('preset_scene_break', 'asterism'); };
el('sb-preset-space').onclick = () => { sendSceneDraft(); act('preset_scene_break', 'space'); };
el('sb-mode-text').onchange = () => { if (el('sb-mode-text').checked) changeSceneMode('text'); };
el('sb-mode-code').onchange = () => { if (el('sb-mode-code').checked) changeSceneMode('code'); };
el('sb-text').oninput = queueSceneDraft;
el('sb-code').oninput = queueSceneDraft;
el('sb-text').addEventListener('keydown', event => {
  if (event.key === 'Enter') { event.preventDefault(); applySceneBreak(); }
});
el('sb-apply').onclick = applySceneBreak;
el('sb-cancel').onclick = cancelSceneBreak;
el('scene-dialog').addEventListener('cancel', event => { event.preventDefault(); cancelSceneBreak(); });

const viewer = pageViewer(el('page-view'), {
  click: (x, y) => act('page_clicked', x, y),
  turn: by => act('step_page', by),
});

settle.check = () => { sendTyped(); sendTitle(); };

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
  'to-export': () => goTo('export'),
  'step-export': () => goTo('export'),
  'step-scan': () => goTo('scan'),
  'to-chapters': () => goTo('chapters'),
  'page-label': () => goTo('layout'),
  previous: () => act('step', true),
  next: () => act('step'),
  'zoom-in': () => viewer.zoom(1.25),
  'zoom-out': () => viewer.zoom(0.8),
  'zoom-fit': () => viewer.zoom('page'),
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
  'ctrl+pageup': () => viewer.turn(-1), 'ctrl+pagedown': () => viewer.turn(1), 'ctrl+e': () => goTo('export'),
  'ctrl+s': () => { settle.check(); call('save'); },
  ...viewer.keys,
};
