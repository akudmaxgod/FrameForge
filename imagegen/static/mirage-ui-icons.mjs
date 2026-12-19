const svgNamespace = 'http://www.w3.org/2000/svg';
const legacyMarks = new Map(Object.entries({
  '↗': 'external', '↑': 'upload', '⬆': 'upload', '📥': 'download', '📁': 'folder',
  '✓': 'check', '×': 'close', '✕': 'close', '✖': 'close', '⚙': 'settings',
  '＋': 'plus', '▦': 'grid', '▣': 'grid', '◫': 'grid', '◌': 'clock', '⚡': 'bolt',
  '▶': 'play', '▷': 'play', '⏸': 'pause', 'Ⅱ': 'pause', '⏹': 'stop',
  '🎬': 'cinema', '🎞': 'cinema', '📷': 'cinema', '📜': 'document', '📋': 'copy',
  '🔍': 'search', '🔗': 'link', '🔌': 'link', '💾': 'save', '🗑': 'trash',
  '←': 'left', '→': 'right', '‹': 'previous', '›': 'next', '«': 'previous', '»': 'next',
  '↶': 'undo', '↩': 'undo', '↷': 'redo', '↻': 'refresh', '🔄': 'refresh',
  '⛶': 'expand', '🌐': 'globe', '⚠': 'warning', '✨': 'bolt', '🚀': 'play',
  '♙': 'people', '♧': 'bolt', '♜': 'box', '♢': 'image',
}));
const leadingMark = /^(Ⅱ|[^\p{L}\p{N}\s]+)(?:\s+|$)/u;
const iconNames = { close: 'Закрыть', trash: 'Удалить', expand: 'Полный экран',
  left: 'Назад', right: 'Далее', previous: 'Назад', next: 'Далее' };
const trailingMark = /\s+([^\p{L}\p{N}\s]+)$/u;

export function mirageIcon(name) {
  const svg = document.createElementNS(svgNamespace, 'svg');
  svg.setAttribute('class', 'mirage-ui-icon');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  svg.setAttribute('viewBox', '0 0 24 24');
  const use = document.createElementNS(svgNamespace, 'use');
  use.setAttribute('href', '/mirage-icons.svg?v=1#' + name);
  svg.append(use);
  return svg;
}

export function setIconLabel(element, text, explicitIcon, { preserveName = false } = {}) {
  if (!text && !explicitIcon) return element;
  const first = text.match(leadingMark);
  const last = !first && text.match(trailingMark);
  const legacyName = legacyMarks.get((first?.[1] || last?.[1] || '').replaceAll('\uFE0F', ''));
  const name = explicitIcon || legacyName;
  if (!name) {
    element.textContent = text;
    return element;
  }
  const label = legacyName ? (first ? text.slice(first[0].length) : text.slice(0, -last[0].length)) : text;
  const graphic = mirageIcon(name);
  element.classList.add('mirage-icon-label');
  element.replaceChildren(...(last ? [document.createTextNode(label), graphic] : [graphic, document.createTextNode(label)]));
  element.classList.toggle('mirage-icon-after', Boolean(last));
  element.classList.toggle('mirage-icon-only', !label);
  if (preserveName && label && text !== label) element.setAttribute('aria-label', text);
  if (!label && element.localName === 'button' && !element.hasAttribute('aria-label') && iconNames[name]) {
    element.setAttribute('aria-label', iconNames[name]);
  }
  return element;
}
