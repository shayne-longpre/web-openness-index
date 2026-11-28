// Build-time dependency: marked. The resulting document needs no server or dependencies.
// Run: node scripts/build_review_html.mjs
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { Marked } = await import(require.resolve('marked'));
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const documents = [
  ['ready', 'Ready signals & test coverage', 'docs/readiness-core.md'],
  ['live', 'Latest changes & live tests', 'docs/validation-2026-11-28.md'],
  ['followup', 'Latest review & priorities', 'docs/adversarial-review-2026-11-27.md'],
  ['signals', 'Signal table', 'docs/signals.md'],
  ['review', 'Detailed review', 'docs/review-2026-11.md'],
  ['start', 'Start here', 'docs/START_HERE.md'],
  ['validation', 'Validation criteria', 'docs/validation.md'],
  ['readme', 'Project README', 'README.md'],
  ['architecture', 'Architecture', 'docs/architecture.md'],
  ['plots', 'Planned plots', 'docs/plots.md'],
  ['analysis', 'Analysis workflow', 'docs/analysis.md'],
  ['sampling', 'Choosing domains', 'docs/methodology/pilot_sampling.md'],
  ['scoring', 'Scoring scope', 'docs/methodology/scoring.md'],
  ['contributing', 'Contributing', 'CONTRIBUTING.md'],
  ['scanner', 'Scanner policy', 'docs/scanner.md'],
  ['deployment', 'Deployment', 'docs/deployment.md'],
  ['operations', 'Batch operations', 'docs/operations.md'],
  ['smoke', 'Live smoke tests', 'docs/smoke_test.md'],
  ['browser', 'August browser canary', 'docs/browser_canary.md'],
  ['coverage', 'Coverage note', 'docs/measurement_coverage.md'],
  ['scanner-site', 'Scanner identity site', 'deploy/scanner-site/README.md'],
  ['runbook', 'Deployment runbook', 'deploy/operations/README.md'],
].map(([id, label, path]) => ({ id, label, path, absolute: resolve(root, path) }));
const byPath = new Map(documents.map(doc => [doc.absolute, doc]));
const escape = value => String(value).replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const slug = text => text.toLowerCase().replace(/<[^>]*>/g, '')
  .replace(/[^\p{L}\p{N}\s_-]/gu, '').replace(/\s/g, '-');

function resolveLink(href, document) {
  if (/^https?:|^mailto:/i.test(href)) return href;
  if (/^[a-z][a-z\d+.-]*:/i.test(href)) return '#top';
  const [path, fragment] = href.split('#');
  const absolute = path ? resolve(dirname(document.absolute), decodeURIComponent(path)) : document.absolute;
  const target = byPath.get(absolute);
  if (target) return `#${target.id}${fragment ? `--${fragment}` : ''}`;
  return relative(resolve(root, 'docs'), absolute).split('/').map(encodeURIComponent).join('/')
    + (fragment ? `#${fragment}` : '');
}

const articles = documents.map(doc => {
  const seen = new Map();
  const parser = new Marked({ gfm: true, renderer: {
    heading({ tokens, depth }) {
      const content = this.parser.parseInline(tokens);
      const base = slug(content);
      const count = seen.get(base) || 0;
      seen.set(base, count + 1);
      const id = `${doc.id}--${base}${count ? `-${count}` : ''}`;
      const level = Math.min(depth + 1, 6);
      return `<h${level} id="${escape(id)}">${content}</h${level}>\n`;
    },
    link({ href, title, tokens }) {
      const url = resolveLink(href, doc);
      const external = /^https?:/i.test(url);
      return `<a href="${escape(url)}"${title ? ` title="${escape(title)}"` : ''}`
        + `${external ? ' target="_blank" rel="noopener noreferrer"' : ''}>`
        + `${this.parser.parseInline(tokens)}</a>`;
    },
    html({ text }) { return escape(text); },
  }});
  const body = parser.parse(readFileSync(doc.absolute, 'utf8'));
  return `<section class="document" id="${doc.id}" aria-label="${escape(doc.label)}">
    <div class="source-line"><span>${escape(doc.path)}</span><a href="#top">Back to top ↑</a></div>
    ${body}
  </section>`;
}).join('\n');
const navigation = documents.map((doc, index) =>
  `${index === 7 ? '<div class="nav-label">Supporting documents</div>' : ''}`
  + `<a href="#${doc.id}"${index < 7 ? ' class="primary"' : ''}>${escape(doc.label)}</a>`
).join('\n');
const template = readFileSync(resolve(root, 'scripts/review_template.html'), 'utf8');
const output = template.replace('<!-- NAVIGATION -->', navigation).replace('<!-- DOCUMENTS -->', articles);
const destination = resolve(root, 'docs/web-openness-review.html');
writeFileSync(destination, output);
console.log(`Built ${documents.length} documents: ${destination} (${Buffer.byteLength(output)} bytes)`);
