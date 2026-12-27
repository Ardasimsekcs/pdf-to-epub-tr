'use strict';
// The "Ayarlar" screen. The fields are read only when a button is pressed.
const tellSettings = teller('settings');
const settingBoxes = { auto_update_check: 'set-updates', telemetry_consent: 'set-reports', auto_style_scan: 'set-styles', auto_approve_styles: 'set-approve' };
const settingChoices = ['colour', 'theme', 'scene_break_style'];
const settingFields = { workers: 'set-workers', low_conf: 'set-conf', tesseract_path: 'set-tesseract' };
const chosenOf = name => document.querySelector(`#settings input[name="${name}"]:checked`).value;
let settingsFilled = null;

draw.settings = s => {
  el('settings-template').hidden = !s.book;
  el('set-workers').max = s.cpus;
  const [number, values] = s.fields;
  if (settingsFilled === number) return;
  settingsFilled = number;
  for (const name of settingChoices) document.querySelector(`#settings input[name="${name}"][value="${values[name]}"]`).checked = true;
  for (const [name, id] of Object.entries(settingBoxes)) el(id).checked = values[name];
  for (const [name, id] of Object.entries(settingFields)) el(id).value = values[name] ?? '';
  look(values.colour, values.theme);
};

function settingValues() {
  const values = {};
  for (const name of settingChoices) values[name] = chosenOf(name);
  for (const [name, id] of Object.entries(settingBoxes)) values[name] = el(id).checked;
  for (const [name, id] of Object.entries(settingFields)) {
    const field = el(id);
    values[name] = field.type === 'number' ? (field.value === '' ? null : Number(field.value)) : field.value;
  }
  return values;
}

for (const radio of document.querySelectorAll('#settings input[name="colour"], #settings input[name="theme"]')) {
  radio.onchange = () => look(chosenOf('colour'), chosenOf('theme'));
}
el('settings-save').onclick = () => tellSettings('save', settingValues());
el('settings-cancel').onclick = leave;
el('set-browse').onclick = () => tellSettings('browse', settingValues());
el('settings-template').onclick = () => tellSettings('edit_template', settingValues());
screenKeys.settings = { 'ctrl+s': () => el('settings-save').click(), 'escape': leave };
