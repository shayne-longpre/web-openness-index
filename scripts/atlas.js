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
    offline_agent_replay: 'Saved agent discovery replay',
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
    'human.article_evidence': ['reader-benchmark.md', '55 of 59 saved pages match the original labels. Two ambiguous cases stayed unknown; two previously unknown stories were identified. Paragraphs do not prove full access.'],
    'crawler.reuse_declarations': ['readiness-reuse.md', '21 saved responses checked, including three unavailable cases. The validated claims are license pointers and labeled Cloudflare policy sections.'],
    'agent.access_declarations': ['readiness-agent-static.md', '13 link-positive pages, three negatives and two unavailable. A link need not be a working tool.'],
    'agent.api_operations': ['readiness-agent-static.md', '149 operations in two OpenAPI 3.1 files, plus two unavailable controls. No API request was tried.'],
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
    if (field.samples.length) {
      const matches = field.samples.filter(s=>s.result==='match').length;
      const misses = field.samples.filter(s=>s.result==='mismatch').length;
      const other = field.samples.length - matches - misses;
      box.append(el('h4','Case evidence'),
        el('p', matches+' matched · '+misses+' disagreed · '+other+' unavailable or not comparable. Includes repeat tests, not independent sites.','meta'),
        sampleList(field));
    } else if (!latestChecks[field.key]) box.append(sampleList(field));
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
    const shortlist = completion(data.fields.filter(f => f.first_release));
    byId('release-total').textContent = 'First release: ' + shortlist.ready + ' of ' + shortlist.total + ' Ready';
    const remaining = byId('remaining');
    const pending = shortlist.total - shortlist.ready;
    remaining.textContent = pending ? 'Still to validate (' + pending + ')' : 'Latest checks (' + data.fields.filter(f => f.first_release && f.key in latestChecks).length + ')';
    let scope = new Set(data.fields);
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
      return {section, jump, scorebox, bar,
        entries: fields.map(f => guideRow(f, body))};
    });
    const clear = byId('clear-fields');
    clear.addEventListener('click', () => {
      query.value=''; access.value=''; status.value=''; importance.value='';
      render(); query.focus();
    });
    function render() {
      const words = normalize(query.value.trim()).split(/\s+/).filter(Boolean);
      const total = completion([...scope]);
      byId('guide-total').textContent=total.label+' · '+total.ready+' of '+total.total+' measures Ready';
      let found = 0;
      for (const {section, jump, entries, scorebox, bar} of sections) {
        const current = completion(entries.map(e => e.field).filter(f => scope.has(f)));
        scorebox.querySelector('strong').textContent = current.label;
        scorebox.querySelector('span').textContent = current.ready + ' of ' + current.total + ' Ready';
        bar.max = current.total || 1; bar.value = current.ready;
        let matches = 0;
        for (const {field, row, detail, toggle, words: haystack} of entries) {
          const match = scope.has(field) &&
            (!access.value || field.access.includes(access.value)) && (!status.value || field.status === status.value) &&
            (!importance.value || field.importance === importance.value) && words.every(word => haystack.includes(word));
          row.hidden = !match; detail.hidden = !match || toggle.getAttribute('aria-expanded') !== 'true';
          if (match) matches++;
        }
        section.hidden = jump.hidden = !matches; found += matches;
      }
      byId('field-count').textContent = found ? 'Showing ' + found + ' of ' + scope.size + ' fields.' : 'No fields match these filters.';
      clear.hidden = !(words.length || access.value || status.value || importance.value);
    }
    query.addEventListener('input', render);
    for (const menu of [access, status, importance]) menu.addEventListener('change', render);
    return view => {
      query.value=''; access.value=''; status.value=''; importance.value='';
      scope = new Set(data.fields.filter(field => {
        if (view === 'checks') return field.first_release;
        if (view !== 'latest-checks') return true;
        return field.first_release && (pending ? field.status !== 'Ready' : field.key in latestChecks);
      }));
      render();
    };
  }
  function renderPanel() {
    const {search, ai_training, ai_search, user_requested} = data.panel.purposes;
    const groups = [search, ai_training, ai_search, user_requested];
    const headings = byId('purpose-examples').tHead.rows[0].cells;
    byId('purpose-examples').tBodies[0].replaceChildren();
    if (!byId('panel-names').querySelector('p')) for (const [i, group] of groups.entries()) {
      const item = el('p'); item.append(el('strong', headings[i + 1].textContent + ': '), group.join(', '));
      byId('panel-names').append(item);
    }
    for (const source of data.panel.cases) {
      const root = byId('which-path').value === 'root' && 'root_denied' in source;
      const record = root ? {...source, denied:source.root_denied, url:new URL('/',source.url).href,
        why:'No names excluded at the homepage. The selected path has different rules.'} : source;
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
  const audience = {search:'Search', ai_training:'AI training', ai_search:'AI search', user_requested:'On request'};
  const panels = Object.entries(data.panel.purposes);
  const validation = file => data.examples_url.replace('atlas-homepages.json', file);
  const host = url => new URL(url).hostname.replace(/^www\./, '');
  const keyOf = page => page.source.split('/').at(-1);
  const targets = new Map(data.pages.map(p => [keyOf(p), p]));
  const prettyDate = date => new Date(date).toLocaleDateString('en-US', {month:'short', day:'numeric', year:'numeric', timeZone:'America/Los_Angeles'});
  const pages = {
    'gtm-directory-policy':['The GTM Directory','AI policy','Two training crawlers are excluded. The same page advertises an MCP link for agents.'],
    'new-scientist-paid':['New Scientist','Subscriber article','This story is marked as not free. Both New Scientist stories have the same rules for all ten crawlers.'],
    'new-scientist-free':['New Scientist','Companion article','No paid marker appeared here. The site still excludes all eight AI-related names in this panel.'],
    'disconnect-paid':['Disconnect','Subscriber roundup','The publisher asks readers to subscribe. None of the ten crawler names is excluded by the rules.'],
    'disconnect-free':['Disconnect','Companion roundup'],
    'kasada-html':['Kasada','Homepage','No crawler here is excluded at the homepage, yet a separate preference says no to AI training.'],
    'socionet-agent':['Socionet','Agent guide','The page lists tools as well as a feed. One of the four MCP links is an example on another domain.'],
    'course-challenge':['ScrapingCourse','Challenge demo','Even with no crawler exclusions, our request received a Cloudflare challenge, not the article.'],
    'course-index':['ScrapingCourse','Demo homepage'], 'tonywood-agent':['Tony Wood','Agent guide'],
    'climate-rules':['Climate & Capital','AI policy'], 'scope-html-grant':['content.piyushc.com','AI policy'],
    'africa-free':['Billionaires.Africa','Companion story'], 'africa-paid':['Billionaires.Africa','Subscriber story'],
    'tangle-friday':['Tangle','Friday essay'], 'tangle-monday':['Tangle','Monday edition'],
    'evolve-declaration':['Evolve University','First lesson'], 'evolve-holdout':['Evolve University','Second lesson'],
    'aapc-meter':['AAPC','Article'], 'aapc-index':['AAPC','Issue index'],
    'http-auth':['HTTPBin','Sign-in test'], 'http-payment':['HTTPBin','Payment test'],
    'fixture-429-go':['HTTPBingo','Rate limit test'], 'rfc-robots':['RFC Editor','Crawler standard'],
    'research-compute-policy':['Harvard','Computing policy'], 'simon':['Simon Willison','Homepage'],
    'ask-earth':['Ask the Earth','Developers'], 'vike':['Vike','API docs'], 'flow-data':['FlowData','API docs'],
    'example-html':['Example.org','Homepage'],
  };
  const featured = ['gtm-directory-policy','new-scientist-paid','new-scientist-free','disconnect-paid','kasada-html','socionet-agent','course-challenge'];
  const titleOf = p => pages[keyOf(p)] || [host(p.url), new URL(p.url).pathname];
  function reader(p) {
    if (p.challenge) return 'Challenge';
    if (p.login) return 'Sign-in';
    if (p.status === 429) return 'Rate limit';
    if (p.status === 402) return 'Payment';
    if (p.status !== 200 || p.pay === null) return 'Unknown';
    if (p.subscription) return 'Subscription';
    return p.pay.length ? 'Paywall clue' : 'None seen';
  }
  function keysLine(name, text) {
    const row = el('div', null, 'keyline');
    row.append(el('span', name), el('strong', text));
    return row;
  }
  function showPage(p) {
    const side = byId('page-detail'), [title, label, note] = titleOf(p);
    const observed = p.pay?.length ? p.pay.join(', ') : p.subscription ? 'requiresSubscription: true' : null;
    side.replaceChildren(el('span', label, 'kicker'), el('h3', title));
    if (note) side.append(el('p', note, 'insight'));
    side.append(keysLine('Page response', 'HTTP ' + p.status), keysLine('Reader clue', reader(p)),
      keysLine('Names excluded', p.denied.length + ' of 10'),
      keysLine('Same-site machine links', p.links ?? 'Unknown'), keysLine('Feeds', p.feeds ?? 'Unknown'));
    const detail = el('details');
    detail.append(el('summary','Inspect this record'), el('p', p.url), el('p', 'Page: ' + p.at + ' · Rules: ' + p.rules_at));
    if (observed) detail.append(labeled('Marker:', observed));
    if (p.challenge) detail.append(labeled('Challenge:', p.challenge.provider));
    for (const [id, names] of panels) {
      const denied = names.filter(n => p.denied.includes(n));
      detail.append(labeled(audience[id] + ' exclusions:', denied.join(', ') || 'None'));
    }
    if (p.rules_status === 404) detail.append(el('p','No rules file (404). This is not permission to reuse content.'));
    for (const [key, values] of Object.entries(p.preferences)) detail.append(labeled(key + ':', values.join(', ')));
    detail.append(el('p', 'MCP links: ' + (p.mcp ?? 'Unknown') + ' · Agent cards: ' + (p.cards ?? 'Unknown') + '. These two counts include external examples.'),
      externalLink(validation('page-pairs.json'), 'Saved results and hashes'));
    side.append(detail, el('div', prettyDate(p.at) + ' · Pacific time', 'source'));
  }
  function renderPages() {
    const mode = byId('page-cohort').value;
    const pairs = data.pages.filter(p => !/^(http|course-|fixture-)/.test(keyOf(p)) &&
      data.pages.filter(q => host(q.url) === host(p.url)).length > 1);
    const subset = {
      featured:featured.map(k => targets.get(k)), all:data.pages, pairs,
      restricted:data.pages.filter(p => p.denied.length), links:data.pages.filter(p => p.links),
      controls:data.pages.filter(p => /^(http|course-|fixture-)/.test(keyOf(p))),
    }[mode];
    byId('pages-total').textContent = subset.length + ' of ' + data.pages.length + ' pages · Full set: 22 hosts. Select a row for evidence.';
    const table = el('table',null,'page-table'), header = table.createTHead().insertRow();
    for (const name of ['Page','Reader',...Object.values(audience),'Machine links']) {
      const th = el('th',name); th.scope = 'col'; header.append(th);
    }
    const body = table.createTBody();
    for (const p of subset) {
      const row = body.insertRow(), [title,label] = titleOf(p), open=el('button',title);
      open.append(el('span', label)); open.setAttribute('aria-pressed','false');
      const th = el('th'); th.scope='row'; th.append(open); row.append(th);
      row.dataset.case = keyOf(p);
      row.insertCell().append(el('span',reader(p),reader(p)==='None seen' ? 'quiet' : 'notice'));
      for (const [id,names] of panels) {
        const td = row.insertCell(), group = el('div', null, 'marks');
        td.dataset.purpose=audience[id];
        group.setAttribute('role','img');
        const denied = names.filter(n => p.denied.includes(n));
        group.title = audience[id]+': '+(denied.length ? denied.join(', ') + ' excluded' : 'none excluded');
        group.setAttribute('aria-label',group.title);
        names.forEach(name => group.append(el('i',null,'tile'+(denied.includes(name)?' deny':''))));
        td.append(group);
      }
      row.insertCell().append(p.links === null ? 'Unknown' : String(p.links));
      row.addEventListener('click', () => {
        for (const tr of body.rows) {
          tr.classList.toggle('active',tr===row);
          tr.querySelector('button').setAttribute('aria-pressed',String(tr===row));
        }
        showPage(p);
        if (innerWidth < 960 && row.isConnected) byId('page-detail').scrollIntoView({block:'nearest'});
      });
    }
    body.rows[0].click();
    byId('page-grid').replaceChildren(table);
  }
  function renderRanked() {
    const band = +byId('rank-band').value;
    const rows = data.ranked.filter(r => !band || band === (r.rank <= 1000 ? 1 : r.rank <= 10000 ? 2 : 3));
    const known = rows.filter(r => r.excluded);
    const chart = byId('rank-chart'), labels = el('div'), totals = el('div'), cols = el('div', null, 'rank-columns');
    for (const [key] of panels) {
      labels.append(el('span', audience[key]));
      totals.append(el('strong',known.filter(r => r.excluded[key] > 0).length+' / '+known.length));
    }
    function select(button,r) {
      for (const col of cols.children) col.setAttribute('aria-pressed',String(col===button));
      const side = byId('rank-detail');
      side.replaceChildren(el('span','Rank '+r.rank.toLocaleString('en-US')+' · '+r.date_utc+' UTC','kicker'),
        el('h3',r.host.replace(/^www\./,'')),el('p',r.excluded ? 'Names excluded at the homepage' : 'We couldn’t determine the rules. All four answers are unknown.'));
      for (const [key,names] of panels) side.append(keysLine(audience[key],r.excluded ? r.excluded[key]+' of '+names.length : 'Unknown'));
      side.append(el('p','Rules file: HTTP '+r.status+([404,410].includes(r.status)?' · No file, not an explicit grant.':''),'source'));
    }
    for (const r of rows) {
      const col = el('button');
      col.title = r.host; col.setAttribute('aria-label','Inspect '+r.host);
      for (const [key,names] of panels) {
        const n = r.excluded?.[key];
        col.append(el('i', null, 'tile '+(n == null?'unknown':n===0?'':n===names.length?'deny':'some')));
      }
      col.addEventListener('click',()=>select(col,r)); cols.append(col);
    }
    const chosen = rows.findIndex(r => r.excluded?.ai_training);
    cols.children[Math.max(chosen,0)].click();
    chart.replaceChildren(labels,cols,totals);
    byId('rank-summary').textContent = known.length+' of '+rows.length+' sites gave a usable answer. '+(rows.length-known.length)+' unknown.';
  }
  function machineChart() {
    const rows = data.fields.find(f => f.key === 'agent.interface_links').samples.filter(s=>s.report.endsWith('12-16-machine-followup.json'));
    const sample = rows.map(r=>targets.get(r.case.slice('machine-'.length)));
    for (const [key,title,note] of [
      ['links','Machine links','Any same-site candidate, including ordinary API documentation.'],
      ['mcp','MCP links','Links to a tool protocol, including third-party examples.'],
      ['cards','Agent cards','Links to descriptions of an agent and its capabilities.'],
    ]) {
      const group = el('details'), bar=el('summary'), line=el('span',null,'unitline');
      const present = sample.filter(p=>p[key]>0);
      for (const p of sample) line.append(el('i',null,p[key]?'on':''));
      bar.append(el('b',title),line,el('strong',present.length+' of '+sample.length));
      group.append(bar,el('p',note+' Found on: '+present.map(p=>host(p.url)).join(', ')+'.'));
      byId('machine-chart').append(group);
    }
    for (const [key,title] of [['provider_named_dns','Names TollBit'],['verification_txt','Separate verification'],[null,'No supporting record']]) {
      const cases=data.gateways.filter(g=>g.basis===key);
      const article=el('article'); article.append(el('h4',title+' · '+cases.length), el('p', cases.map(g=>g.domain).join(', ')));
      byId('gateways').append(article);
    }
  }
  function renderQuestions() {
    data.questions.forEach(question => {
      const fields = question.fields.map(k => data.fields.find(f => f.key === k));
      const score = completion(fields);
      const group = el('details', null, 'question'), title = el('summary');
      title.append(el('span', question.topic, 'topic'), el('strong', question.title),
        el('span', score.ready + ' / ' + score.total + ' Ready', 'readiness'));
      group.append(title, el('p', question.limit));
      for (const field of fields) {
        const item=el('details'), brief=el('summary');
        const name=el('b',field.label);
        name.append(el('small',field.samples.length+' recorded comparisons','trial-count'));
        brief.append(name,el('span',field.answers),badge(field.status,statusColors[field.status]));
        item.append(brief);
        item.addEventListener('toggle',()=>{if(item.open && item.children.length===1)item.append(fieldDetails(field));});
        group.append(item);
      }
      byId('questions').append(group);
    });
  }
  /* PILOT_VIEW */
  function navigate() {
    const hash = location.hash.slice(1);
    const registry = hash.startsWith('guide-') || ['evidence','first-release','checks','latest-checks','remaining'].includes(hash);
    const methods = ['progress','methods','notes','history','reuse','providers','policy-scores'].includes(hash);
    const pilot = ['', 'top', 'main', 'pilot', 'coverage', 'pilot-browser'].includes(hash);
    byId('pilot').hidden=!pilot;
    byId('indicators').hidden=!registry;
    byId('progress').hidden=!methods;
    byId('findings').hidden=registry||methods||pilot;
    const lens = ['machines','lead','rules'].includes(hash)?hash:hash==='case-panel'?'rules':'compare';
    const target = pilot?'pilot':registry?'first-release':methods?'progress':'compare';
    const current = registry ? (hash.startsWith('guide-')?'evidence':hash==='remaining'?'latest-checks':hash) : lens;
    for (const link of document.querySelectorAll('.mast nav a, .lenses a')) {
      const selected=link.hash==='#'+(link.closest('.mast')?target:current);
      if(selected)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');
    }
    for (const section of document.querySelectorAll('.lens')) section.hidden=section.id!==lens;
    byId('first-release').hidden=current!=='first-release';
    byId('evidence').hidden=current==='first-release';
    if (registry && (!hash.startsWith('guide-') || byId('evidence').dataset.view === undefined)) setMode(current);
    if (registry) byId('evidence').dataset.view = current;
    if (hash==='coverage'||hash==='pilot-browser'||hash==='case-panel'||hash.startsWith('guide-')) byId(hash)?.scrollIntoView();
    else window.scrollTo(0,0);
  }
  renderPilot();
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
  const setMode = setupFields();
  renderPages(); renderRanked(); renderQuestions(); machineChart();
  byId('page-cohort').onchange=renderPages;
  byId('rank-band').onchange=renderRanked;
  byId('which-path').onchange=renderPanel;
  window.addEventListener('hashchange',navigate);
  window.addEventListener('load',()=>requestAnimationFrame(navigate),{once:true});
  navigate();
  renderPanel();
  const homeFields = ['human.homepage_status','metadata.feeds','crawler.homepage_policy_allowed',
    'metadata.llms_txt_status','preservation.archive_coverage'].map(key => data.fields.find(f => f.key === key));
  byId('comparison-table').append(pairTable(homeFields), externalLink(data.examples_url,'Dated snapshot readings'));
})();
