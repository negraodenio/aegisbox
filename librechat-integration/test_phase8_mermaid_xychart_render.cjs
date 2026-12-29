#!/usr/bin/env node
/**
 * Phase 8 proof test: runs the real bundled Mermaid v11.17.2 engine from the
 * LibreChat client build against the exact `xychart-beta` blocks emitted by
 * `backend/talk_to_data/charts.py`, passes the SVG through DOMPurify with the
 * same profile as `sanitizeMermaidSvg`, and asserts valid non-empty SVG bar plots.
 */
'use strict';

const assert = require('assert');
const path = require('path');

const CLIENT_NODE_MODULES = path.resolve(
  __dirname,
  '..',
  '..',
  '..',
  '_isolated_librechat_build',
  'node_modules',
);

const { JSDOM } = require(path.join(CLIENT_NODE_MODULES, 'jsdom'));
const createDOMPurify = require(path.join(CLIENT_NODE_MODULES, 'dompurify'));

async function main() {
  const dom = new JSDOM('<!DOCTYPE html><html><body><div id="root"></div></body></html>', {
    pretendToBeVisual: true,
  });
  global.window = dom.window;
  global.document = dom.window.document;
  global.DOMParser = dom.window.DOMParser;
  global.XMLSerializer = dom.window.XMLSerializer;
  global.SVGElement = dom.window.SVGElement;
  global.HTMLElement = dom.window.HTMLElement;
  global.CSSStyleSheet = class {
    constructor() {
      this.cssRules = [];
    }
    replaceSync() {}
    insertRule(rule) {
      this.cssRules.push({ cssText: rule });
    }
  };
  if (!dom.window.SVGElement.prototype.getBBox) {
    dom.window.SVGElement.prototype.getBBox = function getBBox() {
      const txt = (this.textContent || '').trim();
      return { x: 0, y: 0, width: Math.max(20, txt.length * 8), height: 16 };
    };
  }

  const DOMPurify = createDOMPurify(dom.window);
  const mermaidUrl =
    'file:///' +
    path.join(CLIENT_NODE_MODULES, 'mermaid', 'dist', 'mermaid.esm.mjs').replace(/\\/g, '/');
  const mod = await import(mermaidUrl);
  const mermaid = mod.default;
  mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'neutral' });

  const cases = [
    {
      name: 'basic_pt',
      bars: 2,
      mustContain: ['Quantidade (unid.) por Categoria', 'Alfa', 'Beta'],
      code: [
        'xychart-beta',
        '    title "Quantidade (unid.) por Categoria"',
        '    x-axis "Categoria" ["Alfa", "Beta"]',
        '    y-axis "Quantidade (unid.)" 0 --> 20',
        '    bar [10, 20]',
      ].join('\n'),
    },
    {
      name: 'accents_eur',
      bars: 3,
      mustContain: ['Faturação', 'Norte (PT)', 'Lisboa/Tejo', 'Algarve 100%'],
      code: [
        'xychart-beta',
        '    title "Faturação (€) por Região"',
        '    x-axis "Região" ["Norte (PT)", "Lisboa/Tejo", "Algarve 100%"]',
        '    y-axis "Faturação (€)" 0 --> 38500.50',
        '    bar [12500.00, 38500.50, 9400.25]',
      ].join('\n'),
    },
    {
      name: 'negative_and_zero',
      bars: 3,
      mustContain: ['Saldo por Mês', 'Jan', 'Fev', 'Mar'],
      code: [
        'xychart-beta',
        '    title "Saldo por Mês"',
        '    x-axis "Mês" ["Jan", "Fev", "Mar"]',
        '    y-axis "Saldo" -20 --> 15.5',
        '    bar [-20, 0, 15.5]',
      ].join('\n'),
    },
    {
      name: 'twelve_bars',
      bars: 12,
      mustContain: ['Total por Item', 'R0', 'R11'],
      code: [
        'xychart-beta',
        '    title "Total por Item"',
        '    x-axis "Item" ["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11"]',
        '    y-axis "Total" 0 --> 11',
        '    bar [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]',
      ].join('\n'),
    },
  ];

  for (const c of cases) {
    const parsed = await mermaid.parse(c.code);
    assert.strictEqual(parsed.diagramType, 'xychart', `${c.name}: expected diagramType=xychart`);
    const { svg } = await mermaid.render(`phase8_${c.name}`, c.code);
    const sanitized = new dom.window.XMLSerializer().serializeToString(
      DOMPurify.sanitize(svg, {
        USE_PROFILES: { svg: true, svgFilters: true, html: true },
        ADD_TAGS: ['foreignObject', 'use', 'switch'],
        ADD_ATTR: [
          'dominant-baseline',
          'text-anchor',
          'requiredFeatures',
          'systemLanguage',
          'xmlns:xlink',
        ],
        HTML_INTEGRATION_POINTS: { foreignobject: true },
        RETURN_DOM_FRAGMENT: true,
      }),
    );
    const svgDoc = new dom.window.DOMParser().parseFromString(sanitized, 'image/svg+xml');
    assert.strictEqual(svgDoc.querySelector('parsererror'), null, `${c.name}: SVG parsererror`);
    const svgEl = svgDoc.querySelector('svg');
    assert.ok(svgEl, `${c.name}: missing <svg> root`);
    assert.strictEqual(svgEl.getAttribute('viewBox'), '0 0 700 500', `${c.name}: unexpected viewBox`);
    assert.ok(sanitized.includes('bar-plot'), `${c.name}: missing bar-plot group`);
    const rectCount = svgDoc.querySelectorAll('rect').length;
    assert.ok(
      rectCount >= c.bars + 1,
      `${c.name}: expected >= ${c.bars + 1} <rect> elements, got ${rectCount}`,
    );
    for (const token of c.mustContain) {
      assert.ok(sanitized.includes(token), `${c.name}: missing label/title "${token}"`);
    }
  }

  console.log(
    `PHASE8_MERMAID_XYCHART_RENDER_PASS (${cases.length}/${cases.length} charts rendered to valid sanitized SVG)`,
  );
}

main().catch((err) => {
  console.error('PHASE8_MERMAID_XYCHART_RENDER_FAIL:', err);
  process.exit(1);
});
