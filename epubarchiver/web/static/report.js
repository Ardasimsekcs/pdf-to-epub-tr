'use strict';
// The "Hata bildir" screen. The text stays in its field until the report is sent.
const tellReport = teller('report');
const reportPage = pageViewer(el('report-page'), { turn: by => tellReport('step', by) });
let reportsSent = 0;

const reportArgs = () => [el('report-text').value, el('report-image').checked, el('report-near').checked && el('report-image').checked,
  el('report-toc').checked && !el('report-toc').disabled, el('report-kind').value];

draw.report = s => {
  if (el('report-kind').length === 1) el('report-kind').append(...s.kinds.map(kind => new Option(kind, kind)));
  if (reportsSent !== s.sent) {
    reportsSent = s.sent;
    el('report-text').value = el('report-kind').value = '';
  }
  for (const id of ['report-boxes', 'report-side']) el(id).hidden = !s.page;
  el('report-toc').disabled = !s.toc;
  el('report-toc').parentElement.title = s.toc ? '' : 'Bu kitapta içindekiler sayfası bulunamadı';
  for (const id of ['report-send', 'report-save']) el(id).disabled = Boolean(s.busy);
  if (!s.page) return;
  el('report-label').textContent = `Gönderilecek sayfa: ${s.page.number}`;
  reportPage.draw(s.page);
};

el('report-image').onchange = event => {
  el('report-near').disabled = !event.target.checked;
  el('report-side').classList.toggle('off', !event.target.checked);
};
el('report-send').onclick = () => tellReport('send', ...reportArgs());
el('report-save').onclick = () => tellReport('save_file', ...reportArgs());
screenKeys.report = {
  'ctrl+pageup': () => reportPage.turn(-1), 'ctrl+pagedown': () => reportPage.turn(1), 'escape': leave, ...reportPage.keys,
};
