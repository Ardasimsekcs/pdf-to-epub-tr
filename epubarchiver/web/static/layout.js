'use strict';
// The "Sayfa düzeni" screen.
const tellLayout = teller('layout');
const lineAt = (x, y) => shown.lines.find(({ box: [left, top, width, height] }) =>
  x >= left - 0.005 && x <= left + width + 0.005 && y >= top - 0.002 && y <= top + height + 0.002);
const layoutPage = pageViewer(el('layout-page'), {
  turn: by => tellLayout('step', by),
  click(x, y, event) {
    const line = lineAt(x, y);
    if (event.ctrlKey && line) tellLayout('next_para', line.id);
    else tellLayout('select', line?.id || '');
  },
  menu(x, y, event) {
    const line = lineAt(x, y);
    if (line) tellLayout('select', line.id);
    openMenu(event, [
      ...(line ? [
        ['Kelimeyi düzenle…', () => tellLayout('open_word', x, y)],
        ['Paragraf başını program belirlesin', () => tellLayout('para', 'auto')],
        ['Yeni paragraf başlatsın', () => tellLayout('para', 'forced_on')],
        ['Önceki satırla birleşsin', () => tellLayout('para', 'forced_off')],
      ] : []),
      ...(shown.area ? [['Okunacak alanı kaldır', () => tellLayout('clear_area')]] : []),
    ]);
  },
});

function openMenu(event, items) {
  const menu = el('page-menu');
  if (!items.length) return;
  menu.replaceChildren(...items.map(([label, action]) => {
    const button = make('button', '', label);
    button.setAttribute('role', 'menuitem');
    button.onclick = () => { menu.hidePopover(); action(); };
    return button;
  }));
  menu.showPopover();
  menu.style.left = `${Math.min(event.clientX, innerWidth - menu.offsetWidth - 8)}px`;
  menu.style.top = `${Math.min(event.clientY, innerHeight - menu.offsetHeight - 8)}px`;
  menu.firstElementChild.focus();
}
el('page-menu').addEventListener('keydown', event => {
  const next = { ArrowDown: 'nextElementSibling', ArrowUp: 'previousElementSibling' }[event.key];
  if (next) { event.preventDefault(); document.activeElement[next]?.focus(); }
});

draw.layout = s => {
  el('layout-label').textContent = `${s.page.label}${s.area ? ' · mavi çerçeve okunacak alan' : ''}`;
  layoutPage.draw(s.page, [
    ...(s.area ? [{ className: 'area', box: s.area }] : []),
    ...s.lines.map(line => ({ className: `line ${line.role} ${line.para}${line.id === s.line ? ' chosen' : ''}`, box: line.box, title: line.title })),
    ...s.doubtful.map(word => ({ className: 'doubtful', ...word })),
  ]);
  const roles = el('roles');
  if (!roles.children.length) roles.append(...s.roles.map(([value, name]) => {
    const label = make('label'), radio = make('input');
    Object.assign(radio, { type: 'radio', name: 'role', value });
    radio.onchange = () => tellLayout('role', value);
    label.append(radio, make('span', `swatch ${value}`), name);
    return label;
  }));
  for (const radio of roles.querySelectorAll('input')) {
    radio.checked = radio.value === s.role;
    radio.disabled = !s.line;
  }
  const para = el('para-start');
  para.checked = s.para === 'forced_on';
  para.indeterminate = s.para === 'auto';
  para.disabled = !s.line;
  el('page-done').textContent = s.reviewed ? '✓ Sayfa tamam' : 'Sayfa tamam';
  el('page-done').setAttribute('aria-pressed', s.reviewed);
  el('page-done').className = s.reviewed ? '' : 'primary';
  el('page-done').disabled = !s.scanned;
  el('area-all').disabled = !s.area;
  const list = el('page-list');
  while (list.length < s.pages.length) list.append(new Option());
  s.pages.forEach(([number, mark], i) => {
    const option = list.options[i], label = `${number}${mark && ` · ${mark}`}`;
    if (option.text !== label) option.text = label;
    option.value = number;
  });
  const chosen = [...list.selectedOptions];
  if (chosen.length < 2 && chosen[0]?.value !== String(s.page.number)) list.value = s.page.number;
  if (s.word !== null && !el('word-dialog').open) {
    el('word-text').value = s.word;
    el('word-dialog').showModal();
    el('word-text').select();
  } else if (s.word === null && el('word-dialog').open) {
    el('word-dialog').close();
  }
};

const wantedPages = () => {
  const chosen = [...el('page-list').selectedOptions].map(option => Number(option.value));
  return el('page-panel').open && chosen.length > 1 ? chosen : [shown.page.number];
};
function chooseArea() {
  const button = el('choose-area'), start = button.getAttribute('aria-pressed') !== 'true';
  button.setAttribute('aria-pressed', start);
  layoutPage.choose(start ? corners => {
    button.setAttribute('aria-pressed', 'false');
    if (corners) tellLayout('area', ...corners);
  } : null);
}
// up and down go from line to line
function stepLine(by) {
  const at = shown.lines.findIndex(line => line.id === shown.line);
  const next = shown.lines[at < 0 ? 0 : at + by];
  if (next) tellLayout('select', next.id);
}

el('page-list').onchange = () => {
  const chosen = el('page-list').selectedOptions;
  if (chosen.length === 1) tellLayout('go', Number(chosen[0].value));
};
el('para-start').onchange = event => tellLayout('para', event.target.checked ? 'forced_on' : 'forced_off');
el('page-done').onclick = () => tellLayout('reviewed');
el('choose-area').onclick = chooseArea;
el('area-all').onclick = () => tellLayout('apply_all');
el('read-again').onclick = () => tellLayout('rescan', wantedPages());
el('layout-back').onclick = () => tellLayout('back');
el('word-cancel').onclick = () => tellLayout('close_word');
el('word-save').onclick = () => tellLayout('set_word', el('word-text').value);
el('word-text').onkeydown = event => { if (event.key === 'Enter') { event.preventDefault(); el('word-save').click(); } };
el('word-dialog').addEventListener('cancel', event => { event.preventDefault(); tellLayout('close_word'); });
el('layout-page').addEventListener('dblclick', event => {
  const at = el('layout-page').querySelector('img').getBoundingClientRect();
  tellLayout('open_word', (event.clientX - at.left) / at.width, (event.clientY - at.top) / at.height);
});
el('layout-page').addEventListener('keydown', event => {
  const by = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (by) { event.preventDefault(); stepLine(by); }
});
screenKeys.layout = {
  'pageup': () => layoutPage.turn(-1), 'pagedown': () => layoutPage.turn(1),
  'ctrl+pageup': () => layoutPage.turn(-1), 'ctrl+pagedown': () => layoutPage.turn(1),
  'ctrl+g': () => { el('page-panel').open = true; el('page-list').focus(); },
  'ctrl+r': () => tellLayout('reviewed'), 'ctrl+s': () => call('save'),
  'escape': () => el('choose-area').getAttribute('aria-pressed') === 'true' ? chooseArea() : tellLayout('back'),
  ...undoKeys, ...layoutPage.keys,
};
