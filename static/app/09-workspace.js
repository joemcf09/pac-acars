/* Staff workspace navigation. Entries are ordered within their group. */
const STAFF_GROUPS = {
  company: "Company",
  personnel: "Personnel",
  operations: "Flight Operations",
  cargo: "Cargo & Commercial",
  fleet: "Fleet & Maintenance",
  finance: "Finance",
  admin: "Administration"
};

function hasGeneralStaff() { return !!(S.me?.staff || S.me?.staff_observer); }
function hasOttoStaff() { return !!S.me?.staff_ceo || hasRoleGrant("operations.otto.view"); }
function hasStaffManagement() {
  return canOpenPilotRecord() || hasOttoStaff() || hasRoleGrant("operations.airspace.view") || financeSections().length > 0 ||
    (S.staffAcmiAvailable === true && hasRoleGrant("company.acmi.view")) ||
    ["liveries", "creative", "commercial", "fleet", "operations", "academy", "hoppie_comms"].some(hasCap) ||
    hasRoleGrant("cargo.demand.manage");
}
let staffAcmiCheck;
function checkStaffAcmiAvailability() {
  if (!hasGeneralStaff() && !hasRoleGrant("company.acmi.view")) return Promise.resolve(false);
  const id = S.me.id;
  if (staffAcmiCheck?.id === id) return staffAcmiCheck.promise;
  const check = {id, promise: staffAcmiAvailable().finally(() => {
    if (staffAcmiCheck === check) staffAcmiCheck = null;
  })};
  staffAcmiCheck = check;
  return check.promise;
}

function staffPageRoute(route) {
  return /^staff\/([a-z][a-zA-Z0-9-]*)(?:\?.*)?$/.exec(route)?.[1];
}

function staffWorkspaceEntries() {
  const hasGrant = key => () => hasGeneralStaff() || hasRoleGrant(key);
  const roles = () => hasGeneralStaff() && !!(S.me?.staff_ceo || S.me?.staff_observer);
  const general = (id, group, label, render, overview = false, visible = hasGeneralStaff) =>
    ({id, group, label, render, visible, overview});
  const link = (id, group, label, target, cap, scopedOnly = false) => ({
    id, group, label, target, visible: () => hasCap(cap) && (!scopedOnly || !hasGeneralStaff())
  });
  return [
    general("ceo", "company", "CEO desk", staffCeo, false, roles),
    general("roles", "company", "Roles & Permissions", staffRoles, false, roles),
    general("complaints", "company", "Complaints", staffComplaints, false, hasGrant("company.complaints.manage")),
    general("news", "company", "News & Announcements", staffNews, false, hasGrant("media.notices.manage")),
    link("creative", "company", "Media & Communications", "creative", "creative", true),
    general("roster", "personnel", "Pilot Roster", staffRoster, false, canOpenPilotRecord),
    general("applications", "personnel", "Applications", staffApps, true),
    general("reviews", "personnel", "PIREP Review", staffReviews, true),
    general("support", "personnel", "Pilot Support View", staffPilotSupport, true),
    general("transfers", "personnel", "Transfer Hours", staffTransfers),
    general("activity", "personnel", "Activity", staffActivity),
    general("engagement", "personnel", "Engagement", staffEngagement),
    link("academy", "personnel", "Academy Desk", "academy", "academy"),
    general("airspace", "operations", "Airspace Management", staffAirspace, false,
      () => hasGeneralStaff() || S.me?.staff_ceo || hasRoleGrant("operations.airspace.view")),
    general("flightops", "operations", "Flight Support", staffFlightOps, true),
    general("networkdashboard", "operations", "Network Dashboard", staffNetworkDashboard),
    general("schedules", "operations", "Scheduled Operations Center", staffSchedules, false,
      () => hasGeneralStaff() || S.me?.staff_ceo || hasRoleGrant("schedules.flights.view")),
    general("hoppie", "operations", "Communications Center", staffHoppieCenter, false,
      () => hasGeneralStaff() || hasCap("hoppie_comms")),
    general("exceptions", "operations", "Exceptions", staffOpsExceptions, false, hasGrant("operations.exceptions.manage")),
    general("events", "operations", "Events", staffEvents, true, hasGrant("operations.events.manage")),
    general("relief", "operations", "Relief Missions", staffRelief, false, hasGrant("cargo.relief.manage")),
    general("programmes", "operations", S.scheduledMode === "soc" ? "Tours" : "Tours & Rotations", staffProgrammes,
      false, () => hasGeneralStaff() || !!S.me?.staff_ceo),
    general("otto", "operations", "Otto Cargo Flights", staffOtto, false,
      () => hasGeneralStaff() || hasOttoStaff()),
    general("autoferry", "operations", "Automated Operations", staffAutomatedOperations),
    link("operations", "operations", "Ops Desk", "operations", "operations", true),
    general("cargostock", "cargo", "Cargo Demand Management", staffCargoStock, false,
      () => hasGeneralStaff() || S.me?.staff_ceo || hasRoleGrant("cargo.demand.manage")),
    general("campaigns", "cargo", "Cargo Campaigns", staffCargoCampaigns, false, hasGrant("cargo.campaigns.manage")),
    general("acmi", "cargo", "ACMI Contracts", staffAcmi, false, () => S.staffAcmiAvailable === true),
    link("commercial", "cargo", "Commercial Desk", "commercial", "commercial", true),
    general("types", "fleet", "Fleet Types", staffTypes, false,
      () => hasGeneralStaff() || hasRoleGrant("fleet.types.manage")),
    general("airframes", "fleet", "Airframes", staffAirframes, false,
      () => hasGeneralStaff() || hasRoleGrant("fleet.airframes.manage")),
    general("mx", "fleet", "Maintenance", staffMx, false,
      () => hasGeneralStaff() || hasRoleGrant("fleet.maintenance.manage")),
    general("mx-control", "fleet", "Maintenance Control", staffMaintenanceControl, false, () => canMaintain("view")),
    general("mx-planning", "fleet", "Maintenance Planning", staffMaintenancePlanning, false, () => canMaintain("view")),
    general("mx-config", "fleet", "Maintenance Configuration", staffMaintenanceConfiguration, false,
      () => canMaintain("program") || canMaintain("registry")),
    general("recs", "fleet", "Recommendations", () => fleetRecs($("#staffBody")), false, canRecommendAircraft),
    general("market", "fleet", "Fleet Market", staffMarket, false, roles),
    link("liverylib", "fleet", "Livery Library", "liverylib", "liveries"),
    general("finance", "finance", "Finance", staffFinance, false, () => financeSections().length > 0),
    general("fuel", "finance", "Fuel Economy", staffFuel),
    general("shopadmin", "finance", "Shop Management", staffShop),
    general("site", "admin", "Site & Rules", staffSite, true, () => hasGeneralStaff() || !!S.me?.staff_ceo),
    general("planning-api", "admin", "Planning API", staffPlanningApi, false, () => !!(S.me?.staff || S.me?.staff_ceo)),
    general("backups", "admin", "Backups", staffBackups, false, () => !!(S.me?.staff || S.me?.staff_ceo)),
    general("features", "admin", "Feature Management", staffFeatureManagement, false, () => !!(S.me?.staff || S.me?.staff_ceo)),
    general("reports", "admin", "Problem Reports", staffProblemReports),
    general("health", "admin", "Operations Health", staffOperationsHealth),
    general("usage", "admin", "Usage", staffUsage)
  ];
}

function staffPreference(key, value) {
  const id = S.me?.id;
  if (!id) return null;
  const storageKey = "pac-staff-" + id + "-" + key;
  try {
    if (value === undefined) return localStorage.getItem(storageKey);
    localStorage.setItem(storageKey, value);
  } catch (_) { /* Navigation stays usable when storage is disabled. */ }
  return null;
}

function staffLocation(id) { return "#staff/" + id; }
let staffNavigationVisit = 0;
let staffOverview;
const staffMobileNavigation = matchMedia("(max-width: 840px)");

function syncStaffNavigation(layout, mobileOpen = false) {
  const mobile = staffMobileNavigation.matches;
  const nav = layout.querySelector("#staffNav");
  const toggle = layout.querySelector(".staff-menu-toggle");
  const open = mobile ? mobileOpen : layout.dataset.desktopCompact !== "true";
  if (!open && nav.contains(document.activeElement)) toggle.focus({preventScroll: true});
  layout.dataset.mobile = String(mobile);
  layout.dataset.compact = String(mobile || !open);
  toggle.setAttribute("aria-expanded", String(open));
  nav.hidden = !open;
}

staffMobileNavigation.addEventListener("change", () => {
  const layout = $("#staffRoot .staff-workspace");
  if (layout) syncStaffNavigation(layout);
});

async function loadStaff(requested = staffPageRoute(location.hash.slice(1)), refresh = true, focus = false) {
  const visit = ++staffNavigationVisit;
  const current = currentView("staff");
  const active = () => current() && visit === staffNavigationVisit;
  const host = $("#staffRoot");
  const id = S.me?.id;
  if (refresh) staffOverview = null;
  try {
    if (refresh || S.staffAcmiAvailable === undefined) {
      const available = await checkStaffAcmiAvailability();
      if (!active() || S.me?.id !== id) return;
      S.staffAcmiAvailable = available;
    }
    if (requested === "acmiSettings") {
      requested = "features";
      history.replaceState(null, "", "#staff/features?section=acmi");
    }
    const entries = staffWorkspaceEntries().filter(entry => entry.visible());
    const record = requested === "pilot-record" && canOpenPilotRecord()
      ? {id: "pilot-record", group: "personnel", label: "Pilot Record", render: staffPilotRecord} : null;
    const selected = record || entries.find(p => !p.target && p.id === (requested || staffPreference("page"))) ||
      entries.find(p => p.id === "reviews") ||
      entries.find(p => !hasGeneralStaff() && p.id === "acmi") || entries.find(p => !p.target);
    renderStaffWorkspace(host, entries, selected, focus);
    watchStaffPilotLinks($("#staffBody"));
    if (refresh || staffNotificationSnapshot?.identity !== staffNotificationIdentity()) refreshStaffNotifications(refresh);
    if (!selected) return;
    if (selected.overview && hasGeneralStaff()) {
      const body = $("#staffBody");
      body.innerHTML = '<p role="status" class="muted">Loading ' + esc(selected.label) + '…</p>';
      const pending = staffOverview ||= api("/api/staff/overview");
      let overview;
      try { overview = await pending; }
      catch (error) {
        if (staffOverview === pending) staffOverview = null;
        throw error;
      }
      if (!active() || S.me?.id !== id) return;
      S.staff = overview;
    }
    await selected.render();
    if (!active()) return;
    restorePersonnelOrigin();
    staffObserverControls();
  } catch (e) {
    if (active()) ($("#staffBody") || host).innerHTML = '<p class="notice" role="alert">' + esc(e.message) + '</p>';
  }
}

async function switchStaffTab(next, focus = true) {
  if (!staffRecordCanLeave(location.hash)) {
    history.replaceState(null, "", staffRecordHash);
    return;
  }
  const onStaff = !$("#view-staff").hidden;
  if (!onStaff) { show("staff/" + next); return; }
  const visit = ++staffNavigationVisit;
  if (S.me?.staff_observer && !S.me?.staff) {
    try {
      const {pilot} = await api("/api/auth/me");
      if (visit !== staffNavigationVisit || $("#view-staff").hidden) return;
      S.me = S.authPilot = pilot;
      applyAuth();
      if (!hasStaffManagement()) { show("home"); return; }
    } catch (e) { toast(e.message); return; }
  }
  loadStaff(next, false, focus);
}

let staffNotificationSnapshot;
let staffNotificationRequest;

function staffNotificationIdentity() {
  const p = S.me;
  return p && JSON.stringify([p.id, p.staff, p.staff_observer, p.staff_ceo, p.staff_grants]);
}

async function refreshStaffNotifications(afterChange = false) {
  const identity = staffNotificationIdentity();
  if (!identity || $("#view-staff").hidden) return;
  if (staffNotificationRequest?.identity === identity) {
    staffNotificationRequest.again ||= afterChange;
    return;
  }
  const request = {identity, again: false};
  staffNotificationRequest = request;
  const active = () => staffNotificationRequest === request && staffNotificationIdentity() === identity && !$("#view-staff").hidden;
  try {
    const {counts} = await api("/api/staff/notifications");
    if (active() && !request.again) staffNotificationSnapshot = {identity, counts};
  } catch (_) {
    if (active()) staffNotificationSnapshot = undefined;
  } finally {
    if (active()) renderStaffBadges();
    if (staffNotificationRequest === request) {
      staffNotificationRequest = undefined;
      if (request.again && staffNotificationIdentity() === identity) refreshStaffNotifications();
    }
  }
}

function staffBadgeMarkup(key) {
  return `<span class="staff-nav-count" aria-hidden="true" hidden></span><span id="staff-count-${key}" hidden></span>`;
}

function renderStaffBadges() {
  const layout = $("#staffRoot .staff-workspace");
  if (!layout) return;
  const counts = staffNotificationSnapshot?.identity === staffNotificationIdentity() ? staffNotificationSnapshot?.counts || {} : {};
  const showCount = (control, count, description) => {
    const badge = control.querySelector(":scope > .staff-nav-count");
    const detail = badge.nextElementSibling;
    badge.hidden = !count;
    badge.textContent = count > 99 ? "99+" : String(count);
    if (count) {
      detail.textContent = badge.title = `${description} · ${count.toLocaleString()}`;
      control.setAttribute("aria-describedby", detail.id);
    } else {
      detail.textContent = badge.title = "";
      control.removeAttribute("aria-describedby");
    }
  };
  let total = 0;
  for (const group of layout.querySelectorAll(".staff-nav-group")) {
    let subtotal = 0;
    for (const link of group.querySelectorAll("[data-st]")) {
      const entry = counts[link.dataset.st];
      const count = entry?.count || 0;
      showCount(link, count, entry?.description || "");
      subtotal += count;
    }
    showCount(group.querySelector("[data-staff-group]"), subtotal, "outstanding actions");
    total += subtotal;
  }
  showCount(layout.querySelector(".staff-menu-toggle"), total, "outstanding actions");
}


function renderStaffWorkspace(host, entries, selected, focus) {
  staffObserverWatch?.disconnect();
  closeStaffHoppie();
  S.staffTab = selected?.id || null;
  const knownRoute = staffPageRoute(location.hash.slice(1));
  if (selected) {
    if (selected.id !== "pilot-record") staffPreference("page", selected.id);
    if (knownRoute !== selected.id) history.replaceState(null, "", staffLocation(selected.id));
  }
  const staffGroupsOpen = new Set((staffPreference("groups") || "").split(",").filter(id => Object.hasOwn(STAFF_GROUPS, id)));
  if (selected?.group) staffGroupsOpen.add(selected.group);
  const observer = S.me?.staff_observer && !S.me?.staff;
  const observerNote = observer
    ? '<p class="muted staff-access-note">Staff Observer — Read-only access' +
      (S.me.staff_caps?.length ? '. Actions from your assigned management roles remain available.' : '') + '</p>' : '';
  const groups = Object.entries(STAFF_GROUPS).map(([id, label]) => {
    const pages = entries.filter(entry => entry.group === id);
    if (!pages.length) return "";
    const expanded = staffGroupsOpen.has(id);
    return `<section class="staff-nav-group ${selected?.group === id ? "current" : ""}">
      <h2><button type="button" data-sg="${esc(label)}" data-staff-group="${id}" aria-controls="staff-group-${id}"
        aria-expanded="${expanded}"><span class="staff-nav-label">${esc(label)}</span>
        ${staffBadgeMarkup("group-" + id)}<span class="staff-nav-chevron" aria-hidden="true">⌄</span></button></h2>
      <ul id="staff-group-${id}" ${expanded ? "" : "hidden"}>${pages.map(p => `<li>
        <a href="${p.target ? "#" + p.target : staffLocation(p.id)}" data-st="${p.id}"
          ${p.id === selected?.id ? 'aria-current="page"' : ""}><span class="staff-nav-label">${esc(p.label)}</span>
          ${staffBadgeMarkup(p.id)}</a></li>`).join("")}</ul>
    </section>`;
  }).join("");
  host.innerHTML = `<div class="staff-workspace" data-staff-section="${esc(selected?.group)}" data-desktop-compact="${staffPreference("compact") === "true"}">
    <div class="staff-toolbar">
      <div class="staff-navigation-column">
      <button class="btn ghost small staff-menu-toggle" type="button" aria-controls="staffNav">Staff navigation
        ${staffBadgeMarkup("workspace")}<span class="staff-nav-chevron" aria-hidden="true">⌄</span></button>
      <nav id="staffNav" class="staff-sidebar" aria-label="Staff workspace">${groups}</nav></div>
      ${selected ? `<nav class="staff-breadcrumb" aria-label="Breadcrumb">
      <ol><li><a href="#staff">Staff</a></li><li>${esc(STAFF_GROUPS[selected.group])}</li>
        <li aria-current="page">${esc(selected.label)}</li></ol></nav>` : ""}
    </div>
    <div class="staff-main">
      <div class="staff-heading"><h1 tabindex="-1">Staff</h1>${observerNote}</div>
      <div id="staffBody">${selected ? "" : '<p class="muted">Choose a management page from Staff navigation.</p>'}</div>
    </div>
  </div>`;
  const layout = host.firstElementChild;
  const toggle = layout.querySelector(".staff-menu-toggle");
  const navigation = layout.querySelector("#staffNav");
  syncStaffNavigation(layout);
  toggle.onclick = () => {
    const open = toggle.getAttribute("aria-expanded") !== "true";
    if (!staffMobileNavigation.matches) {
      layout.dataset.desktopCompact = String(!open);
      staffPreference("compact", String(!open));
    }
    syncStaffNavigation(layout, open);
  };
  const dismissCompactNavigation = event => {
    if (staffMobileNavigation.matches && !navigation.hidden && !navigation.contains(event.target) &&
        !toggle.contains(event.target)) syncStaffNavigation(layout);
  };
  layout.addEventListener("focusin", dismissCompactNavigation);
  layout.addEventListener("pointerdown", dismissCompactNavigation);
  navigation.addEventListener("click", event => {
    const destination = event.target.closest("a[data-st]");
    if (!destination || !staffMobileNavigation.matches || event.defaultPrevented ||
        event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    syncStaffNavigation(layout);
    if (destination.hash === location.hash) {
      layout.querySelector(".staff-heading h1").focus({preventScroll: true});
    }
  });
  layout.onkeydown = event => {
    if (event.key === "Escape" && staffMobileNavigation.matches && !navigation.hidden) {
      syncStaffNavigation(layout);
      toggle.focus({preventScroll:true});
    }
  };
  layout.querySelectorAll("[data-staff-group]").forEach(button => {
    button.onclick = () => {
      const open = button.getAttribute("aria-expanded") !== "true";
      const group = button.dataset.staffGroup;
      button.setAttribute("aria-expanded", String(open));
      document.getElementById(button.getAttribute("aria-controls")).hidden = !open;
      if (open) staffGroupsOpen.add(group);
      else staffGroupsOpen.delete(group);
      staffPreference("groups", [...staffGroupsOpen].join(","));
    };
  });
  renderStaffBadges();
  if (observer) {
    staffObserverWatch = new MutationObserver(staffObserverControls);
    staffObserverWatch.observe($("#staffBody"), {childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"]});
  }
  if (focus) {
    host.querySelector(".staff-heading h1").focus({preventScroll: true});
    scrollTo({top: 0});
  }
}
