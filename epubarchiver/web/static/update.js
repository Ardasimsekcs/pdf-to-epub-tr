'use strict';
// The "Güncelleme" screen.
const tellUpdate = teller('update');
const updateHeads = {
  checking: ['Yeni sürüm aranıyor…', ''],
  none: ['Yeni sürüm bulunamadı', 'İnternet bağlantın yoksa sonra yeniden dene.'],
  ready: ['Yeni sürüm hazır', ''],
  installed: ['Güncelleme kuruldu', 'Programı yeniden açınca yeni sürüm kullanılır.'],
};

draw.update = s => {
  const [head, text] = updateHeads[s.phase], ready = s.phase === 'ready';
  el('update-head').textContent = head;
  el('update-text').textContent = ready ? `Sürüm ${s.version}` : text;
  el('update-current').textContent = `Kullandığın sürüm: ${s.current}`;
  el('update-buttons').hidden = !ready;
  el('update-install').textContent = s.by_hand ? 'İndirme sayfasını aç' : 'Güncelle';
  for (const id of ['update-install', 'update-later', 'update-file']) el(id).disabled = Boolean(s.busy);
  el('update-notes').hidden = !ready;
  el('update-list').textContent = s.notes || 'Bu sürüm için not yazılmamış.';
};

el('update-install').onclick = () => tellUpdate('install');
el('update-later').onclick = () => tellUpdate('later');
el('update-file').onclick = () => tellUpdate('load_file', el('update-sha').value);
screenKeys.update = { 'escape': leave };
