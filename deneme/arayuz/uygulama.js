const el = id => document.getElementById(id);
const alan = el('sayfa'), resim = el('goruntu');
let toplam = 0, no = 1, olcek = 0, kenar = 0, istek = 0;   // olcek 0 = genişliğe sığdır
let hazir = new Map();

function yukle(n) {
  if (!hazir.has(n)) hazir.set(n, pywebview.api.sayfa(n).then(async veri => {
    const r = new Image(); r.src = veri; await r.decode(); return r;
  }));
  return hazir.get(n);
}

function boyutla() {
  if (!resim.naturalWidth) return;
  const sigan = alan.clientWidth / resim.naturalWidth;
  resim.style.width = resim.naturalWidth * (olcek || sigan) + 'px';
}

async function goster(n, alttan = false) {
  if (n < 1 || n > toplam) return;
  no = n; kenar = 0;
  const bu = ++istek;
  const r = await yukle(n);
  if (bu !== istek) return;
  resim.src = r.src; await resim.decode().catch(() => {});
  if (bu !== istek) return;
  boyutla();
  alan.scrollTop = alttan ? alan.scrollHeight : 0;
  el('no').textContent = `Sayfa ${n} / ${toplam}`;
  for (const k of [...hazir.keys()]) if (Math.abs(k - n) > 1) hazir.delete(k);
  if (n < toplam) yukle(n + 1);
  if (n > 1) yukle(n - 1);
}

function kitapAcildi(k) {
  if (!k) return;
  el('hata').textContent = k.hata || '';
  if (k.hata) { el('kitap').hidden = true; el('baslangic').hidden = false; return; }
  hazir = new Map(); toplam = k.sayfa; olcek = 0;
  el('ad').textContent = k.ad;
  el('baslangic').hidden = true; el('kitap').hidden = false;
  alan.focus();
  return goster(1);
}

function yakinlastir(kat) {
  const simdi = resim.clientWidth / resim.naturalWidth;
  olcek = Math.min(4, Math.max(0.1, simdi * kat)); boyutla();
}

el('sec').onclick = async () => kitapAcildi(await pywebview.api.pdf_sec());
el('yakin').onclick = () => yakinlastir(1.25);
el('uzak').onclick = () => yakinlastir(0.8);
el('sigdir').onclick = () => { olcek = 0; boyutla(); };
window.onresize = boyutla;

window.addEventListener('wheel', e => {
  if (e.ctrlKey) { e.preventDefault(); if (toplam) yakinlastir(e.deltaY < 0 ? 1.15 : 1 / 1.15); return; }
  if (!alan.contains(e.target) || !e.deltaY) return;
  const yon = e.deltaY > 0 ? 1 : -1;
  const uc = yon > 0 ? alan.scrollTop + alan.clientHeight >= alan.scrollHeight - 1 : alan.scrollTop <= 0;
  if (!uc) { kenar = 0; return; }
  if (kenar === yon) goster(no + yon, yon < 0); else kenar = yon;   // sınırda ikinci hareket sayfa çevirir
}, { passive: false });

window.addEventListener('keydown', e => {
  const t = e.key.toLowerCase();
  if (e.ctrlKey && (t === 'pagedown' || t === 'pageup')) { e.preventDefault(); goster(no + (t === 'pagedown' ? 1 : -1)); return; }
  if (t === 'f5' || (e.ctrlKey && !e.altKey && ['f', 'r', 'p', '+', '-', '=', '0'].includes(t))) e.preventDefault();
});
for (const ad of ['dragover', 'drop']) document.addEventListener(ad, e => e.preventDefault());
