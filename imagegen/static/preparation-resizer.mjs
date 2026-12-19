const preference = 'frameforge-preparation-panel-width';

export function mountPreparationResizer(handle) {
  const shell = handle.parentElement;
  const compact = matchMedia('(max-width: 1050px)');
  const narrow = matchMedia('(max-width: 760px)');
  const defaultWidth = () => compact.matches ? 288 : 344;
  const minWidth = 256;
  const maxWidth = () => Math.max(minWidth, Math.min(560, shell.clientWidth - 440));
  let desired = null;
  let width = defaultWidth();
  let drag = null;
  try {
    const stored = Number(localStorage.getItem(preference));
    if (Number.isFinite(stored) && stored >= minWidth) desired = stored;
  } catch {}

  function apply(next = desired ?? defaultWidth()) {
    const max = maxWidth();
    width = Math.round(Math.max(minWidth, Math.min(max, next)));
    shell.style.setProperty('--prep-panel-width', width + 'px');
    handle.setAttribute('aria-valuemin', String(minWidth));
    handle.setAttribute('aria-valuemax', String(max));
    handle.setAttribute('aria-valuenow', String(width));
    handle.setAttribute('aria-valuetext', width + ' пикселей');
  }

  function save() {
    try {
      if (desired === null) localStorage.removeItem(preference);
      else localStorage.setItem(preference, String(desired));
    } catch {}
  }

  handle.addEventListener('pointerdown', event => {
    if (event.button !== 0 || drag || narrow.matches) return;
    event.preventDefault();
    handle.focus({ preventScroll: true });
    handle.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, x: event.clientX, width, previous: desired, changed: false };
    shell.classList.add('preparation-resizing');
  });

  handle.addEventListener('pointermove', event => {
    if (drag?.id !== event.pointerId || event.clientX === drag.x && !drag.changed) return;
    apply(drag.width + event.clientX - drag.x);
    drag.changed = true;
    desired = width;
  });

  handle.addEventListener('pointercancel', event => {
    if (drag?.id !== event.pointerId) return;
    desired = drag.previous;
    drag.changed = false;
    apply();
  });

  handle.addEventListener('lostpointercapture', event => {
    if (drag?.id !== event.pointerId) return;
    if (drag.changed) save();
    drag = null;
    shell.classList.remove('preparation-resizing');
  });

  handle.addEventListener('keydown', event => {
    const targets = {
      ArrowLeft: width - 16,
      ArrowRight: width + 16,
      Home: minWidth,
      End: maxWidth(),
    };
    if (!Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    apply(targets[event.key]);
    desired = width;
    save();
  });

  handle.addEventListener('dblclick', () => {
    desired = null;
    save();
    apply();
  });

  window.addEventListener('resize', () => apply());
  apply();
}
