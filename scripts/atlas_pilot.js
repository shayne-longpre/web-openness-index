// The public snapshot contains counts only. The 37 questions and the historical
// validation registry overlap, but the two are not interchangeable.
function renderPilot() {
  const {rules, groups, outcomes, reasons, indicators, as_of, browser, rounds} = data.pilot;
  const count = n => n.toLocaleString('en-US');
  const percent = (n, d) => (100 * n / d).toFixed(1) + '%';
  const date = byId('pilot-date');
  date.dateTime = as_of.slice(0,10);
  date.textContent = new Date(as_of.slice(0,16).replace(' ','T')+'Z').toLocaleDateString(
    'en-US', {timeZone:'America/Los_Angeles', month:'short',day:'numeric',year:'numeric'});
  const total = groups.panel.sites;
  const denied = key => rules.counts[key].all + rules.counts[key].some;
  byId('pilot-intro').textContent = 'Of the ' + count(rules.sites) +
    ' sites where we could assess crawler rules, ' + count(denied('ai_training')) +
    ' excluded at least one AI training crawler. Just ' + count(denied('search')) +
    ' did so for traditional search.';
  byId('rules-base').textContent = 'Share of sites excluding at least one bot in each group.';
  const labels = {ai_training:'AI training', ai_search:'AI search', user_requested:'On a user’s behalf', search:'Traditional search'};
  const scale = Math.max(5, Math.ceil(20 * Math.max(...Object.keys(labels).map(denied)) / rules.sites) * 5);
  for (const [key, label] of Object.entries(labels)) {
    const n = denied(key), names = data.panel.purposes[key];
    const bar = el('div', null, 'rule-bar'), track = el('span', null, 'rule-track');
    const fill = el('i');
    fill.style.width = 10000 * n / rules.sites / scale + '%';
    track.append(fill);
    bar.append(el('span', label), track, el('strong',percent(n,rules.sites)), el('span', count(n)+' sites'));
    byId('exclusions').append(bar);
    const detail = rules.counts[key];
    byId('pilot-names').append(labeled(label+':', names.join(', ')+'. Excluded all: ' +
      detail.all + '; some: ' + detail.some + '; none: ' + detail.none + '.', 'sub'));
  }
  const axis = el('div', null, 'rule-bar');
  const ticks = el('span',null,'rule-ticks');
  for (let i=0;i<=5;i++) ticks.append(el('span', i*scale/5 + '%'));
  axis.append(el('span'), ticks);
  byId('exclusions').append(axis);
  byId('outcome-caption').textContent = count(total) + ' sampled domains. Each square represents one site.';
  for (const [key, title] of [['html','Usable page'],['stops','Clear stop'],['unresolved','Unresolved']]) {
    const n = outcomes[key], label = el('span');
    label.append(el('i',null,key),el('strong',count(n)), ' '+title);
    byId('outcome-labels').append(label);
    for (let i=0;i<n;i++) byId('outcome-map').append(el('i',null,key));
  }
  const reasonList = pairs => pairs.filter(([k]) => reasons[k])
    .map(([k,label]) => count(reasons[k])+' '+label).join(' · ')+'.';
  byId('outcome-reasons').append(
    labeled('Clear stops:', reasonList([['policy','crawler exclusions'],['access','access restrictions or challenges'],
      ['http','other HTTP errors'],['notice','service notices']])),
    labeled('Unresolved:', reasonList([['redirect','redirects'],['network','connection or DNS failures'],
      ['unclear','unclear responses'],['local','collector limits'],['unvisited','not visited'],['no_receipt','missing records']])));
  const scopes = {usable:'Usable pages now', fixed:'Original usable sites', panel:'All sampled sites'};
  const scope = byId('pilot-scope'), query = byId('pilot-search');
  for (const [key,title] of Object.entries(scopes)) {
    scope.append(option(key, title+' ('+count(groups[key].sites)+')'));
  }
  let filter = 'all';
  const filters = {all:'All', core:'Core', full:'Every site', gaps:'Gaps'};
  for (const [key,title] of Object.entries(filters)) {
    const button = el('button',title);
    button.dataset.filter = key;
    button.onclick = () => {filter = key; draw();};
    byId('pilot-modes').append(button);
  }
  const extra = {
    'human.source_text':['Text / sparse copy / script shell', 'Remove markup and scripts from the response. The remaining text may be navigation, not the article.'],
    'human.rendered_gates':['Sign-in / payment / consent / bot check / none seen', 'Check visible elements after rendering. A notice is not proof that it blocked anyone.'],
    'crawler.work_policy_delta':['Same / more restrictive / less restrictive / mixed', 'Apply the same crawler rules to the landing page and a selected content link. This does not require fetching the link.'],
    'agent.webmcp_forms':['Declared tool forms / none found', 'Look for forms with both a tool name and a description in the original HTML. Never submit a form.'],
    'agent.webmcp_runtime':['Registered tools / none / unsupported', 'Ask the browser which tools registered. A missing feature or script cannot prove that no tools exist.'],
    'agent.tool_capabilities':['Read / search / ask / act / unknown', 'Classify verbs in declared or registered tool names. Do not invoke tools or infer permissions.'],
    'agent.tool_submission':['Automatic submission requested / not requested', 'Read the automatic submission attribute on declared tool forms. Without a form this question does not apply.'],
    'agent.webmcp_reference':['Browser tool API mentioned / not found', 'Check inline scripts for references to the browser tool API. Even example code may mention it.']
  };
  const registry = new Map(data.fields.map(f=>[f.key,f]));
  const groupsInOrder = [...new Set(indicators.map(r=>r.group))];
  const descriptions = indicators.map(row => {
    const field = registry.get(row.key);
    const [answers,how] = extra[row.key] || [field.answers, field.how];
    const words = [row.key,row.group,row.question,answers,how,field?.label,field?.what].join(' ').toLowerCase();
    return {...row, answers, how, words, status:field?.status || 'Pilot'};
  }).sort((a,b)=>Number(b.core)-Number(a.core));
  function entry(row, size) {
    const {answered,na} = row.coverage[scope.value], open = size - answered - na;
    const detail = el('details',null,'pilot-row');
    detail.dataset.key = row.key;
    const line = el('summary');
    const title = el('span',row.question,'pilot-question');
    if (row.core) title.append(el('span','Core','core-mark'));
    const track = el('span',null,'coverage-track');
    track.setAttribute('aria-hidden','true');
    for (const [cls,n] of [['answered',answered],['open',open],['na',na]]) {
      const block = el('i',null,cls);
      block.style.width = 100*n/size+'%';
      track.append(block);
    }
    line.append(title, el('span',row.status,'pilot-status'),track, el('span',count(answered)+' / '+count(size),'fraction'));
    const body = el('div',null,'pilot-answer');
    body.append(labeled('Possible answers:',row.answers), labeled('How we check:',row.how),
      el('p',count(answered)+' answered · '+count(open)+' unknown · '+count(na)+' not applicable','sub'));
    if (browser.grades[row.key]) {
      const g=browser.grades[row.key];
      body.append(labeled('Browser evidence on current usable pages:',
        g.complete+' complete · '+g.corroborated+' confirmed in a second view · '+g.witnessed+' single-view clues. Partial checks do not increase the coverage count.'));
    }
    body.append(el('code',row.key));
    detail.append(line,body);
    return detail;
  }
  function draw() {
    const key = scope.value, {sites,core} = groups[key];
    const full = row => row.coverage[key].answered === sites;
    const terms = query.value.trim().toLowerCase().split(/\s+/);
    for (const button of byId('pilot-modes').children) {
      button.setAttribute('aria-pressed', String(filter === button.dataset.filter));
    }
    const selected = descriptions.filter(r => terms.every(t=>r.words.includes(t)) &&
      (filter==='all'||(filter==='core'&&r.core)||(filter==='full'&&full(r))||(filter==='gaps'&&!full(r))));
    const headline = el('strong',descriptions.filter(full).length+' of '+descriptions.length);
    byId('pilot-current').replaceChildren(headline,' indicators answered on every site in this group. ',
      count(core)+' of '+count(sites)+' sites answered all ten core questions.');
    byId('pilot-count').textContent = selected.length+' of '+indicators.length+' indicators shown';
    const list = byId('pilot-rows');
    list.replaceChildren();
    for (const label of groupsInOrder) {
      const items = selected.filter(r=>r.group===label);
      if (!items.length) continue;
      const section = el('section');
      const heading = el('h3',label);
      heading.append(el('span',items.filter(full).length+' of '+items.length+' cover every site'));
      section.append(heading,...items.map(row=>entry(row,sites)));
      list.append(section);
    }
    if (!selected.length) list.append(el('p', 'No indicators match. Try another group or clear the search.'));
  }
  scope.onchange = draw;
  query.oninput = draw;
  draw();
  const {tools,repeated,works,screens} = browser;
  const linkedOnly = works?.additional || 0, verified = browser.checked + linkedOnly;
  byId('browser-summary').textContent = 'On '+verified+' of '+outcomes.html+
    ' sites with usable pages, we could verify at least one browser finding. Only '+browser.complete+
    ' landing pages passed all rendering checks. Each site counts once below.';
  for (const [key,n,title] of [
    ['answered',browser.complete,'Complete render'],
    ['repeated',browser.checked-browser.complete,'Repeated landing result'],
    ['linked',linkedOnly,'Linked page only'],
    ['open',outcomes.html-verified,'No verified browser result']
  ]) {
    const segment = el('span',null,key), label = el('span');
    segment.style.flex = n;
    label.append(el('i',null,key),el('strong',count(n)), ' '+title);
    byId('browser-bar').append(segment);
    byId('browser-key').append(label);
  }
  byId('browser-detail').append(
    labeled('Landing pages.', browser.checked+' sites had a checked result. Both browsers agreed on '+
      (repeated.unchanged+repeated.changed)+' paragraph comparisons: '+
      repeated.unchanged+' unchanged, '+repeated.changed+' changed. Missing files affected '+repeated.missing_files+
      ' of these views. They do not establish that a visitor could read the full page.'));
  if (works?.current) byId('browser-detail').append(
    labeled('Linked pages.', 'We verified paragraph comparisons on '+works.corroborated+
      ' of '+works.total+' saved pages. '+works.current+' still match the latest visit, adding '+works.additional+
      ' distinct sites.' + (works.changed===1 && works.unchanged_without_scripts===1 ?
        ' One article changed only when scripts ran.' : '')));
  if (screens?.attempted) byId('browser-detail').append(
    labeled('First screen.', 'On '+screens.frontmost+' of '+screens.attempted+
      ' saved landing pages, both browsers showed the same piece of text in view. A menu counts. This check alone cannot tell us whether a story was readable.'));
  if (tools.eligible) byId('browser-detail').append(
    labeled('Assistant tools.', 'With experimental WebMCP support enabled, Chrome confirmed registrations on '+
      tools.corroborated+' of '+tools.eligible+' sites where the first browser found tools. On '+
      tools.withheld_zero+' sites, registrations disappeared when we withheld the shared script. No tools were used.'));
  const table=el('table'), headings=el('tr');
  for (const label of ['Round','Clear outcomes','Complete indicators on original usable sites','Direct answers']) headings.append(el('th',label));
  table.append(headings);
  for (const r of rounds) {
    const tr=el('tr');
    for (const value of [r.label,count(r.clear)+' / '+count(total),r.universal+' / '+indicators.length,count(r.answers)]) tr.append(el('td',value));
    table.append(tr);
  }
  byId('pilot-rounds').append(table);
}
