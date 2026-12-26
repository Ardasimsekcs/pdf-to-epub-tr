'use strict';
// Shared by the screens that work on the open book: calls that keep their order, and the
// picture of a PDF page with zoom, panning and boxes on it.

// pywebview answers every call in a thread of its own: only waiting for each keeps their order
let calls = Promise.resolve();
const call = (name, ...args) => { calls = calls.then(() => api()[name](...args)).catch(e => api().log_error(String(e))); };
const teller = screen => (name, ...args) => call('tell', screen, name, args);

function placed(className, [x, y, width, height], title) {
  const box = make('div', className);
  Object.assign(box.style, { left: `${100 * x}%`, top: `${100 * y}%`, width: `${100 * width}%`, height: `${100 * height}%` });
  if (title) box.title = title;
  return box;
}

// does: click(x, y, event), menu(x, y, event), turn(by); places are fractions of the page
function pageViewer(view, does) {
  const message = make('p', 'soft page-message'), sheet = make('div', 'sheet'), image = make('img'), boxes = make('div', 'boxes');
  let size = 'page', ratio = 0.7, drawnBoxes = '';
  let edge = 0, edgeAt = 0, turnedBack = false, drag = null, choosing = null;
  image.alt = '';
  image.draggable = false;
  sheet.append(image, boxes);
  view.append(message, sheet);

  function fit() {
    const width = size === 'page' ? Math.min(view.clientWidth, view.clientHeight * ratio) : size === 'width' ? view.clientWidth : size;
    view.classList.toggle('fit-page', size === 'page');
    view.classList.toggle('fit-width', size === 'width');
    sheet.style.width = `${Math.floor(width)}px`;
  }

  function zoom(value) {
    const old = sheet.offsetWidth;
    const x = view.scrollLeft + view.clientWidth / 2, y = view.scrollTop + view.clientHeight / 2;
    size = typeof value === 'number' ? Math.min(6000, Math.max(120, old * value)) : value;
    fit();
    const grown = sheet.offsetWidth / old;
    view.scrollTo(x * grown - view.clientWidth / 2, y * grown - view.clientHeight / 2);
  }

  function showBoxes() {
    boxes.hidden = !image.complete;
    const box = boxes.querySelector('.found');
    if (!box || !image.complete) return;
    const at = box.getBoundingClientRect(), room = view.getBoundingClientRect();
    if (at.top < room.top || at.bottom > room.bottom) view.scrollTop += at.top - room.top - room.height / 2.5;
    if (at.left < room.left || at.right > room.right) view.scrollLeft += at.left - room.left - 20;
  }

  function draw(page, more = []) {
    ratio = page.ratio;
    message.textContent = page.error || (page.src ? '' : 'Sayfa hazırlanıyor…');
    sheet.hidden = !page.src;
    if (page.src && image.getAttribute('src') !== page.src) {
      image.src = page.src;
      image.alt = page.label;
      if (size !== 'page') view.scrollTo(0, turnedBack ? view.scrollHeight : 0);
      turnedBack = false;
    }
    fit();
    const key = JSON.stringify([page.src, page.boxes, more]);
    if (key === drawnBoxes) return;
    drawnBoxes = key;
    boxes.replaceChildren(...page.boxes.map(box => placed('found', box)), ...more.map(m => placed(m.className, m.box, m.title)));
    showBoxes();
  }

  function turn(by) {
    turnedBack = by < 0;
    does.turn(by);
  }

  // where on the page; `inside` is false beside it
  function point(event) {
    const at = image.getBoundingClientRect();
    const x = (event.clientX - at.left) / at.width, y = (event.clientY - at.top) / at.height;
    return { x: Math.min(1, Math.max(0, x)), y: Math.min(1, Math.max(0, y)), inside: x >= 0 && x <= 1 && y >= 0 && y <= 1 };
  }

  // the next drag draws a frame, given to `done` as two corners (nothing if it is given up)
  function choose(done) {
    choosing?.done(null);
    choosing = done && { done, from: null, frame: null };
    view.classList.toggle('choosing', Boolean(done));
  }
  function chosen(corners) {
    const { done, frame } = choosing;
    choosing = null;
    frame?.remove();
    view.classList.remove('choosing');
    done(corners);
  }

  image.onload = () => {
    if (image.naturalHeight) ratio = image.naturalWidth / image.naturalHeight;
    fit();
    showBoxes();
  };
  new ResizeObserver(fit).observe(view);
  view.addEventListener('wheel', event => {
    if (event.ctrlKey) {
      zoom(event.deltaY < 0 ? 1.15 : 1 / 1.15);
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
    if (event.button !== 0) return;
    if (choosing) {
      choosing.from = point(event);
      choosing.frame = placed('frame', [0, 0, 0, 0]);
      boxes.append(choosing.frame);
    } else {
      drag = { x: event.clientX, y: event.clientY, left: view.scrollLeft, top: view.scrollTop, moved: false };
    }
  });
  window.addEventListener('pointermove', event => {
    if (choosing?.from) {
      const a = choosing.from, b = point(event);
      const box = [Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(a.x - b.x), Math.abs(a.y - b.y)];
      choosing.frame.style.cssText = placed('', box).style.cssText;
    }
    if (!drag) return;
    const x = event.clientX - drag.x, y = event.clientY - drag.y;
    if (Math.hypot(x, y) > 4) drag.moved = true;
    if (drag.moved) view.scrollTo(drag.left - x, drag.top - y);
  });
  window.addEventListener('pointerup', event => {
    if (choosing?.from) {
      const a = choosing.from, b = point(event);
      chosen([a.x, a.y, b.x, b.y]);
      return;
    }
    const clicked = drag && !drag.moved, at = point(event);
    drag = null;
    if (clicked && at.inside) does.click?.(at.x, at.y, event);
  });
  view.addEventListener('contextmenu', event => {
    event.preventDefault();
    const at = point(event);
    if (at.inside) does.menu?.(at.x, at.y, event);
  });

  const keys = {
    'ctrl+0': () => zoom('page'), 'ctrl+9': () => zoom('width'),
    'ctrl++': () => zoom(1.25), 'ctrl+=': () => zoom(1.25), 'ctrl+shift++': () => zoom(1.25), 'ctrl+-': () => zoom(0.8),
  };
  return { draw, zoom, turn, choose, keys };
}
