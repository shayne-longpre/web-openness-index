/* Build-time inlined client. All case data is embedded; opening a panel never makes a request. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const data = JSON.parse(byId('atlas-data').textContent);
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (cls) node.className = cls;
    return node;
  };
  const option = (value, label) => {
    const node = el('option', label);
    node.value = value;
    return node;
  };
  const badge = (label, tone) => el('span', label, 'badge ' + tone);
  const externalLink = (value, label) => {
    if (typeof value !== 'string') return null;
    try {
      const u = new URL(value);
      if (!['https:', 'http:'].includes(u.protocol) || u.username || u.password) return null;
      const a = el('a', label);
      a.href = u.href;
      return a;
    } catch { return null; }
  };
  const labeled = (label, content, cls) => {
    const p = el('p', null, cls);
    p.append(el('strong', label + ' '), content);
    return p;
  };
  function renderPeople() {
    const cards = data.people.map(item => {
      const card = el('article');
      card.dataset.case = item.case;
      card.append(el('span', item.tier, 'kicker'), el('h3', item.title), el('p', item.reading));
      if (item.measurement) card.append(labeled('Scanner:', item.measurement, 'meta'));
      const sample = data.fields.find(f => f.key === 'human.paywall_detected')?.samples.find(s => s.case === item.case);
      const links = [externalLink(item.url, 'Original work'), externalLink(item.source, 'Publisher index'), externalLink(sample?.report, 'Validation record')].filter(Boolean);
      const sourceLine = el('p', null, 'source');
      links.forEach((link, i) => { if (i) sourceLine.append(' · '); sourceLine.append(link); });
      if (links.length) card.append(sourceLine);
      return card;
    });
    byId('publisher-cases').replaceChildren(...cards);
  }
  function renderCases(id, records, labels) {
    const cards = records.map(item => {
      const card = el('article');
      card.dataset.case = item.case;
      card.append(el('h4', item.title), el('p', item.description));
      const meta = el('p', null, 'meta');
      if (typeof item.positive === 'boolean') meta.append(badge(labels[item.positive ? 0 : 1], item.positive ? 'allow' : 'neutral'));
      const link = externalLink(item.url, 'Source for ' + item.title);
      if (link) { if (meta.hasChildNodes()) meta.append(' · '); meta.append(link); }
      if (meta.hasChildNodes()) card.append(meta);
      return card;
    });
    byId(id).replaceChildren(...cards);
    const positive = records.filter(record => record.positive === true).length;
    const api = id === 'api-cases';
    byId(api ? 'api-total' : 'provider-total').textContent = positive + ' of ' + records.length +
      (api ? ' selected pages linked a retrievable, recognizable description.' : ' captured responses showed the marker under review.');
  }

  const operators = ['OpenAI', 'Anthropic'];
  const purposes = [
    {name:'AI training', tokens:['GPTBot', 'ClaudeBot']},
    {name:'AI search', tokens:['OAI-SearchBot', 'Claude-SearchBot']},
    {name:'User-requested fetch', tokens:['ChatGPT-User', 'Claude-User']},
  ];
  const displayTokens = Object.fromEntries(purposes.flatMap(p => p.tokens.map(token => [token.toLowerCase(), token])));
  const matrix = byId('rules-matrix'), botsSelect = byId('bots-select');
  const knownTokens = [...new Set(data.bots.flatMap(row => Object.keys(row.values || {})))].sort();
  const rawKey = token => '@' + token;
  const policy = value => value === true ? badge('Allowed', 'allow') : value === false ? badge('Disallowed', 'deny') : badge('Unknown', 'unknown');
  function renderRules() {
    const view = botsSelect.value;
    const single = view.startsWith('@') ? view.slice(1) : null;
    const operatorIndex = operators.indexOf(view);
    const table = el('table'), headRow = el('tr'), head = el('thead'), body = el('tbody');
    const headings = ['Site', 'Neutral crawler', ...(single ? [displayTokens[single] || single] : purposes.map(p => p.name))];
    for (const title of headings) { const th = el('th', title); th.scope = 'col'; headRow.append(th); }
    head.append(headRow);
    const available = data.bots.filter(row => row.values !== null && typeof row.values === 'object').length;
    let legend;
    if (single) legend = 'The selected named token is compared with the neutral scanner at /.';
    else if (operatorIndex >= 0) legend = purposes.map(p => p.name + ': ' + p.tokens[operatorIndex]).join(' · ') + '.';
    else legend = 'OpenAI / Anthropic pairs — training: GPTBot / ClaudeBot; search: OAI-SearchBot / Claude-SearchBot; user-requested: ChatGPT-User / Claude-User. A single result means the pair agrees.';
    const caption = el('caption', available + ' of ' + data.bots.length + ' cases yielded an interpretable rules map. ' + legend);
    for (const row of data.bots) {
      const tr = el('tr'), site = el('th', row.site), neutral = el('td');
      tr.dataset.case = row.case;
      site.scope = 'row'; neutral.append(policy(row.neutral)); tr.append(site, neutral);
      const values = row.values || {};
      if (single) { const cell = el('td'); cell.append(policy(values[single])); tr.append(cell); }
      else for (const purpose of purposes) {
        const cell = el('td');
        const pair = purpose.tokens.map(token => values[token.toLowerCase()]);
        if (operatorIndex >= 0) cell.append(policy(pair[operatorIndex]));
        else if (pair[0] === pair[1]) cell.append(policy(pair[0]));
        else pair.forEach((state, i) => {
          const line = el('div'); line.append(operators[i] + ': ', policy(state)); cell.append(line);
        });
        tr.append(cell);
      }
      body.append(tr);
    }
    table.append(caption, head, body);
    matrix.replaceChildren(table);
  }
  function setupRules() {
    const linkedin = data.bots.find(row => row.case === 'linkedin-rules');
    if (linkedin?.neutral === false && linkedin.values?.gptbot === false && linkedin.values?.['oai-searchbot'] === true) {
      byId('rules-takeaway').append(el('strong', 'Look at LinkedIn. '), 'Its rules disallowed the neutral crawler and GPTBot at the root, but allowed OpenAI’s search bot there.');
    }
    botsSelect.replaceChildren(option('overview', 'OpenAI and Anthropic · compare purposes'));
    const opGroup = el('optgroup'); opGroup.label = 'One operator';
    for (const op of operators) opGroup.append(option(op, op + ' · compare purposes'));
    const names = el('optgroup'); names.label = 'Individual named tokens';
    for (const token of knownTokens) names.append(option(rawKey(token), displayTokens[token] || token));
    botsSelect.append(opGroup, names);
    botsSelect.addEventListener('change', renderRules);
    renderRules();
  }

  const statusNotes = {
    Ready: 'Ready within the stated scope; not universal coverage.',
    Limited: 'Narrow scope or incomplete coverage; read the stated limits.',
    MVP: 'An initial implementation; this is not a readiness claim.',
    Alias: 'A compatibility copy of another field; do not count it twice.',
  };
  const statusColors = {Ready:'ready',Limited:'limited',MVP:'neutral',Alias:'neutral'};
  const outcomeNames = {observed:'Observed', no_evidence:'No supported evidence', skipped:'Skipped', error:'Collection error', inconclusive:'Inconclusive'};
  function reading(r) {
    if (r.outcome !== 'observed') return outcomeNames[r.outcome] || r.outcome;
    if (r.value === true || r.value === false) return r.value ? 'Yes' : 'No';
    return r.value === null ? 'Unknown' : String(r.value);
  }
  function pairTable(fields) {
    const table = el('table'), head = el('thead'), body = el('tbody'), titles = el('tr');
    for (const name of ['Field', ...fields[0].readings.map(r => r.site)]) {
      const th = el('th', name); th.scope='col'; titles.append(th);
    }
    head.append(titles);
    for (const f of fields) {
      const row = el('tr'), label = el('th', f.label); label.scope='row'; row.append(label);
      for (const r of f.readings) row.append(el('td', reading(r)));
      body.append(row);
    }
    table.append(head, body); return table;
  }
  const caseName = key => String(key || '').replace(/[-_]+/g, ' ');
  const normalize = value => String(value ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const accessName = key => data.access[key] || key;
  const methods = {
    live_capture: 'Live visit', combined_snapshots: 'Combined records',
    offline_http_replay: 'Saved page replay', offline_response_replay: 'Saved header replay',
    offline_selected_policy_page: 'Saved selected page only; linked terms not assessed',
    offline_archive_policy_reader_trial: 'Offline release trial; experimental for AI, not a live result',
    offline_discovery_replay: 'Saved discovery replay', offline_metadata_recheck: 'Saved metadata check',
    offline_complete_archive_text_through_linked_policy_probe: 'Full archived policy text; not a live visit',
  };
  function sampleList(field) {
    if (!field.samples.length) return el('p', 'No case-level comparison is displayed here for this field. That does not imply the feature is absent on a site.', 'footnote');
    const list = el('ul');
    for (const sample of field.samples) {
      const li = el('li');
      li.append(el('strong', caseName(sample.case) + ': '), outcomeNames[sample.outcome] || caseName(sample.outcome));
      if (sample.value !== undefined && sample.value !== null && sample.value !== '') li.append(' · ', el('code', sample.value));
      if (sample.evidence) li.append(el('p', sample.evidence));
      const meta = el('p', null, 'meta');
      if (methods[sample.mode]) meta.append(methods[sample.mode] + '. ');
      if (sample.result) meta.append('Comparison: ' + caseName(sample.result) + '. ');
      const date = sample.report.match(/results-(\d{4}-\d\d-\d\d)/);
      if (date) meta.append('Report: ' + date[1] + '. ');
      if (sample.path) meta.append('Value path: ', el('code', sample.path), '. ');
      const report = externalLink(sample.report, 'Validation record for ' + caseName(sample.case));
      if (report) meta.append(report);
      if (meta.hasChildNodes()) li.append(meta);
      list.append(li);
    }
    return list;
  }
  function fieldDetails(field) {
    const box = el('details'), summary = el('summary'), key = el('code', field.key);
    box.dataset.key = field.key;
    summary.append(field.label, ' ', badge(field.status, statusColors[field.status] || 'neutral'));
    box.append(summary, labeled('What it measures:', field.what), labeled('How it is measured:', field.how));
    box.append(labeled('Possible answers:', field.answers),
      labeled('Applies to:', field.access.map(accessName).join(', ')),
      labeled('Field:', key, 'source'));
    const comparison = field.live ? 'Matching real-site comparison recorded.' : 'A matching real-site comparison is not established in the registry.';
    box.append(el('p', [statusNotes[field.status], comparison].filter(Boolean).join(' '), 'footnote'));
    box.append(el('h4', 'Two homepage readings · Nov 28'), el('p',field.readings.map(r => r.site + ': ' + reading(r)).join(' · ')));
    box.append(el('h4', 'Case evidence'), sampleList(field));
    return box;
  }
  function setupFields() {
    const query = byId('field-search'), access = byId('field-access'), status = byId('field-status');
    access.replaceChildren(option('', 'All access types'), ...Object.entries(data.access).map(([slug, name]) => option(slug, name)));
    status.replaceChildren(option('', 'All statuses'), ...Object.keys(statusNotes).map(name => option(name, name)));
    const index = data.fields.map(field => ({
      field, node:fieldDetails(field),
      words:normalize([field.key, field.label, field.group, field.kind, field.what, field.how, field.answers,
        ...field.access, ...field.access.map(accessName), field.status,
        ...field.samples.flatMap(s => [s.case, s.value, s.evidence, s.outcome])].join(' ')),
    }));
    // Lead with questions a reader can investigate; retain registry order for the rest.
    const featured = ['human.paywall_detected', 'human.login_required', 'economic.registration_required', 'crawler.ai_homepage_policies', 'agent.openapi', 'infrastructure.challenge_response'];
    const rank = key => featured.includes(key) ? featured.indexOf(key) : featured.length;
    index.sort((a, b) => rank(a.field.key) - rank(b.field.key));
    const list = byId('field-list'), count = byId('field-count');
    list.replaceChildren(...index.map(x => x.node));
    const empty = el('p', null, 'footnote');
    empty.append('No fields match. ');
    const clear = el('button', 'Clear filters'); clear.type = 'button';
    clear.addEventListener('click', () => { query.value=''; access.value=''; status.value=''; render(); query.focus(); });
    empty.append(clear); list.append(empty);
    function render() {
      const words = normalize(query.value.trim()).split(/\s+/).filter(Boolean);
      let found = 0;
      for (const entry of index) {
        const match = (!access.value || entry.field.access.includes(access.value)) &&
          (!status.value || entry.field.status === status.value) && words.every(word => entry.words.includes(word));
        entry.node.hidden = !match;
        if (match) found++;
      }
      count.textContent = 'Showing ' + found + ' of ' + index.length + ' fields. Select a field for its definition and evidence.';
      empty.hidden = Boolean(found);
    }
    query.addEventListener('input', render);
    access.addEventListener('change', render); status.addEventListener('change', render);
    render();
  }
  renderPeople();
  const tierNames = {free: 'Free subscription or account', paid: 'Paid subscription', no_subscription_required: 'No subscription required'};
  for (const offer of Object.values(data.offers)) {
    const row = el('tr'), publisher = el('th'); publisher.scope = 'row';
    publisher.append(externalLink(offer.source, offer.name));
    row.append(publisher, el('td', offer.tiers.map(t => tierNames[t]).join(' · ')), el('td', offer.scope));
    byId('documented-offers').append(row);
  }
  setupRules();
  renderCases('api-cases', data.apis, ['Description retrieved', 'No verified description']);
  renderCases('provider-cases', data.providers, ['Marker observed', 'Claim not established']);
  setupFields();
  const featured = ['human.homepage_status','metadata.feeds','crawler.homepage_policy_allowed',
    'metadata.llms_txt_status','preservation.archive_coverage'].map(key => data.fields.find(f => f.key === key));
  byId('comparison-table').append(pairTable(featured), externalLink(data.examples_url,'Dated snapshot readings'));
})();
