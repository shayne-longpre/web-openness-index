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
  ['study', 'Choose sites, pages and weights', 'docs/study.md'],
  ['domain-review', 'Which domains have evidence for both labels?', 'docs/domain-review.md'],
  ['static-reuse', 'Where reuse declarations stop', 'docs/readiness-reuse.md'],
  ['static-agents', 'Machine links and API descriptions', 'docs/readiness-agent-static.md'],
  ['static-reader', 'Article evidence and reading limits', 'docs/reader-benchmark.md'],
  ['static-pilot', '250 sites: findings, new checks and limits', 'docs/static-pilot.md'],
  ['mvp-review', 'First release: what to measure and what still needs checking', 'docs/mvp-review.md'],
  ['technical-release', 'First-release measures: evidence and limits', 'docs/readiness-technical.md'],
  ['paywall-transfer', 'A hard wall, an offer and a meter', 'docs/paywall-transfer.md'],
  ['subscription-transfer', 'When is a subscription explicitly declared?', 'docs/subscription-transfer.md'],
  ['challenge-controls', 'Challenge responses and ordinary controls', 'docs/challenge-controls.md'],
  ['reader-followup', 'Paid and free articles: two repaired misses', 'docs/reader-followup.md'],
  ['machine-followup', 'What agent links actually show', 'docs/machine-followup.md'],
  ['provider-followup', 'Which delivery markers matched?', 'docs/provider-followup.md'],
  ['release-test', 'Release test: 30 publishers, two independent readings', 'docs/policy-release.md'],
  ['evidence-requests', 'What an operator can share', 'docs/operator-evidence-request.md'],
  ['unseen-transfer', 'Does the policy reader transfer to new publishers?', 'docs/policy-transfer.md'],
  ['december-operator', 'A newsroom’s paid and free stories; the AWS control', 'docs/ghost-editorial-pair.md'],
  ['new-policy-test', 'Policy repairs tested on unseen publishers', 'docs/fresh-policy-benchmark.md'],
  ['policy-html', 'Two authors with opposite policies: actual HTML', 'docs/policy-html-pilot.md'],
  ['policy-fix', 'What changed in the policy reader', 'docs/policy-repair.md'],
  ['paid-free-control', 'A paid and free article from the same publisher', 'docs/operator-evidence-followup.md'],
  ['prose-confirmation', 'A real article changed in the browser', 'docs/article-prose-confirmation.md'],
  ['policy-panel', 'Full policies: what the detector missed', 'docs/full-policy-benchmark.md'],
  ['operator-checks', 'What published screenshots and headers establish', 'docs/operator-evidence-crosschecks.md'],
  ['meter-test', 'An exhausted allowance versus a subscription ad', 'docs/exhausted-meter.md'],
  ['prose-test', 'Two articles: what actually changed in the browser?', 'docs/article-prose-pilot.md'],
  ['publisher-validation', 'Six priority signals: new checks and remaining gaps', 'docs/publisher-validation.md'],
  ['browser-article', 'Did the article text change?', 'docs/readiness-browser-article.md'],
  ['policy-holdout', 'Policy clauses on two unseen panels', 'docs/readiness-policy-holdout.md'],
  ['publisher', 'Original publisher pilot: what matched and what failed', 'docs/publisher-pilot.md'],
  ['publisher-policy', 'Evidence for publisher policy clauses', 'docs/readiness-publisher-policy.md'],
  ['subscription', 'Subscription declarations on real works', 'docs/readiness-subscription.md'],
  ['latest', 'Latest validation: ten-signal research pilot', 'docs/readiness-priority.md'],
  ['access-evidence', 'Earlier validation: AI root rules and HTTP access', 'docs/readiness-access-evidence.md'],
  ['rules-report', 'Earlier validation: crawler rules and provider evidence', 'docs/readiness-rules.md'],
  ['access-report', 'Earlier validation: feeds and HTTP refusals', 'docs/readiness-access.md'],
  ['html-dns', 'Earlier validation: four page declarations and the first DNS alias', 'docs/readiness-html-dns.md'],
  ['responses', 'Earlier validation: seven response fields', 'docs/readiness-responses.md'],
  ['site-index', 'Site catalog: popularity, content and training data', 'docs/site-catalog.md'],
  ['sources', 'Bot directory, website rankings and categories', 'docs/reference-sources.md'],
  ['providers', 'Provider coverage: evidence and gaps', 'docs/provider-coverage.md'],
  ['discovery', 'Earlier validation: ten discovery fields', 'docs/readiness-discovery.md'],
  ['ready', 'Earlier validation: the first four Complete fields', 'docs/readiness-core.md'],
  ['live', 'Earlier live-test record', 'docs/validation-2026-11-28.md'],
  ['followup', 'Earlier code review & priorities', 'docs/adversarial-review-2026-11-27.md'],
  ['signals', 'Technical registry: all field keys', 'docs/signals.md'],
  ['review', "Review of Abigail’s findings", 'docs/review-2026-11.md'],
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

const scopeLinks = new Map();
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
  const markdown = readFileSync(doc.absolute, 'utf8');
  if (doc.path.startsWith('docs/readiness-')) {
    // Only scope tables define Ready fields; testing reports can also name fields in column one.
    const scopeTable = markdown.match(/^\| (?:Field|Ready field) \|[^\n]*\n(?:\|[^\n]*\n?)+/m)?.[0] ?? '';
    for (const [, key] of scopeTable.matchAll(/^\| `([a-z_]+\.[a-z_0-9]+)` \|/gm)) {
      if (scopeLinks.has(key)) throw new Error(`Duplicate Ready scope for ${key}`);
      scopeLinks.set(key, '#' + doc.id);
    }
  }
  const body = parser.parse(markdown);
  return `<details class="document" id="${doc.id}">
    <summary>${escape(doc.label)}</summary><div class="document-body">
    <div class="source-line">${escape(doc.path)} · <a href="#top">Back to top</a></div>
    ${body}
    </div></details>`;
}).join('\n');

const guide = JSON.parse(readFileSync(resolve(root, 'docs/signal-guide.json'), 'utf8'));
const registry = new Marked().lexer(readFileSync(resolve(root, 'docs/signals.md'), 'utf8'))
  .find(token => token.type === 'table');
const fields = registry.rows.map(row => {
  const [rawKey, group, what, how, implemented, checked, maturity] = row.map(cell => cell.text);
  const key = rawKey.replaceAll('`', '');
  if (!guide.fields[key]) throw new Error(`Missing readable guide: ${key}`);
  const stage = maturity === 'Alias' ? 'Reference' : maturity === 'Ready' ? 'Complete'
    : checked === 'Y' ? 'Testing' : 'MVP';
  return { key, group, what, how, implemented, checked, maturity, stage, ...guide.fields[key] };
});
if (new Set(fields.map(field => field.key)).size !== Object.keys(guide.fields).length) {
  throw new Error('Registry and readable guide must have exactly the same keys');
}
const familyOrder = ['crawler', 'human', 'metadata', 'agent', 'legal', 'economic', 'preservation', 'browser', 'infrastructure', 'network'];
fields.sort((a, b) => familyOrder.indexOf(a.key.split('.')[0]) - familyOrder.indexOf(b.key.split('.')[0]));
const stages = ['MVP', 'Testing', 'Complete', 'Reference'];
const counts = Object.fromEntries(stages.map(stage => [stage, fields.filter(f => f.stage === stage).length]));
const badge = (text, type) => `<span class="pill ${escape(type)}">${escape(text)}</span>`;
const stats = `<div class="stats">
  <div><strong>${fields.length}</strong><span>fields with code</span><small>Includes context and ${counts.Reference} duplicates</small></div>
  <div><strong>${fields.filter(f => f.checked === 'Y').length}</strong><span>have real-site comparisons</span><small>Some still need wider coverage</small></div>
  <div><strong>${counts.Complete}</strong><span>Complete within scope</span><small>Each links to its evidence below</small></div>
</div><div class="progress" aria-label="Implementation progress">${stages.map(stage =>
  `<span class="${stage.toLowerCase()}" style="flex:${counts[stage]}" title="${escape(stage)}: ${counts[stage]}"></span>`).join('')}</div>
<div class="progress-key">${stages.map(stage => badge(`${counts[stage]} ${stage}`, stage.toLowerCase())).join('')}</div>`;

const accessDefinitions = {
  human: 'A person reading or using a page.',
  crawler: 'Software collecting or indexing pages.',
  'web-search': 'Collecting pages for a conventional search engine.',
  'user-requested': 'Fetching a specific page at a person’s request.',
  'browser-agent': 'Software reading through a browser, without clicking or signing in.',
  'ai-search': 'Retrieving pages to answer a current question.',
  'ai-training': 'Collecting material to train or update models.',
  agent: 'Software using pages, tools or APIs to perform a task.',
  archive: 'Saving copies for later access.',
  context: 'Network, security and diagnostic facts—not access scores.',
};
const accessMatrix = Object.entries(guide.access_types).map(([key, label]) => {
  const selected = fields.filter(field => field.access.includes(key));
  return `<tr><th scope="row">${badge(label, 'access-' + key)}</th><td>${escape(accessDefinitions[key])}</td>
    ${['Complete', 'Testing', 'MVP'].map(stage => `<td class="number">${selected.filter(f => f.stage === stage).length}</td>`).join('')}
    <td class="number">${selected.length}</td></tr>`;
}).join('');

const catalog = fields.map(field => {
  const scopeLink = scopeLinks.get(field.key);
  if ((field.stage === 'Complete') !== Boolean(scopeLink)) throw new Error(`Ready scope mismatch: ${field.key}`);
  return `<tr data-access="${escape(field.access.join(' '))}" data-stage="${field.stage}" data-key="${escape(field.key)}">
    <td data-label="Question"><details class="field"><summary>${escape(field.label)}</summary>
      <div><p>${escape(field.what)}</p><p><b>How:</b> ${escape(field.how.replaceAll('`', ''))}</p>
      <p><b>Code:</b> ${field.implemented === 'Y' ? 'Implemented' : 'Not implemented'}. <b>Real-site baseline:</b> ${field.checked === 'Y' ? 'Matching examples recorded' : 'Not validated'}.</p>
      ${field.stage === 'Complete' ? `<p><a href="${scopeLink}">Read scope, test cases and evidence</a></p>` : ''}
      ${field.maturity === 'Limited' ? '<p class="caution">Narrow scope or incomplete coverage: read the definition before interpreting this field.</p>' : ''}
      <p class="field-key">${escape(field.key)} · ${escape(field.group)}</p></div></details>
      <span class="kind">${escape(field.kind)}</span></td>
    <td data-label="Relevant access" class="access-pills">${field.access.map(key => badge(guide.access_types[key], 'access-' + key)).join(' ')}</td>
    <td data-label="Possible answers">${escape(field.answers)}</td>
    <td data-label="Progress">${badge(field.stage, field.stage.toLowerCase())}${field.stage === 'Complete' ? '<small>Within stated scope</small>' : ''}${field.maturity === 'Limited' ? '<small>Scope caution</small>' : ''}</td>
  </tr>`;
}).join('\n');
const accessOptions = Object.entries(guide.access_types).map(([key, label]) => `<option value="${key}">${escape(label)}</option>`).join('');
const template = readFileSync(resolve(root, 'scripts/review_template.html'), 'utf8');
const directory = JSON.parse(readFileSync(resolve(root, 'src/web_openness/data/radar-bots.json'), 'utf8'));
const output = template.replace('<!-- DOCUMENTS -->', articles).replace('<!-- STATS -->', stats)
  .replace('<!-- ACCESS MATRIX -->', accessMatrix).replace('<!-- CATALOG -->', catalog)
  .replace('<!-- ACCESS OPTIONS -->', accessOptions)
  .replace('<!-- BOT COUNT -->', directory.bots.length.toLocaleString('en-US'))
  .replace(/[ \t]+$/gm, '');
const destination = resolve(root, 'docs/web-openness-review.html');
writeFileSync(destination, output);
console.log(`Built ${documents.length} documents: ${destination} (${Buffer.byteLength(output)} bytes)`);
