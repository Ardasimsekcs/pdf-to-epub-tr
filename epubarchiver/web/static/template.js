'use strict';
// The "EPUB şablonu" screen.
const tellTemplate = teller('template');
const templateFields = ['template-xhtml', 'template-css', 'template-part'].map(el);
let fieldsFilled = null, templateTimer = 0, templateChanged = false, lastField = templateFields[0];

// what was typed goes first, whatever is pressed next
function sendTemplate() {
  clearTimeout(templateTimer);
  if (templateChanged) tellTemplate('edit', ...templateFields.map(field => field.value));
  templateChanged = false;
}
settle.template = sendTemplate;
const templateDoes = (name, ...args) => { sendTemplate(); tellTemplate(name, ...args); };

draw.template = s => {
  const [number, ...texts] = s.fields;
  if (fieldsFilled !== number) {
    fieldsFilled = number;
    templateChanged = false;
    templateFields.forEach((field, i) => { field.value = texts[i]; });
    [el('template-xhtml').placeholder, el('template-css').placeholder] = s.hints;
  }
  redraw(el('presets'), s.presets, ([name, label]) => {
    const button = make('button', '', label);
    button.dataset.name = name;
    button.onclick = () => templateDoes('preset', name);
    return button;
  });
  for (const button of el('presets').children) button.setAttribute('aria-pressed', button.dataset.name === s.preset);
  redraw(el('placeholders'), s.placeholders, ([name, tip]) => {
    const button = make('button', '', name.slice(2, -2));
    button.title = `${tip}: imlecin olduğu yere ekler`;
    button.onmousedown = event => event.preventDefault();  // the cursor stays where it is
    button.onclick = () => { lastField.focus(); document.execCommand('insertText', false, name); };
    return button;
  });
  el('template-errors').hidden = !s.errors.length;
  el('template-errors').textContent = `${s.errors.join('\n')}\nDüzeltene kadar kitapta önceki şablon kullanılır.`;
  if (s.preview && el('preview').srcdoc !== s.preview) el('preview').srcdoc = s.preview;
  const samples = el('template-sample');
  if (samples.length !== s.samples.length || s.samples.some((label, i) => samples.options[i].text !== label)) {
    samples.replaceChildren(...s.samples.map((label, i) => new Option(label, i)));
  }
  samples.value = s.sample;
  el('template-default').checked = s.is_default;
  el('template-default').disabled = s.is_default && s.plain;
};

for (const field of templateFields) {
  field.oninput = () => {
    templateChanged = true;
    clearTimeout(templateTimer);
    templateTimer = setTimeout(sendTemplate, 300);
  };
  field.onfocus = () => { if (field !== el('template-css')) lastField = field; };
}
el('template-sample').onchange = event => templateDoes('sample', Number(event.target.value));
el('template-default').onchange = event => templateDoes('make_default', event.target.checked);
el('template-reset').onclick = () => templateDoes('preset', 'default');
el('template-load').onclick = () => templateDoes('load_file');
el('template-save').onclick = () => templateDoes('save_file');
el('template-done').onclick = () => templateDoes('done');
screenKeys.template = { 'ctrl+s': () => { sendTemplate(); call('save'); }, 'escape': leave };
