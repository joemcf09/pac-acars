/* Cargo programs share accepted PIREPs with the logbook; no separate flight credit. */
let cargoStatsVersion = 0;
function cargoStatsNav() {
  return `<nav class="cargo-tabs" aria-label="My stats sections">${[['overview','Overview'],['passport','Cargo Passport'],['campaigns','Cargo Campaigns']].map(([id,label]) => `<button type="button" class="${(S.statsTab || 'overview') === id ? 'active' : ''}" data-stats-tab="${id}" aria-current="${(S.statsTab || 'overview') === id ? 'page' : 'false'}">${label}</button>`).join('')}</nav>`;
}
document.addEventListener('click', event => {
  const tab = event.target.closest('[data-stats-tab]');
  const airport = event.target.closest('[data-passport-airport]');
  if (!tab && !airport) return;
  S.statsTab = airport ? 'passport' : tab.dataset.statsTab;
  S.cargoAirport = airport ? airport.dataset.passportAirport : '';
  if ($('#view-stats').hidden) show('stats'); else loadStats();
});
const cargoDate = t => new Date(t * 1000).toLocaleDateString('en-US', {timeZone:'UTC',year:'numeric',month:'short',day:'numeric'});
function cargoCollectionCards(collections) {
  return collections.map(c => `<article class="cargo-collection ${c.earned ? 'earned' : ''}"><div class="kicker">${c.earned ? 'Collection earned' : `${c.stamped.length} / ${c.required.length} stamps`}</div><h3>${esc(c.title)}</h3><p>${esc(c.description)}</p><div class="cargo-airports">${c.required.map(i => `<span class="${c.stamped.includes(i) ? 'stamped' : ''}">${esc(i)} ${c.stamped.includes(i) ? '✓' : '○'}</span>`).join('')}</div>${c.earned ? `<small>Completed ${cargoDate(c.earned_at)} UTC</small>` : '<small>Make an accepted cargo delivery to every station.</small>'}</article>`).join('');
}
const campaignDateInput = seconds => new Date(seconds * 1000).toISOString().slice(0, 10);
const campaignAmount = (n, suffix = '') => n == null ? 'Unavailable' : fmt(n) + suffix;
const campaignMoney = n => n == null ? 'Unavailable' : new Intl.NumberFormat('en-US', {
  style:'currency', currency:'USD', maximumFractionDigits:2
}).format(n);
const campaignAirports = codes => codes.map(i =>
  `<button type="button" class="btn ghost small" data-station="${esc(i)}" data-campaign-read>${esc(i)}</button>`).join('');

function campaignEligibility(c, catalog) {
  const r = c.rules || {};
  const conditions = [
    r.origins?.length && ['Origins', r.origins.join(' · ')],
    r.aircraft?.length && ['Aircraft', r.aircraft.map(code => catalog?.aircraft[code] || S.fleet?.[code]?.name || code).join(' · ')],
    r.families?.length && ['Aircraft families', r.families.join(' · ')],
    r.operations?.length && ['Operations', r.operations.join(' · ')],
    r.min_cargo_lbs && ['Minimum cargo per flight', `${fmt(r.min_cargo_lbs)} lb`],
    r.min_distance_nm && ['Minimum recorded distance', `${fmt(r.min_distance_nm)} nm`],
    r.revenue_only && ['Flight revenue', 'Required'],
  ].filter(Boolean);
  return conditions.length ? `<dl class="campaign-facts">${conditions.map(([label, value]) =>
    `<div><dt>${label}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>` : '';
}

function campaignObjectives(c) {
  const airport = (c.airports || []).map(a => `<li><b>${esc(a.airport)}</b> · ${a.achieved ? 'Achieved' : `${fmt(a.remaining_lbs)} lb remaining`}
    <progress max="${a.target_lbs}" value="${a.cargo_lbs}" aria-label="${esc(a.airport)} objective"></progress>
    <span>${fmt(a.cargo_lbs)} of ${fmt(a.target_lbs)} lb</span></li>`).join('');
  const tiers = (c.tiers || []).map(t => `<li><b>${esc(t.name)}</b> · ${t.achieved ? 'Achieved' : 'In progress'}
    <progress max="${t.target_lbs}" value="${c.cargo_lbs}" aria-label="${esc(t.name)} objective"></progress>
    <span>${fmt(t.target_lbs)} lb · adds ${campaignMoney(t.reward_cash)} per eligible pilot</span>
    ${t.description ? `<p class="brief-note">${esc(t.description)}</p>` : ''}</li>`).join('');
  return `${airport ? `<h4>Destination objectives</h4><ul class="campaign-objectives">${airport}</ul>` : ''}
    ${tiers ? `<h4>Stretch objectives</h4><ul class="campaign-objectives">${tiers}</ul>` : ''}`;
}

function campaignParticipation(c, staff) {
  const {min_deliveries: flights, min_participant_lbs: pounds} = c.rules || {};
  if (staff) {
    return flights || pounds ? `<p class="brief-note">Per pilot minimum
      ${[flights && `${fmt(flights)} deliveries`, pounds && `${fmt(pounds)} lb`].filter(Boolean).join(' and ')}</p>` : '';
  }
  const personal = `Your contribution: <b>${fmt(c.personal_lbs)} lb</b> across ${fmt(c.personal_flights)} qualifying ${c.personal_flights === 1 ? 'delivery' : 'deliveries'}.`;
  if (!flights && !pounds) return `<p>${personal}</p>`;
  const requirements = [
    flights && `${fmt(c.personal_flights)} of ${fmt(flights)} deliveries`,
    pounds && `${fmt(c.personal_lbs)} of ${fmt(pounds)} lb`,
  ].filter(Boolean).join(' · ');
  const status = c.contributor_badge ? 'Campaign reward earned' : c.personal_eligible
    ? (c.phase === 'Archived' || c.phase === 'Ended' ? 'Participation requirements met' : 'Qualified for rewards achieved at closure')
    : 'Participation requirements in progress';
  return `<p>${personal}</p><p><b>${status}</b> · ${requirements}</p>`;
}

function campaignControls(c, catalog) {
  const action = (name, label, primary = false) => `<button type="button" class="btn ${primary ? '' : 'ghost'} small"
    data-campaign-action="${name}" data-campaign-id="${c.id}">${label}</button>`;
  const schedule = c.launch_at
    ? `<span class="cargo-badge">Launches ${cargoDate(c.launch_at)} 00:00 UTC</span>${action('unschedule', 'Cancel auto-launch')}`
    : `<label>Auto-launch date (UTC) <input type="date" data-launch-date="${c.id}" value="${campaignDateInput(c.starts)}"></label>
       ${action('schedule', 'Set auto-launch')}`;
  return `<div class="campaign-actions">
    ${artworkButton('campaign', String(c.id), 'Campaign Patch Artwork')}
    ${c.state === 'draft' ? `${action('publish', 'Publish now', true)}${schedule}${action('archive', 'Discard draft')}` : ''}
    ${c.state === 'published' ? action('archive', 'Archive and stop credit') : ''}
  </div>${c.state === 'draft' ? `<details class="cargo-create"><summary>Edit draft</summary>
      ${campaignForm(catalog, c)}</details>` : ''}`;
}

function cargoCampaignCards(items, staff = false, catalog = null, canManage = false) {
  return items.map(c => `<article class="cargo-campaign">
    <div class="cargo-card-top">${cargoAwardArt(c)}<div><span class="kicker">${esc(c.state_detail || c.phase)}</span><h3>${esc(c.title)}</h3></div>
      ${c.contributor_badge ? '<span class="cargo-badge">Campaign patch earned</span>' : ''}</div>
    ${c.description ? `<p>${esc(c.description)}</p>` : ''}
    <p class="brief-note">${cargoDate(c.starts)} – ${cargoDate(c.ends - 1)} UTC${c.archived_at ? ` · Credit closed ${cargoDate(c.archived_at)} UTC` : ''}</p>
    <div class="cargo-airports">${c.destinations.length ? campaignAirports(c.destinations) : '<span>All destinations eligible</span>'}</div>
    ${campaignEligibility(c, catalog)}
    <div class="cargo-progress"><strong>${campaignAmount(c.cargo_lbs)} <small>/ ${fmt(c.target_lbs)} lb</small></strong>
      <span>${campaignAmount(c.pct, '%')}</span></div>
    ${c.pct == null ? '' : `<progress max="${c.target_lbs}" value="${c.cargo_lbs}" aria-label="${esc(c.title)} base cargo target"></progress>`}
    <p>${campaignAmount(c.flights, ' deliveries')} · ${campaignAmount(c.pilots, ' contributors')}${c.phase === 'Active' && c.next_lbs > 0 ? ` · ${fmt(c.next_lbs)} lb to ${esc(c.next_objective || 'the next objective')}` : ''}</p>
    ${campaignObjectives(c)}
    ${campaignParticipation(c, staff)}
    ${c.reward_cash > 0 ? `<p class="brief-note">Base reward per eligible pilot · Patch and <b>${campaignMoney(c.reward_cash)}</b></p>` : ''}
    ${c.goal_met && !staff ? `<p>Community achievement · Base objective${c.tiers.some(t => t.achieved) ? ' and achieved stretch objectives' : ''}
      ${c.earned_cash ? ` · ${campaignMoney(c.earned_cash)} per eligible pilot` : ''}</p>` : ''}
    ${c.baseline_lbs > 0 ? `<p class="brief-note">Includes a ${fmt(c.baseline_lbs)} lb starting balance${c.flown_lbs != null ? ` and ${fmt(c.flown_lbs)} lb flown by pilots` : ''}.</p>` : ''}
    ${c.top?.length ? `<p class="brief-note"><b>Top contributors:</b> ${c.top.map(t => `${esc(t.name)} (${fmt(t.cargo_lbs)} lb)`).join(' · ')}</p>` : ''}
    ${staff && c.state === 'draft' ? `<p class="brief-note"><b>Publication review</b> · Maximum bonus per eligible pilot
      ${campaignMoney((c.reward_cash || 0) + c.tiers.reduce((total,t) => total + t.reward_cash,0))}.
      The saved dates, eligibility and rewards become fixed on publication.</p>` : ''}
    ${staff ? `<details class="cargo-create" data-campaign-analytics="${c.id}"><summary>Analytics</summary><div class="campaign-report"></div></details>` : ''}
    ${staff ? (canManage ? campaignControls(c, catalog) : artworkButton('campaign', String(c.id), 'Campaign Patch Artwork')) : ''}
  </article>`).join('');
}
async function loadCargoPanel(version, active) {
  const root = $('#statsRoot'), pilot = S.me?.id, section = S.statsTab;
  const current = () => active() && version === cargoStatsVersion && S.me?.id === pilot && S.statsTab === section;
  root.innerHTML = `<div class="profile-bar"><h1>My stats</h1><span class="muted">Your cargo journey</span></div>${cargoStatsNav()}<p role="status">Loading ${section === 'passport' ? 'your passport' : 'cargo campaigns'}…</p>`;
  try {
    const data = await api(section === 'passport' ? '/api/pilot/cargo-passport' : '/api/pilot/cargo-campaigns');
    if (!current()) return;
    if (section === 'campaigns') {
      root.innerHTML = `<div class="profile-bar"><h1>My stats</h1></div>${cargoStatsNav()}<div class="cargo-hero"><div><div class="kicker">Move freight together</div><h2>Cargo Campaigns</h2><p>Every qualifying delivery brings the airline closer to a shared goal.</p></div></div><p class="brief-note">Campaign credit follows accepted human cargo deliveries and uses the report filing time in UTC. A flight may support multiple campaigns. Check each campaign’s qualifying routes and reward requirements.</p>
      ${data.campaigns.length ? `<div class="cargo-campaign-grid">${cargoCampaignCards(data.campaigns)}</div>` : '<div class="notice">No campaigns published yet. Staff can create the first operation in Staff → Cargo campaigns.</div>'}`;
      return;
    }
    const t = data.totals;
    root.innerHTML = `<div class="profile-bar"><h1>My stats</h1></div>${cargoStatsNav()}<div class="cargo-hero"><div><div class="kicker">Pagani Air Cargo · Pilot passport</div><h2>Every delivery leaves a mark.</h2><p>Your accepted cargo history, collected one destination at a time.</p></div><div class="cargo-hero-count"><strong>${t.airports}</strong><span>destination stamps</span></div></div>
      <div class="cargo-summary"><span><b>${t.countries}</b> countries / territories</span><span><b>${fmt(t.deliveries)}</b> deliveries</span><span><b>${fmt(t.cargo_lbs)} lb</b> delivered</span><span><b>${data.collections.filter(c => c.earned).length} / ${data.collections.length}</b> collections earned</span></div>
      <p class="brief-note">Historical flights count automatically. Stamps are for accepted, successful cargo arrivals—not departure visits. Pending, demo, checkride, ferry and diverted flights are excluded, so totals can differ from Overview. Review corrections update stamps and collection awards.</p>
      ${data.unknown_deliveries ? `<p class="notice">${fmt(data.unknown_deliveries)} deliveries have destinations missing from the airport directory and cannot receive a stamp yet.</p>` : ''}
      <div class="section-h"><div><h2>Your delivery map</h2><p>Select a destination for its first delivery and total cargo.</p></div></div><div class="stats-map" id="cargoPassportMap"></div>
      <div class="section-h"><div><h2>Cargo collections</h2><p>Earn recognition for connecting freight gateways. These awards also appear on Career.</p></div></div><div class="cargo-collection-grid">${cargoCollectionCards(data.collections)}</div>
      <div class="section-h"><div><h2>Passport stamps</h2><p>One stamp per destination, with all qualifying deliveries combined.</p></div><label class="cargo-search">Find a stamp<input type="search" id="cargoStampSearch" placeholder="ICAO, city or country code" value="${esc(S.cargoAirport || '')}"></label></div><div id="cargoStamps"></div>`;
    let visible = 24;
    const draw = () => {
      const q = $('#cargoStampSearch').value.trim().toLowerCase();
      const stamps = data.stamps.filter(s => `${s.icao} ${s.city} ${s.name} ${s.country}`.toLowerCase().includes(q));
      $('#cargoStamps').innerHTML = `<p class="brief-note">${Math.min(visible,stamps.length)} of ${stamps.length} matching stamps</p><div class="cargo-stamp-grid">${stamps.slice(0,visible).map(s => `<article class="cargo-stamp"><div class="cargo-stamp-top"><span>PAC · CARGO DELIVERED</span><b>${esc(s.country)}</b></div><h3>${esc(s.icao)}</h3><p>${esc(s.city || s.name)}</p><span class="cargo-stamp-date">${cargoDate(s.first)} UTC</span><p>${fmt(s.deliveries)} ${s.deliveries === 1 ? 'delivery' : 'deliveries'} · ${fmt(s.cargo_lbs)} lb</p><button type="button" class="btn ghost small" data-cargo-pirep="${s.first_pirep}">First delivery report →</button></article>`).join('')}</div>${!stamps.length ? '<p class="notice">No matching stamps yet. Your next accepted cargo delivery could be your first.</p>' : ''}${visible < stamps.length ? '<button class="btn ghost" type="button" id="moreCargoStamps">Show more stamps</button>' : ''}`;
      root.querySelectorAll('[data-cargo-pirep]').forEach(b => b.onclick = () => openDetail(Number(b.dataset.cargoPirep)));
      if ($('#moreCargoStamps')) $('#moreCargoStamps').onclick = () => {visible += 24; draw();};
    };
    $('#cargoStampSearch').oninput = () => {visible=24;draw();}; draw();
    if (HAS_MAP) {
      const map = S.cargoMap = makeBaseMap($('#cargoPassportMap'), {theme:document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'}).map;
      const points = data.stamps.filter(s => Number.isFinite(s.lat) && Number.isFinite(s.lon));
      points.forEach(s => L.circleMarker([s.lat,s.lon],{radius:7,color:'#fff',weight:2,fillColor:'#C80000',fillOpacity:.9}).addTo(map).bindPopup(`<b>${esc(s.icao)} · ${esc(s.city || s.name)}</b><br>First delivery ${cargoDate(s.first)} UTC<br>${fmt(s.deliveries)} ${s.deliveries === 1 ? 'delivery' : 'deliveries'} · ${fmt(s.cargo_lbs)} lb`).on('click',()=>{$('#cargoStampSearch').value=s.icao;visible=24;draw();}));
      if(points.length)map.fitBounds(points.map(s=>[s.lat,s.lon]),{padding:[30,30],maxZoom:6});else map.setView([30,-40],2);
    } else $('#cargoPassportMap').innerHTML='<p class="muted" style="padding:20px">Map unavailable. Your stamps and collections are listed below.</p>';
  } catch(e) {
    if(current()) {root.innerHTML=`<div class="profile-bar"><h1>My stats</h1></div>${cargoStatsNav()}<p role="alert">${esc(e.message)}</p><button class="btn ghost" type="button" id="cargoRetry">Try again</button>`;$('#cargoRetry').onclick=loadStats;}
  }
}
async function fillCargoAwards() {
  const root=$('#cargoCareerAwards'),pilot=S.me?.id;
  if(!root)return;
  try {
    const p=await api('/api/pilot/cargo-passport');
    if(!root.isConnected || S.me?.id!==pilot)return;
    root.innerHTML=`<div class="section-h"><div><h2>Cargo Passport awards</h2><p>${p.collections.filter(c=>c.earned).length} of ${p.collections.length} collections earned from accepted cargo deliveries.</p></div><button class="btn ghost small" data-stats-tab="passport">Open passport</button></div><div class="cargo-collection-grid">${cargoCollectionCards(p.collections)}</div>`;
  } catch(e){if(root.isConnected)root.innerHTML='<p class="muted">Cargo Passport awards are temporarily unavailable.</p>';}
}
function campaignNumber(name, label, value = 0, max = 1000000000, min = 0, step = 1) {
  return `<label>${label}<input name="${name}" type="number" min="${min}" max="${max}" step="${step}" value="${value}" required></label>`;
}

function campaignChoice(name, label, options, selected = []) {
  return `<fieldset class="campaign-choices"><legend>${label}</legend><div>${Object.entries(options).map(([code, text]) =>
    `<label><input type="checkbox" name="${name}" value="${esc(code)}" ${selected.includes(code) ? 'checked' : ''}>${esc(text)}</label>`).join('')}</div></fieldset>`;
}

function campaignRepeatRow(kind, row = {}) {
  if (kind === 'airport') {
    return `<div class="campaign-repeat" data-campaign-row><label>Airport ICAO<input name="airport" value="${esc(row.airport || '')}" maxlength="4" required></label>
      ${campaignNumber('airport_lbs', 'Destination objective (lb)', row.target_lbs || '', undefined, 1)}
      <button type="button" class="btn ghost small" data-campaign-remove aria-label="Remove destination objective">Remove</button></div>`;
  }
  return `<div class="campaign-repeat" data-campaign-row><label>Tier name<input name="tier_name" value="${esc(row.name || '')}" maxlength="60" required></label>
    ${campaignNumber('tier_lbs', 'Cumulative cargo (lb)', row.target_lbs || '', undefined, 1)}
    ${campaignNumber('tier_cash', 'Additional bonus ($)', row.reward_cash || 0, 1000000, 0, .01)}
    <label class="campaign-wide">Tier description (optional)<input name="tier_description" value="${esc(row.description || '')}" maxlength="300"></label>
    <button type="button" class="btn ghost small" data-campaign-remove aria-label="Remove stretch objective">Remove</button></div>`;
}

function campaignForm(catalog, c = {}) {
  const r = c.rules || {};
  const today = new Date().toISOString().slice(0,10);
  return `<form class="cargo-form" data-campaign-form="${c.id || ''}">
    <fieldset><legend>General</legend>
      <label>Campaign title<input name="title" required minlength="3" maxlength="80" value="${esc(c.title || '')}"></label>
      <div><label for="campaign-description-${c.id || 'new'}">Description</label>
        <textarea id="campaign-description-${c.id || 'new'}" name="description" maxlength="1000" rows="3">${esc(c.description || '')}</textarea></div>
      <div class="cargo-form-row">
        <label>Start date (UTC)<input name="start_date" type="date" required value="${c.starts ? campaignDateInput(c.starts) : today}"></label>
        <label>Last day (UTC, inclusive)<input name="end_date" type="date" required value="${c.ends ? campaignDateInput(c.ends - 1) : today}"></label>
      </div>
      <p class="brief-note">${c.id ? `Artwork source · <b data-artwork-source="campaign:${c.id}">${esc(c.artwork_source)}</b>. Use Campaign Patch Artwork to update it.`
        : 'Save the draft to upload artwork or schedule automatic publication.'}</p>
    </fieldset>
    <fieldset><legend>Flight eligibility</legend>
      <p class="brief-note">Leave a restriction blank to allow all. Separate airport codes with commas or spaces.</p>
      <div class="cargo-form-row">
        <label>Origin ICAOs<input name="origins" value="${esc((r.origins || []).join(', '))}"></label>
        <label>Destination ICAOs<input name="destinations" value="${esc((c.destinations || []).join(', '))}"></label>
      </div>
      <details><summary>Aircraft and operation restrictions</summary>
        ${campaignChoice('aircraft', 'Aircraft types', catalog.aircraft, r.aircraft)}
        ${campaignChoice('families', 'Aircraft families', Object.fromEntries(Object.entries(catalog.families).map(([name, codes]) =>
          [name, `${name} (${codes.join(', ')})`])), r.families)}
        ${campaignChoice('operations', 'Operation types', Object.fromEntries(catalog.operations.map(op => [op,op])), r.operations)}
      </details>
      <div class="cargo-form-row">
        ${campaignNumber('min_cargo_lbs', 'Minimum flight cargo (lb)', r.min_cargo_lbs, 9999999)}
        ${campaignNumber('min_distance_nm', 'Minimum flight distance (nm)', r.min_distance_nm, 100000)}
        <label class="campaign-check"><input type="checkbox" name="revenue_only" ${r.revenue_only ? 'checked' : ''}>Require recognized flight revenue</label>
      </div>
    </fieldset>
    <fieldset><legend>Campaign objectives</legend>
      <div class="cargo-form-row">
        ${campaignNumber('target_lbs', 'Base cargo objective (lb)', c.target_lbs || 500000, undefined, 1)}
        ${campaignNumber('baseline_lbs', 'Starting cargo balance (lb)', c.baseline_lbs || 0)}
      </div>
      <div data-campaign-rows="airport">${(r.airport_targets || []).map(a => campaignRepeatRow('airport', a)).join('')}</div>
      <button type="button" class="btn ghost small" data-campaign-add="airport">Add destination objective</button>
      <div data-campaign-rows="tier">${(r.tiers || []).map(t => campaignRepeatRow('tier', t)).join('')}</div>
      <button type="button" class="btn ghost small" data-campaign-add="tier">Add stretch objective</button>
      <p class="brief-note">Enter stretch objectives in ascending cargo order. Stretch bonuses add to the base reward.</p>
    </fieldset>
    <fieldset><legend>Participation and rewards</legend>
      <div class="cargo-form-row">
        ${campaignNumber('reward_cash', 'Base bonus per eligible pilot ($)', c.reward_cash || 0, 1000000, 0, .01)}
        ${campaignNumber('min_deliveries', 'Minimum deliveries per pilot', r.min_deliveries, 100000)}
        ${campaignNumber('min_participant_lbs', 'Minimum cargo per pilot (lb)', r.min_participant_lbs)}
      </div>
    </fieldset>
    <button class="btn" type="submit">${c.id ? 'Save changes' : 'Save private draft'}</button><p role="status" data-campaign-status></p>
  </form>`;
}

function campaignFormData(form) {
  const data = new FormData(form);
  const number = name => Number(data.get(name));
  const codes = name => data.get(name).split(/[\s,]+/).filter(Boolean);
  const entries = (kind, fields) => [...form.querySelectorAll(`[data-campaign-rows="${kind}"] [data-campaign-row]`)].map(row =>
    Object.fromEntries(fields.map(([key, name, convert]) => [key, convert(row.querySelector(`[name="${name}"]`).value)])));
  return {
    action:'edit', title:data.get('title'), description:data.get('description'),
    start_date:data.get('start_date'), end_date:data.get('end_date'), destinations:codes('destinations'),
    target_lbs:number('target_lbs'), baseline_lbs:number('baseline_lbs'), reward_cash:number('reward_cash'),
    rules:{
      origins:codes('origins'), aircraft:data.getAll('aircraft'), families:data.getAll('families'),
      operations:data.getAll('operations'), min_cargo_lbs:number('min_cargo_lbs'),
      min_distance_nm:number('min_distance_nm'), revenue_only:data.has('revenue_only'),
      min_deliveries:number('min_deliveries'), min_participant_lbs:number('min_participant_lbs'),
      airport_targets:entries('airport', [['airport','airport',String],['target_lbs','airport_lbs',Number]]),
      tiers:entries('tier', [['name','tier_name',String],['target_lbs','tier_lbs',Number],
        ['reward_cash','tier_cash',Number],['description','tier_description',String]])
    }
  };
}

function campaignTable(headers, rows, label) {
  if (!rows.length) return '<p class="brief-note">No qualifying deliveries recorded.</p>';
  return `<div class="campaign-table" tabindex="0" role="region" aria-label="${label}"><table aria-label="${label}"><thead><tr>
    ${headers.map(h => `<th scope="col">${h}</th>`).join('')}</tr></thead><tbody>${rows.map(row =>
      `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

function campaignTrend(root, data) {
  const canvas = root.querySelector('canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const color = getComputedStyle(root).color;
  const plot = {left:80, right:696, top:16, bottom:175};
  const goals = [{name:'Base',target_lbs:data.target_lbs}, ...data.summary.tiers];
  const start = Math.floor(data.starts / 86400);
  const end = Math.max(start, Math.ceil(data.chart_end / 86400) - 1);
  const days = new Map(data.daily.map(d => [Math.floor(Date.parse(d.label)/86400000), d.cargo_lbs]));
  const values = [];
  let balance = data.baseline_lbs;
  for (let day = start; day <= end; day++) {
    const flown = days.get(day) || 0;
    balance += flown;
    values.push({flown, balance});
  }
  const maximum = Math.max(balance, ...goals.map(g => g.target_lbs));
  const step = (plot.right - plot.left) / values.length;
  const x = i => plot.left + (i + .5) * step;
  const y = lbs => plot.bottom - lbs / maximum * (plot.bottom - plot.top);
  ctx.font = '13px system-ui';
  ctx.fillStyle = color;
  ctx.textAlign = 'right';
  for (const frac of [0, .25, .5, .75, 1]) {
    ctx.fillText(fmt(maximum * frac), plot.left - 8, y(maximum * frac) + 4);
  }
  ctx.textAlign = 'left';
  ctx.fillText(cargoDate(start * 86400), plot.left, 199);
  ctx.textAlign = 'right';
  if (end !== start) ctx.fillText(cargoDate(end * 86400), plot.right, 199);
  ctx.fillStyle = '#308ab1';
  values.forEach((v, i) => ctx.fillRect(x(i) - step * .33, y(v.flown), step * .66, plot.bottom - y(v.flown)));
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(plot.left, y(data.baseline_lbs));
  values.forEach((v, i) => ctx.lineTo(x(i), y(v.balance)));
  ctx.stroke();
  ctx.strokeStyle = '#aa5835';
  ctx.lineWidth = 1;
  ctx.setLineDash([5,4]);
  for (const goal of goals) {
    ctx.beginPath();
    ctx.moveTo(plot.left, y(goal.target_lbs));
    ctx.lineTo(plot.right, y(goal.target_lbs));
    ctx.stroke();
  }
}

function campaignAnalytics(data) {
  const s = data.summary, cash = s.liability;
  let cumulative = data.baseline_lbs;
  const daily = data.daily.map(r => {
    cumulative += r.cargo_lbs;
    return [esc(r.label),fmt(r.cargo_lbs),fmt(cumulative),fmt(r.flights)];
  });
  const stats = [
    ['Qualifying cargo', campaignAmount(s.flown_lbs, ' lb')],
    ['Starting balance', campaignAmount(data.baseline_lbs, ' lb')],
    ['Credited progress', `${campaignAmount(s.cargo_lbs, ' lb')} / ${fmt(data.target_lbs)} lb`],
    ['Base cargo progress', campaignAmount(s.pct, '%')],
    ['Cargo to next objective', s.next_objective ? `${campaignAmount(s.next_lbs, ' lb')} · ${esc(s.next_objective)}` : campaignAmount(s.next_lbs, ' lb')],
    ['Qualifying deliveries', campaignAmount(s.flights)],
    ['Human contributors', campaignAmount(s.pilots)],
    ['Reward-eligible pilots', campaignAmount(s.eligible_count)],
    ['Average cargo per flight', campaignAmount(s.avg_cargo_lbs, ' lb')],
    ['Base bonus liability if achieved', campaignMoney(cash?.base)],
    ['Achieved stretch bonuses', campaignMoney(cash?.stretch)],
    [data.settled ? 'Settled bonuses' : 'Estimated earned bonuses', campaignMoney(cash?.earned)],
    ['Maximum at current participation', campaignMoney(cash?.maximum)],
  ];
  const grouped = (title, rows, aircraft = false) => `<h4>${title}</h4>${campaignTable(
    [aircraft ? 'Aircraft type' : 'Airport','Cargo (lb)','Deliveries', ...(aircraft ? ['Average (lb)'] : [])],
    rows.map(r => [esc(r.label || 'Unavailable'),fmt(r.cargo_lbs),fmt(r.flights),
      ...(aircraft ? [fmt(r.cargo_lbs / r.flights)] : [])]), title)}`;
  return `<h3>${esc(data.title)}</h3><p>${esc(data.state_detail)} · ${cargoDate(data.starts)} – ${cargoDate(data.ends - 1)} UTC</p>
    <dl class="campaign-facts">${stats.map(([label,value]) => `<div><dt>${label}</dt><dd>${value}</dd></div>`).join('')}</dl>
    ${campaignObjectives(s)}
    ${data.settled ? '' : '<p class="brief-note">Estimates depend on participation and objectives achieved when the campaign closes.</p>'}
    ${!data.detail_available ? '<p class="brief-note">Detailed historical records are unavailable for this campaign.</p>' : `
      <h4>Delivery trends (UTC)</h4>
      <canvas width="720" height="208" aria-label="Chart of daily and cumulative cargo and campaign targets" role="img"></canvas>
      <p class="brief-note">Blue bars · Daily cargo. Solid line · Cumulative cargo including starting balance. Dashed lines · Base and stretch objectives.</p>
      <details><summary>Daily cargo data</summary>${campaignTable(['Date (UTC)','Daily cargo (lb)','Cumulative cargo (lb)','Deliveries'],daily, 'Daily cargo data')}</details>
      <h4>Contributors</h4><div data-campaign-contributor-list></div>
      ${grouped('Origins', data.origins)}${grouped('Destinations', data.destinations)}${grouped('Aircraft', data.aircraft, true)}
    `}`;
}

async function fillCampaignAnalytics(panel, current) {
  const body = panel.querySelector('.campaign-report');
  const path = `/api/staff/cargo-campaigns/${panel.dataset.campaignAnalytics}/analytics`;
  const state = personnelState('campaign:' + panel.dataset.campaignAnalytics, {sort:'cargo_lbs',order:'desc',page:1});
  let {sort, order, page} = state;
  let requestVersion = 0;
  const headings = [['name','Pilot'],['flights','Deliveries'],['cargo_lbs','Cargo (lb)'],['share','Share'],['avg','Average (lb)'],
    ['eligible','Qualified'],['reward','Bonus']];
  async function render(reload = false) {
    Object.assign(state, {sort, order, page});
    const version = ++requestVersion;
    const container = reload ? body : body.querySelector('[data-campaign-contributor-list]');
    container.setAttribute('aria-busy','true');
    try {
      const data = await api(`${path}?sort=${sort}&order=${order}&page=${page}`);
      if (!current() || !panel.isConnected || version !== requestVersion) return;
      if (reload) {
        body.innerHTML = campaignAnalytics(data);
        campaignTrend(body,data);
      }
      const list = body.querySelector('[data-campaign-contributor-list]');
      if (!list) return;
      const headers = headings.map(([key,label]) => `<button type="button" class="btn ghost small" data-campaign-read data-sort="${key}"
        aria-label="Sort by ${label}${sort === key ? `, currently ${order === 'asc' ? 'ascending' : 'descending'}` : ''}">${label}${sort === key ? (order === 'asc' ? ' ↑' : ' ↓') : ''}</button>`);
      list.innerHTML = campaignTable(headers, data.contributors.map(p => [
          `${esc(p.name)} <small>${staffPilotLink(p.id)}</small>`,fmt(p.flights),fmt(p.cargo_lbs),p.share.toFixed(1)+'%',
          fmt(p.avg),p.eligible ? 'Yes' : 'No',campaignMoney(p.reward)
        ]), 'Campaign contributors')
        + (data.pages > 1 ? campaignPager(page, page < data.pages) : '');
      list.querySelectorAll('[data-sort]').forEach(button => button.onclick = () => {
        order = sort === button.dataset.sort && order === 'desc' ? 'asc' : 'desc';
        sort = button.dataset.sort;
        page = 1;
        render();
      });
      list.querySelectorAll('[data-page]').forEach(button => button.onclick = () => {
        page = Number(button.dataset.page);
        render();
      });
    } catch (e) {
      if (current() && panel.isConnected && version === requestVersion) container.innerHTML = `<p role="alert">${esc(e.message)}</p>`;
    } finally {
      if (version === requestVersion) container.removeAttribute('aria-busy');
    }
  }
  await render(true);
}

function campaignPager(page, more) {
  return `<div class="campaign-actions">
    <button type="button" class="btn ghost small" data-campaign-read data-page="${page-1}" ${page <= 1 ? 'disabled' : ''}>Previous</button>
    <span>Page ${page}</span>
    <button type="button" class="btn ghost small" data-campaign-read data-page="${page+1}" ${more ? '' : 'disabled'}>Next</button>
  </div>`;
}

async function fillCampaignHistory(panel, current, page = 1) {
  const body = panel.querySelector('.campaign-report');
  body.innerHTML = '<p role="status">Loading campaign history…</p>';
  try {
    const data = await api(`/api/staff/cargo-campaigns/history?page=${page}`);
    if (!current() || !panel.isConnected) return;
    body.innerHTML = campaignTable(['Campaign', 'UTC dates', 'Duration', 'Base (lb)', 'Flown (lb)', 'Starting (lb)', 'Credited (lb)', 'Cargo target',
      'Deliveries', 'Contributors', 'Bonuses'], data.campaigns.map(c => [
        `<button type="button" class="btn ghost small" data-campaign-read data-history-id="${c.id}">${esc(c.title)}</button>`,
        `${cargoDate(c.starts)} – ${cargoDate(c.ends - 1)}`, `${Number(c.days.toFixed(2))} days`,fmt(c.target_lbs),
        campaignAmount(c.flown_lbs),fmt(c.baseline_lbs),campaignAmount(c.cargo_lbs),campaignAmount(c.pct, '%'),campaignAmount(c.flights),campaignAmount(c.pilots),campaignMoney(c.bonuses)
      ]), 'Historical campaign comparison') + campaignPager(page, data.more);
    body.querySelectorAll('[data-page]').forEach(button => button.onclick = () => fillCampaignHistory(panel, current, Number(button.dataset.page)));
    body.querySelectorAll('[data-history-id]').forEach(button => button.onclick = () => {
      const host = panel.querySelector('[data-history-report]');
      const report = document.createElement('section');
      report.innerHTML = '<div class="campaign-report"></div>';
      report.dataset.campaignAnalytics = button.dataset.historyId;
      host.replaceChildren(report);
      fillCampaignAnalytics(report,current);
    });
  } catch (e) {
    if (current() && panel.isConnected) body.innerHTML = `<p role="alert">${esc(e.message)}</p>`;
  }
}

async function staffCargoCampaigns(root = $('#staffBody')) {
  const pilot = S.me?.id;
  const current = () => root.isConnected && S.me?.id === pilot && (S.me?.staff_observer || hasRoleGrant('cargo.campaigns.manage'));
  const canManage = hasRoleGrant('cargo.campaigns.manage');
  root.innerHTML = '<p role="status">Loading cargo campaigns…</p>';
  try {
    const data = await api('/api/staff/cargo-campaigns');
    if (!current()) return;
    root.innerHTML = `<h2>Cargo campaigns</h2>
      ${canManage ? `<details class="cargo-create"><summary>Create a campaign</summary>${campaignForm(data.catalog)}</details>` : ''}
      <details class="cargo-create" data-campaign-history><summary>Historical comparison</summary><div class="campaign-report"></div><div data-history-report></div></details>
      <div class="cargo-campaign-grid campaign-staff-grid">${cargoCampaignCards(data.campaigns,true,data.catalog,canManage)}</div>
      ${data.campaigns.length ? '' : '<p class="notice">No campaigns yet.</p>'}`;
    bindArtworkEditor(root);
    root.querySelectorAll('details[data-campaign-analytics], details[data-campaign-history]').forEach(panel => panel.ontoggle = () => {
      if (!panel.open) return;
      if (panel.hasAttribute('data-campaign-history')) fillCampaignHistory(panel, current);
      else {
        if (staffPageRoute(location.hash.slice(1)) === 'campaigns') history.replaceState(null, '', '#staff/campaigns?report=' + encodeURIComponent(panel.dataset.campaignAnalytics));
        fillCampaignAnalytics(panel, current);
      }
    });
    const report = new URLSearchParams(location.hash.split('?')[1]).get('report');
    if (report) {
      const selected = [...root.querySelectorAll('details[data-campaign-analytics]')].find(panel => panel.dataset.campaignAnalytics === report);
      if (selected) selected.open = true;
    }
    root.querySelectorAll('[data-campaign-form]').forEach(form => {
      form.addEventListener('click', event => {
        const add = event.target.closest('[data-campaign-add]');
        const remove = event.target.closest('[data-campaign-remove]');
        if (remove) {
          remove.closest('[data-campaign-row]').remove();
          return;
        }
        if (!add) return;
        const kind = add.dataset.campaignAdd;
        const target = form.querySelector(`[data-campaign-rows="${kind}"]`);
        const limit = kind === 'tier' ? data.catalog.max_tiers : 40;
        if (target.childElementCount >= limit) {
          form.querySelector('[data-campaign-status]').textContent = `This section supports up to ${limit} objectives.`;
          return;
        }
        target.insertAdjacentHTML('beforeend', campaignRepeatRow(kind));
        target.lastElementChild.querySelector('input').focus();
      });
      form.onsubmit = async event => {
        event.preventDefault();
        const id = form.dataset.campaignForm;
        const submit = form.querySelector('[type="submit"]');
        const status = form.querySelector('[data-campaign-status]');
        submit.disabled = true;
        try {
          await api('/api/staff/cargo-campaigns' + (id ? '/' + id : ''), {method:'POST',body:campaignFormData(form)});
          if (current()) {
            toast('Draft saved. Review its eligibility, objectives and rewards before publishing.');
            staffCargoCampaigns(root);
          }
        } catch (e) {
          if (current()) {
            status.textContent = e.message;
            submit.disabled = false;
          }
        }
      };
    });
    root.querySelectorAll('[data-campaign-action]').forEach(button => button.onclick = async () => {
      const action = button.dataset.campaignAction, id = button.dataset.campaignId;
      const campaign = data.campaigns.find(c => String(c.id) === id);
      const launch = root.querySelector(`[data-launch-date="${id}"]`)?.value;
      if (action === 'publish' || action === 'schedule') {
        const max = (campaign.reward_cash || 0) + (campaign.tiers || []).reduce((total,t) => total + t.reward_cash,0);
        const date = action === 'schedule' ? `Schedule publication on ${launch || campaignDateInput(campaign.starts)} UTC` : 'Publish now';
        if (!confirm(`${date} for ${campaign.title}? The saved qualification rules, UTC dates, objectives and rewards become fixed on publication. Maximum cash per eligible pilot: ${campaignMoney(max)}.`)) return;
      }
      if (action === 'archive' && !confirm(campaign.state === 'draft' ? 'Discard this draft?' : 'Close this campaign and settle earned rewards?')) return;
      button.disabled = true;
      try {
        await api(`/api/staff/cargo-campaigns/${id}`, {method:'POST',body:{action,launch_date:launch}});
        if (current()) staffCargoCampaigns(root);
      } catch (e) {
        if (current()) { toast(e.message); button.disabled = false; }
      }
    });
  } catch (e) {
    if (current()) root.innerHTML = `<p role="alert">${esc(e.message)}</p>`;
  }
}
