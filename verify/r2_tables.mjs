// Node 24: node verify/r2_tables.mjs [ResNet.pdf Attention.pdf]
// Exercise the public analyzer, including text grouping, body anchors and
// collision rejection. The Node PDF.js build supplies the DOM shims.
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { test } from 'node:test';

const services = new URL('../academic-translator/frontend/src/services/', import.meta.url);
registerHooks({
  resolve(specifier, context, next) {
    if (specifier === 'pdfjs-dist') return next('pdfjs-dist/legacy/build/pdf.mjs', context);
    if (specifier.startsWith('.') && context.parentURL?.startsWith(services.href) &&
        existsSync(new URL(specifier + '.ts', context.parentURL))) return next(specifier + '.ts', context);
    return next(specifier, context);
  },
});
const { analyzePage } = await import(new URL('pageLayout.ts', services));
const pdf = await import(new URL('../../node_modules/pdfjs-dist/legacy/build/pdf.mjs', services));

function fixture({ below, grid, decoratedProse = false, captioned = true, tight = false }) {
  const items = [], fnArray = [], argsArray = [];
  const line = (str, x, y, width) => items.push({ str, transform:[10, 0, 0, 10, x, y], width, height:10 });
  const rule = (x, y, w, h) => {
    fnArray.push(pdf.OPS.constructPath);
    argsArray.push([pdf.OPS.stroke, null, [x, y, x+w, y+h]]);
  };
  // The last matching line is a page separator below unrelated prose.
  for (const y of [125, 143, 196, tight ? 237 : 260]) rule(40, y, 235, 0);
  if (grid) {
    rule(110, 125, 0, 71);
    rule(193, 125, 0, 18);
  }
  if (decoratedProse) {
    line('A short introductory title', 40, 138, 150);
    line('This is a paragraph, inside decorative rules.', 40, 158, 230);
    line('The paragraph continues on the next line.', 40, 172, 226);
  } else {
    if (captioned) line('Table 2. Measurements and variance', 40, below ? 212 : 113, 202);
    line('Metric Group Type', 40, 138, 128);
    line('Reading', 202, 138, 40);
    line('Mean', 65, 158, 25);
    line('23.5', 170, 158, 23);
    line('Variance', 63, 172, 40);
    line('5.13', 136, 172, 22);
    line('Combined', 40, 186, 53);
  }
  line('Body copy resumes beneath the table.', 40, tight ? 211 : 245, 197);
  if (tight) line('There is a short rule below this sentence.', 40, 224, 223);
  line('The adjacent column must remain intact.', 315, 138, 225);
  line('A second line in the other column.', 315, 154, 200);
  return analyzePage({ numPages: 1 }, {
    pageNumber: 1, rotate: 0, commonObjs: { has: () => false },
    getViewport: () => ({ width:600, height:800, userUnit:1, transform:[1,0,0,1,0,0] }),
    getTextContent: () => ({ items }), getOperatorList: () => ({ fnArray, argsArray }),
  });
}

for (const below of [false, true]) for (const grid of [false, true]) {
  test(`${grid ? 'merged grid' : 'three rules'}, caption ${below ? 'below' : 'above'}`, async () => {
    const { blocks, reviewReasons } = await fixture({ below, grid });
    assert.deepEqual(reviewReasons, []);
    assert.deepEqual(blocks.filter(b => b.x < 300 && b.y > 120 && b.y < 196).map(b => b.text), []);
    assert.ok(blocks.some(b => b.role === 'caption' && b.text.startsWith('Table 2.')));
    assert.ok(blocks.some(b => b.text.startsWith('Body copy')));
    assert.ok(blocks.some(b => b.text.startsWith('The adjacent')));
  });
}
test('parallel decorative rules around column text do not establish a table', async () => {
  const { blocks } = await fixture({ decoratedProse:true });
  assert.ok(blocks.some(b => b.text.includes('A short introductory title')));
  assert.ok(blocks.some(b => b.text.includes('This is a paragraph')));
});
test('repeated internal dividers can establish an uncaptioned grid', async () => {
  const { blocks, reviewReasons } = await fixture({ grid:true, captioned:false });
  assert.deepEqual(reviewReasons, []);
  assert.deepEqual(blocks.filter(b => b.x < 300).map(b => b.text), ['Body copy resumes beneath the table.']);
});
test('a nearby rule below a table does not absorb the next paragraph', async () => {
  const { blocks } = await fixture({ grid:true, tight:true });
  assert.ok(blocks.some(b => b.text.startsWith('Body copy')));
  assert.ok(blocks.some(b => b.text.includes('below this sentence.')));
});

async function inspect(file, pages) {
  const doc = await pdf.getDocument({data:Uint8Array.from(readFileSync(file)), verbosity:0}).promise;
  try {
    for (const [n, heading, bottom] of pages) {
      const { blocks, reviewReasons } = await analyzePage(doc, await doc.getPage(n));
      assert.ok(blocks.some(b => b.role === 'caption' && b.text.startsWith(heading)), heading);
      assert.deepEqual(blocks.filter(b => b.y < bottom && b.role !== 'caption').map(b => b.text), []);
      assert.deepEqual(reviewReasons.filter(r => r.region.y < bottom), []);
      assert.ok(blocks.some(b => b.y > bottom && b.role === 'body'), 'body survives');
    }
  } finally {
    await doc.destroy();
  }
}
const [resnet, attention] = process.argv.slice(2);
if (resnet) test('ResNet top table including merged rows', () => inspect(resnet, [[5,'Table 1.',219]]));
if (attention) test('Attention ruled table headers and body', () => inspect(attention, [
  [6,'Table 1:',187], [8,'Table 2:',244], [9,'Table 3:',384], [10,'Table 4:',237],
]));
