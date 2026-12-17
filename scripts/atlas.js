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
  const outcomeNames = {observed:'Observed', no_evidence:'No supported evidence', skipped:'Skipped', error:'Collection error', inconclusive:'Inconclusive', not_recorded:'Not recorded in this scan'};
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
    const list = el('ul', null, 'case-records');
    list.tabIndex = 0; list.setAttribute('aria-label', 'Recorded comparisons');
    for (const sample of [...field.samples].reverse()) {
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
  const latestChecks = {
    'human.paywall_detected': ['paywall-transfer.md', 'Billionaires.Africa showed a paid notice before the article. Tangle and Habitat exposed two misses, now fixed on replay. AAPC returned different text than expected. One long index was inconclusive.'],
    'economic.subscription_required': ['subscription-transfer.md', 'Evolve University’s first lesson was missed; a different lesson passed on the first visit after repair. Both New Scientist articles omitted the declaration, even the paid one.'],
    'infrastructure.bot_management_hints': ['provider-followup.md#cookie-names-not-cookie-policies', 'The same Akamai names appeared in published examples of both success and refusal. We replayed four responses. Three new visits stopped at the rules file; none set a supported bot cookie.'],
    'infrastructure.challenge_response': ['challenge-controls.md', 'A challenge can come back as “200 OK.” We checked our live Cloudflare pair against independent reports and replayed published AWS responses. The ordinary AWS screenshot is partial.'],
    'agent.tollbit_gateway': ['provider-followup.md#a-domain-check-is-not-a-purchase', 'Newsweek and TIME named TollBit. Three other sites had a delegation and a verification record. Three directory examples showed no gateway evidence. We did not test payment.'],
  };
  function fieldDetails(field) {
    const box = el('div', null, 'field-content');
    box.append(labeled('What it measures:', field.what), labeled('How it is measured:', field.how),
      labeled('Applies to:', field.access.map(accessName).join(', ')),
      labeled('Field:', el('code', field.key), 'source'));
    const comparison = field.live ? 'Matching real-site comparison recorded.' : 'A matching real-site comparison is not established in the registry.';
    box.append(el('p', [statusNotes[field.status], comparison].filter(Boolean).join(' '), 'footnote'));
    if (latestChecks[field.key]) {
      const [report, finding] = latestChecks[field.key];
      box.append(labeled('Latest check:', finding), externalLink(data.docs_url + report, 'See examples and limits'));
    }
    if (field.key === 'crawler.page_directives') {
      box.append(el('p', 'Kasada: the original label missed a separate Googlebot preview instruction. The saved HTML confirmed the extra result. The disagreement is retained.'));
    }
    if (['crawler.purpose_policies', 'crawler.content_signals'].includes(field.key)) {
      const cases = el('a', 'Compare the 12 saved sites'); cases.href = '#case-panel'; box.append(cases);
    }
    const examples = {
      'agent.mcp': 'Socionet linked to three same-site resources and one external example. The original label missed that example.',
      'agent.agent_card': 'An AI policy on content.piyushc.com linked to an agent card. We did not call the agent.',
      'agent.a2a': 'An advertised agent card is a discovery clue, not proof that two agents can communicate.',
      'agent.interface_links': 'Kasada advertised a catalog, sign-in guide and skills. Cloudflare advertised descriptions. None of these links establish permission.',
      'agent.oauth_metadata': 'A Kasada response pointed to sign-in metadata. No sign-in was attempted.',
    };
    if (examples[field.key]) {
      const note = el('p', examples[field.key] + ' ');
      note.append(externalLink(data.tests_url + 'test_machine_followup.py', 'Replay the saved link examples'));
      box.append(note);
    }
    if (field.readings.some(r => r.outcome !== 'not_recorded')) {
      box.append(el('h4', 'Two homepage readings · Nov 28'), el('p',field.readings.map(r => r.site + ': ' + reading(r)).join(' · ')));
    }
    if (field.samples.length || !latestChecks[field.key]) box.append(el('h4', 'Case evidence'), sampleList(field));
    return box;
  }
  const columns = ['Subcategory', 'Importance', 'Openness question', 'Possible answers', 'Status'];
  function guideRow(field, body) {
    const row = el('tr', null, 'signal-row'), detail = el('tr', null, 'signal-detail');
    row.dataset.key = field.key;
    const panel = el('td'), toggle = el('button', field.label, 'disclose');
    detail.id = 'detail-' + field.key.replaceAll('.', '-'); detail.hidden = true;
    panel.colSpan = columns.length; detail.append(panel);
    toggle.type = 'button'; toggle.setAttribute('aria-controls', detail.id);
    toggle.setAttribute('aria-expanded', 'false');
    toggle.addEventListener('click', () => {
      const opening = detail.hidden;
      if (opening && !panel.firstChild) panel.append(fieldDetails(field));
      toggle.setAttribute('aria-expanded', String(opening)); detail.hidden = !opening;
    });
    const weight = el('span', field.importance, 'weight'); weight.title = data.importance[field.importance];
    if (field.first_release) weight.append(el('span', 'First release', 'v1'));
    const values = [field.subcategory, weight, toggle, field.answers, badge(field.status, statusColors[field.status])];
    values.forEach((value, i) => {
      const cell = el(i === 2 ? 'th' : 'td'); if (i === 2) cell.scope = 'row';
      cell.dataset.label = columns[i]; cell.append(value); row.append(cell);
    });
    body.append(row, detail);
    const words = normalize([field.key, field.label, field.group, field.kind, field.what, field.how, field.answers,
      field.section, field.subcategory, field.importance, ...field.access, ...field.access.map(accessName), field.status, latestChecks[field.key]?.[1],
      ...field.samples.flatMap(s => [s.case, s.value, s.evidence, s.outcome])].join(' '));
    return {field, row, detail, toggle, words};
  }
  function completion(fields) {
    const total = fields.filter(f => f.status !== 'Alias').length, ready = fields.filter(f => f.status === 'Ready').length;
    return {total, ready, label: total ? Math.round(100 * ready / total) + '% complete' : 'Not scored'};
  }
  function setupFields() {
    const query = byId('field-search'), access = byId('field-access'), status = byId('field-status'), importance = byId('field-importance');
    access.replaceChildren(option('', 'All access types'), ...Object.entries(data.access).map(([slug, name]) => option(slug, name)));
    status.replaceChildren(option('', 'All statuses'), ...Object.keys(statusNotes).map(name => option(name, name)));
    importance.replaceChildren(option('', 'All levels'), ...Object.keys(data.importance).map(name => option(name, name)));
    for (const [name, meaning] of Object.entries(data.importance)) {
      const item = el('span'); item.append(el('strong', name + ': '), meaning); byId('importance-key').append(item);
    }
    const overall = completion(data.fields);
    byId('guide-total').textContent = overall.label + ' · ' + overall.ready + ' of ' + overall.total + ' measures Ready';
    const shortlist = completion(data.fields.filter(f => f.first_release));
    byId('release-total').textContent = 'First release: ' + shortlist.ready + ' of ' + shortlist.total + ' Ready';
    const release = byId('show-release'), remaining = byId('remaining');
    const pending = shortlist.total - shortlist.ready;
    remaining.textContent = pending ? 'Still to validate (' + pending + ')' : 'Latest checks (' + Object.keys(latestChecks).length + ')';
    let mode = ['#remaining', '#latest-checks'].includes(location.hash) ? remaining : location.hash === '#first-release' ? release : null;
    for (const button of [release, remaining]) {
      button.addEventListener('click', () => {
        mode = mode === button ? null : button;
        if (mode === remaining) status.value = '';
        render();
      });
    }
    const sections = Object.entries(data.sections).map(([name, description]) => {
      const fields = data.fields.filter(f => f.section === name), score = completion(fields);
      const section = el('section', null, 'guide-section'), header = el('header', null, 'guide-section-head');
      section.id = 'guide-' + name.toLowerCase().replace(/[^a-z]+/g, '-');
      const title = el('h3', name); title.id = section.id + '-title';
      section.setAttribute('aria-labelledby', title.id);
      const intro = el('div'); intro.append(title, el('p', description));
      const back = el('a', 'Filters'); back.href = '#evidence';
      const scorebox = el('div', null, 'guide-score'), bar = el('progress');
      bar.max = score.total || 1; bar.value = score.ready; bar.setAttribute('aria-hidden', 'true');
      scorebox.append(el('strong', score.label), el('span', score.ready + ' of ' + score.total + ' Ready'), bar, back);
      header.append(intro, scorebox);
      const table = el('table', null, 'guide-table'), head = el('thead'), titles = el('tr'), body = el('tbody');
      table.setAttribute('aria-labelledby', title.id);
      for (const label of columns) { const th = el('th', label); th.scope = 'col'; titles.append(th); }
      head.append(titles); table.append(head, body); section.append(header, table); byId('field-list').append(section);
      const jump = el('a', name); jump.href = '#' + section.id; byId('guide-jumps').append(jump);
      return {section, jump, scorebox, bar, score, subset: completion(fields.filter(f => f.first_release)),
        entries: fields.map(f => guideRow(f, body))};
    });
    const clear = byId('clear-fields');
    clear.addEventListener('click', () => {
      query.value=''; access.value=''; status.value=''; importance.value='';
      mode = null; render(); query.focus();
    });
    function render() {
      const words = normalize(query.value.trim()).split(/\s+/).filter(Boolean);
      for (const button of [release, remaining]) button.setAttribute('aria-pressed', String(mode === button));
      let found = 0;
      for (const {section, jump, entries, scorebox, bar, score, subset} of sections) {
        const current = mode ? subset : score;
        scorebox.querySelector('strong').textContent = current.label;
        scorebox.querySelector('span').textContent = current.ready + ' of ' + current.total + ' Ready';
        bar.max = current.total || 1; bar.value = current.ready;
        let matches = 0;
        for (const {field, row, detail, toggle, words: haystack} of entries) {
          const match = (!mode || field.first_release) && (mode !== remaining || (pending ? field.status !== 'Ready' : field.key in latestChecks)) &&
            (!access.value || field.access.includes(access.value)) && (!status.value || field.status === status.value) &&
            (!importance.value || field.importance === importance.value) && words.every(word => haystack.includes(word));
          row.hidden = !match; detail.hidden = !match || toggle.getAttribute('aria-expanded') !== 'true';
          if (match) matches++;
        }
        section.hidden = jump.hidden = !matches; found += matches;
      }
      byId('field-count').textContent = found ? 'Showing ' + found + ' of ' + data.fields.length + ' fields.' : 'No fields match these filters.';
      clear.hidden = !(mode || words.length || access.value || status.value || importance.value);
    }
    query.addEventListener('input', render);
    status.addEventListener('change', () => { if (mode === remaining && status.value) mode = release; });
    for (const menu of [access, status, importance]) menu.addEventListener('change', render);
    render();
  }
  function renderPanel() {
    const {search, ai_training, ai_search, user_requested} = data.panel.purposes;
    const groups = [search, ai_training, ai_search, user_requested];
    const headings = byId('purpose-examples').tHead.rows[0].cells;
    for (const [i, group] of groups.entries()) {
      const item = el('p'); item.append(el('strong', headings[i + 1].textContent + ': '), group.join(', '));
      byId('panel-names').append(item);
    }
    for (const record of data.panel.cases) {
      const tr = el('tr'), site = el('th', record.url.replace(/^https?:\/\//, ''));
      site.scope = 'row'; tr.append(site);
      for (const [i, names] of groups.entries()) {
        const blocked = record.denied === 'all' ? names : names.filter(t => record.denied?.includes(t));
        const cell = el('td', record.denied === null ? 'Unknown' : blocked.length + ' of ' + names.length);
        cell.dataset.purpose = headings[i + 1].textContent;
        if (record.denied !== null) {
          cell.className = 'tally';
          cell.style.setProperty('--excluded', 100 * blocked.length / names.length + '%');
        }
        cell.title = record.denied === null ? 'No readable policy' : 'Excluded: ' + (blocked.join(', ') || 'none');
        tr.append(cell);
      }
      tr.append(el('td', record.why)); byId('purpose-examples').tBodies[0].append(tr);
    }
  }
  renderPeople();
  const tierNames = {free: 'Free option', paid: 'Paid subscription', no_subscription_required: 'No subscription required'};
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
  renderPanel();
  const featured = ['human.homepage_status','metadata.feeds','crawler.homepage_policy_allowed',
    'metadata.llms_txt_status','preservation.archive_coverage'].map(key => data.fields.find(f => f.key === key));
  byId('comparison-table').append(pairTable(featured), externalLink(data.examples_url,'Dated snapshot readings'));
})();
