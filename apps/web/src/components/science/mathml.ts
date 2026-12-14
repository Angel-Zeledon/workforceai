/**
 * Sanitizers for markup that comes from the server: MathML (equations) and SVG (molecules).
 *
 * Both are WHITELIST based: the input is parsed with `DOMParser`, and a brand new tree is
 * built with only the allowed elements and attributes (text nodes are kept as text). Anything
 * else (scripts, `foreignObject`, `<style>`, links, event handlers, unknown elements, URLs,
 * namespaces tricks, comments, processing instructions) is dropped, so what is returned is safe
 * to put in `dangerouslySetInnerHTML`. An empty string means "nothing safe to show": the caller
 * falls back to the LaTeX / SMILES source.
 */

const MATHML_NS = 'http://www.w3.org/1998/Math/MathML';
const SVG_NS = 'http://www.w3.org/2000/svg';

const MAX_CHARS = 400_000;
const MAX_DEPTH = 64;
const MAX_NODES = 20_000;

const MATHML_ELEMENTS = new Set([
  'math', 'mi', 'mn', 'mo', 'mtext', 'mspace', 'ms', 'mrow', 'mfrac', 'msqrt', 'mroot', 'mstyle',
  'merror', 'mpadded', 'mphantom', 'mfenced', 'menclose', 'msub', 'msup', 'msubsup', 'munder',
  'mover', 'munderover', 'mmultiscripts', 'mprescripts', 'none', 'mtable', 'mtr', 'mtd',
  'mlabeledtr', 'semantics',
]);

const MATHML_ATTRS = new Set([
  'display', 'displaystyle', 'mathvariant', 'mathsize', 'mathcolor', 'mathbackground', 'stretchy',
  'fence', 'separator', 'lspace', 'rspace', 'largeop', 'movablelimits', 'accent', 'accentunder',
  'linethickness', 'columnalign', 'rowalign', 'columnspan', 'rowspan', 'scriptlevel', 'open',
  'close', 'separators', 'notation', 'width', 'height', 'depth', 'voffset', 'form', 'symmetric',
  'minsize', 'maxsize', 'rowspacing', 'columnspacing', 'frame', 'align', 'bevelled', 'numalign',
  'denomalign', 'subscriptshift', 'superscriptshift', 'dir',
]);

/** Attribute values for MathML are lengths, keywords and colours: no URLs or markup. */
const SAFE_VALUE = /^[\w\s.,%#+\-*/()'|:;]*$/;

const SVG_ELEMENTS = new Set([
  'svg', 'g', 'path', 'circle', 'ellipse', 'line', 'polyline', 'polygon', 'rect', 'text', 'tspan',
  'defs', 'clippath', 'lineargradient', 'radialgradient', 'stop', 'title', 'desc',
]);

const SVG_ATTRS = new Set([
  'viewbox', 'width', 'height', 'x', 'y', 'cx', 'cy', 'r', 'rx', 'ry', 'x1', 'x2', 'y1', 'y2', 'd',
  'points', 'fill', 'stroke', 'stroke-width', 'stroke-linecap', 'stroke-linejoin', 'stroke-opacity',
  'stroke-dasharray', 'fill-opacity', 'fill-rule', 'clip-rule', 'opacity', 'transform', 'class',
  'font-family', 'font-size', 'font-weight', 'font-style', 'text-anchor', 'dominant-baseline',
  'offset', 'stop-color', 'stop-opacity', 'preserveaspectratio', 'version', 'id', 'clip-path',
  'gradientunits', 'gradienttransform', 'dx', 'dy', 'style', 'xmlns',
]);

const SVG_CAMEL: Record<string, string> = {
  viewbox: 'viewBox',
  preserveaspectratio: 'preserveAspectRatio',
  gradientunits: 'gradientUnits',
  gradienttransform: 'gradientTransform',
};
const SVG_ELEMENT_CAMEL: Record<string, string> = {
  clippath: 'clipPath',
  lineargradient: 'linearGradient',
  radialgradient: 'radialGradient',
};

/** Paint / geometry values: no `url(` except a local `#id`, no script schemes. */
function safeSvgValue(name: string, value: string): boolean {
  const v = value.trim().toLowerCase();
  if (v.length > 4000) return false;
  if (/javascript:|data:|vbscript:|expression\(|@import|<|>|\\/.test(v)) return false;
  if (name === 'style') {
    return !/url\(|behavior|binding/.test(v) && /^[\w\s:;#.,%()\-+'"]*$/.test(v);
  }
  if (v.includes('url(')) return /^url\(\s*#[\w-]+\s*\)$/.test(v);
  if (name === 'xmlns') return value === SVG_NS;
  return true;
}

interface Walk {
  count: number;
}

function cleanChildren(
  src: Node,
  dst: Node,
  doc: Document,
  ns: string,
  allowedEls: Set<string>,
  allowedAttrs: Set<string>,
  valueOk: (name: string, value: string) => boolean,
  depth: number,
  walk: Walk,
  textInside: Set<string>,
): void {
  if (depth > MAX_DEPTH) return;
  for (const child of Array.from(src.childNodes)) {
    if (++walk.count > MAX_NODES) return;
    if (child.nodeType === 3) {
      // Text only where it can be rendered; whitespace between structural tags is dropped.
      const parent = (src as Element).localName?.toLowerCase();
      if (parent && textInside.has(parent)) dst.appendChild(doc.createTextNode(child.nodeValue ?? ''));
      continue;
    }
    if (child.nodeType !== 1) continue;
    const el = child as Element;
    const name = el.localName.toLowerCase();
    if (!allowedEls.has(name)) {
      // Unknown wrapper: drop it with everything inside (never "unwrap": that could surface payloads).
      continue;
    }
    const outName = ns === SVG_NS ? (SVG_ELEMENT_CAMEL[name] ?? name) : name;
    const copy = doc.createElementNS(ns, outName);
    for (const attr of Array.from(el.attributes)) {
      const an = attr.name.toLowerCase();
      if (an.startsWith('on') || !allowedAttrs.has(an)) continue;
      if (attr.namespaceURI && attr.namespaceURI !== ns && attr.name.includes(':')) continue;
      if (!valueOk(an, attr.value)) continue;
      copy.setAttribute(ns === SVG_NS ? (SVG_CAMEL[an] ?? an) : an, attr.value);
    }
    cleanChildren(el, copy, doc, ns, allowedEls, allowedAttrs, valueOk, depth + 1, walk, textInside);
    dst.appendChild(copy);
  }
}

const MATHML_TEXT = new Set(['mi', 'mn', 'mo', 'mtext', 'ms', 'annotation']);
const SVG_TEXT = new Set(['text', 'tspan', 'title', 'desc']);

/**
 * Returns a clean `<math>` element as a string, or '' when the input has no MathML root.
 * Only whitelisted MathML elements and attributes survive.
 */
export function sanitizeMathML(input: string | null | undefined): string {
  if (!input || input.length > MAX_CHARS || typeof DOMParser === 'undefined') return '';
  const parsed = new DOMParser().parseFromString(`<!doctype html><body>${input}`, 'text/html');
  const root = parsed.body.querySelector('math');
  if (!root) return '';
  const out = parsed.implementation.createHTMLDocument('');
  const math = out.createElementNS(MATHML_NS, 'math');
  const walk: Walk = { count: 0 };
  const valueOk = (_n: string, v: string) => v.length <= 200 && SAFE_VALUE.test(v);
  for (const attr of Array.from(root.attributes)) {
    const an = attr.name.toLowerCase();
    if (MATHML_ATTRS.has(an) && valueOk(an, attr.value)) math.setAttribute(an, attr.value);
  }
  cleanChildren(root, math, out, MATHML_NS, MATHML_ELEMENTS, MATHML_ATTRS, valueOk, 0, walk, MATHML_TEXT);
  out.body.appendChild(math);
  return math.outerHTML;
}

/**
 * Returns a clean `<svg>` string (molecule drawings), or '' when the input is not a valid SVG
 * document. Scripts, `foreignObject`, `<style>`, links, images, event handlers and external URLs
 * are all dropped.
 */
export function sanitizeSvg(input: string | null | undefined): string {
  if (!input || input.length > MAX_CHARS || typeof DOMParser === 'undefined') return '';
  const parsed = new DOMParser().parseFromString(input, 'image/svg+xml');
  const root = parsed.documentElement;
  if (!root || root.localName.toLowerCase() !== 'svg' || parsed.getElementsByTagName('parsererror').length > 0) return '';
  const out = parsed.implementation.createDocument(SVG_NS, 'svg', null);
  const svg = out.documentElement;
  const walk: Walk = { count: 0 };
  for (const attr of Array.from(root.attributes)) {
    const an = attr.name.toLowerCase();
    if (an.startsWith('on') || an.includes(':') || !SVG_ATTRS.has(an) || an === 'xmlns') continue;
    if (safeSvgValue(an, attr.value)) svg.setAttribute(SVG_CAMEL[an] ?? an, attr.value);
  }
  cleanChildren(root, svg, out, SVG_NS, SVG_ELEMENTS, SVG_ATTRS, safeSvgValue, 0, walk, SVG_TEXT);
  return new XMLSerializer().serializeToString(svg);
}
