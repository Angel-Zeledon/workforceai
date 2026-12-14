import { describe, expect, it } from 'vitest';
import { sanitizeMathML, sanitizeSvg } from './mathml';

describe('sanitizeMathML', () => {
  it('keeps a normal equation', () => {
    const out = sanitizeMathML('<math display="block"><mfrac><mi>x</mi><mn>2</mn></mfrac><mo>+</mo><msqrt><mi>y</mi></msqrt></math>');
    expect(out).toContain('<mfrac>');
    expect(out).toContain('<mi>x</mi>');
    expect(out).toContain('display="block"');
    expect(out).toContain('<msqrt>');
  });

  it('drops scripts, event handlers, links, styles and unknown elements', () => {
    const hostile =
      '<math onload="alert(1)" href="javascript:alert(1)"><mi onclick="alert(2)" style="x" class="a" id="i">x</mi>' +
      '<script>alert(3)</script><a href="javascript:alert(4)"><mi>z</mi></a><iframe src="//evil"></iframe>' +
      '<mtext><img src=x onerror=alert(5)></mtext><annotation-xml encoding="text/html"><svg onload=alert(6)></svg></annotation-xml>' +
      '<mglyph src="x"/><mn xlink:href="javascript:alert(7)">1</mn></math>';
    const out = sanitizeMathML(hostile);
    expect(out).toContain('<mi>x</mi>');
    for (const bad of ['script', 'alert', 'onclick', 'onload', 'onerror', 'href', 'iframe', 'img', 'svg', 'style', 'javascript', 'mglyph', 'annotation', 'class=', 'id=']) {
      expect(out.toLowerCase(), bad).not.toContain(bad);
    }
  });

  it('removes attribute values that carry urls or markup', () => {
    const out = sanitizeMathML('<math><mspace width="url(javascript:1)"/><mspace height="1em"/><mpadded width="&lt;x&gt;"/></math>');
    expect(out).not.toContain('url(');
    expect(out).not.toContain('&lt;x');
    expect(out).toContain('height="1em"');
  });

  it('returns empty when there is no math root, or for empty or oversized input', () => {
    expect(sanitizeMathML('<p>hello</p>')).toBe('');
    expect(sanitizeMathML('')).toBe('');
    expect(sanitizeMathML(null)).toBe('');
    expect(sanitizeMathML(`<math>${'<mi>x</mi>'.repeat(60_000)}</math>`)).toBe('');
  });

  it('does not surface text of dropped elements outside math', () => {
    const out = sanitizeMathML('<math><mrow>1</mrow><mi>a</mi></math><script>alert(1)</script>');
    expect(out.startsWith('<math')).toBe(true);
    expect(out).not.toContain('alert');
  });
});

describe('sanitizeSvg', () => {
  const ok = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" width="100" height="100"><path d="M0 0L10 10" stroke="#333" stroke-width="2" fill="none"/><text x="1" y="2">N</text></svg>';

  it('keeps a molecule drawing', () => {
    const out = sanitizeSvg(ok);
    expect(out).toContain('viewBox="0 0 10 10"');
    expect(out).toContain('<path');
    expect(out).toContain('>N</text>');
  });

  it('strips script, foreignObject, event handlers, links and javascript urls', () => {
    const hostile =
      '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" onload="alert(1)">' +
      '<script>alert(2)</script><foreignObject><body xmlns="http://www.w3.org/1999/xhtml" onload="alert(3)"/></foreignObject>' +
      '<a xlink:href="javascript:alert(4)"><rect width="5" height="5" onclick="alert(5)" fill="url(javascript:alert(6))"/></a>' +
      '<use href="#x"/><image href="http://evil/x.png"/><style>@import url(http://evil)</style>' +
      '<circle r="3" style="fill:url(http://evil/x)" stroke="red"/><path d="M0 0" fill="javascript:alert(7)"/></svg>';
    const out = sanitizeSvg(hostile);
    expect(out).toContain('<circle');
    expect(out).toContain('stroke="red"');
    for (const bad of ['script', 'alert', 'foreignObject', 'onload', 'onclick', 'href', 'javascript', '<a', '<use', '<image', '<style', 'evil', 'url(']) {
      expect(out, bad).not.toContain(bad);
    }
  });

  it('rejects non-svg roots and malformed documents', () => {
    expect(sanitizeSvg('<html><body onload="x()"></body></html>')).toBe('');
    expect(sanitizeSvg('<svg><g></svg')).toBe('');
    expect(sanitizeSvg('')).toBe('');
    expect(sanitizeSvg(undefined)).toBe('');
  });
});
