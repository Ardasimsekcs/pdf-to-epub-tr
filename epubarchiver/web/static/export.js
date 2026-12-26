'use strict';
// The "Aktar" screen and the choice of the cover.
const tell = (name, ...args) => call('export', name, args);

function picture(image, message, page) {
  image.hidden = !page.src;
  if (page.src && image.getAttribute('src') !== page.src) image.src = page.src;
  message.textContent = page.error;
}

draw.export = s => {
  // what is being typed is never replaced
  for (const [id, value] of [['book-name', s.name], ['book-author', s.author]]) {
    if (document.activeElement !== el(id)) el(id).value = value;
    el(id).disabled = s.running;
  }
  picture(el('cover'), el('cover-message'), s.cover);
  el('still-open').hidden = !s.waiting;
  el('still-waiting').textContent = `${s.waiting} yer bakmanı bekliyor.`;
  for (const id of ['change-cover', 'look', 'step-check', 'create', 'no-cover', 'front-matter', 'scene-breaks']) el(id).disabled = s.running;
  el('create').textContent = s.running ? 'EPUB oluşturuluyor…' : 'EPUB oluştur';
  el('no-cover').checked = s.no_cover;
  el('front-matter').checked = s.front_matter;
  el('scene-breaks').value = s.scene_breaks;
  el('made').hidden = el('show-folder').hidden = !s.done;
  el('made').textContent = s.done ? `✓ EPUB kaydedildi: ${s.done}` : '';
  const picker = el('cover-picker');
  if (s.pick) {
    picture(el('pick-image'), el('pick-message'), s.pick);
    el('pick-image').alt = `Sayfa ${s.pick.number}`;
    el('pick-number').value = s.pick.number;
    el('pick-number').max = s.pick.pages;
    el('pick-pages').textContent = s.pick.pages;
    el('pick-back').disabled = s.pick.number <= 1;
    el('pick-on').disabled = s.pick.number >= s.pick.pages;
    el('pick-use').disabled = !s.pick.src;
    if (!picker.open) picker.showModal();
  } else if (picker.open) {
    picker.close();
  }
};

for (const id of ['book-name', 'book-author']) {
  el(id).oninput = () => tell('details', el('book-name').value, el('book-author').value);
}
el('change-cover').onclick = () => tell('open_cover');
el('pick-back').onclick = () => tell('show_cover', shown.pick.number - 1);
el('pick-on').onclick = () => tell('show_cover', shown.pick.number + 1);
el('pick-number').onchange = () => tell('show_cover', Number(el('pick-number').value) || 1);
el('pick-use').onclick = () => tell('use_cover');
el('pick-cancel').onclick = () => tell('close_cover');
el('cover-picker').addEventListener('cancel', event => { event.preventDefault(); tell('close_cover'); });
el('no-cover').onchange = event => tell('no_cover', event.target.checked);
el('front-matter').onchange = event => tell('front_matter', event.target.checked);
el('scene-breaks').onchange = event => tell('scene_breaks', event.target.value);
el('show-folder').onclick = () => tell('show_folder');
el('look').onclick = () => tell('look');
el('step-check').onclick = () => tell('back');
el('create').onclick = () => tell('create');
screenKeys.export = { 'ctrl+s': () => call('save') };
