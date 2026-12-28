// Jersey homes: map of rental homes on the primary school catchment map.
// Data: data/homes.json (updated by the weekly search), data/user.json (shared notes and stars),
// data/catchments.txt (catchment outlines, delta-encoded lng/lat x 1e4).
{
const REPO = "ro2778/jersey-app";
const APP_V = (() => { try { return new URL(document.currentScript.src).searchParams.get("v"); } catch (e) { return null; } })();
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const col = {"Preferred":"#2f8f5b","Check":"#d39a2c","Weaker (town)":"#8b93a3"};
const PREF = new Set(["La Moye","St Lawrence","St Peter","St Mary","Trinity","St Martin","St John","Grouville","Les Landes","Mont Nicolle","d'Auvergne"]);
const CHECK = new Set(["St Clement","St Saviour","Grands Vaux","Bel Royal"]);
const defGrp = s => PREF.has(s) ? "Preferred" : CHECK.has(s) ? "Check" : "Weaker (town)";
const key = s => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\(.*?\)/g, "").replace(/'s\b/g, "").toLowerCase().replace(/[^a-z]/g, "");
const store = {
  get(k, d) { try { const v = localStorage.getItem("jh-" + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("jh-" + k, JSON.stringify(v)); } catch (e) {} }
};

let facts = {};
let homes = [], sales = [], shared = {stars:{}, schools:{}}, local = store.get("local", {stars:{}, schools:{}});
const polys = {}, marks = {};
// merged view: local edits win when newer
const schoolDoc = k => { const a = shared.schools[k], b = local.schools[k]; if (!a) return b; if (!b) return a; return String(b.updated || "") >= String(a.updated || "") ? b : a; };
const starred = id => { const l = local.stars[id]; return l !== undefined ? !!l : !!shared.stars[id]; };
const grp = name => { const d = schoolDoc(key(name)); return d && col[d.group] ? d.group : defGrp(name); };
const homeCat = h => polys[key(h.school)] ? grp(polys[key(h.school)].name) : (h.cat || "Weaker (town)");

const today = new Date(); today.setHours(0, 0, 0, 0);
const parseD = d => { const [y, m, dd] = String(d).split("-").map(Number); return new Date(y, m - 1, dd); };
const daysAgo = d => d ? Math.round((today - parseD(d)) / 864e5) : 1e9;
const fmtDate = d => { if (!d) return ""; const x = parseD(d); return x.toLocaleDateString("en-GB", {day:"numeric", month:"short", year: x.getFullYear() !== today.getFullYear() ? "numeric" : undefined}); };
const localDate = () => { const d = new Date(); return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); };
const niceNote = s => String(s || "").replace(/\b(\d{4}-\d{2}-\d{2})\b/g, (m, d) => fmtDate(d));
const money = n => "£" + Number(n || 0).toLocaleString("en-GB");
const advert = id => "https://places.je/properties/" + encodeURIComponent(String(id).replace(/\D/g, ""));

// ---- map
const map = L.map("map", {zoomSnap: 0.25}).setView([49.213, -2.13], 11.5);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {maxZoom: 19, attribution: "© OpenStreetMap contributors"}).addTo(map);
map.createPane("homes"); map.getPane("homes").style.zIndex = 650;
const dotR = L.canvas({pane: "homes", tolerance: 14});
map.createPane("schools"); map.getPane("schools").style.zIndex = 660; // above the homes canvas so school icons get their taps
const shade = L.layerGroup().addTo(map), schoolsL = L.layerGroup().addTo(map), dots = L.layerGroup().addTo(map);
L.marker([49.1858, -2.1092], {icon: L.divIcon({className: "hosp", html: "H", iconSize: [22, 22]}), keyboard: false}).addTo(map).bindTooltip("General Hospital (approx.)");

function drawCatchments(enc) {
  const all = L.latLngBounds([]);
  for (const line of enc.trim().split("\n")) {
    const [name, , rest] = line.split("|");
    const rings = rest.split(";").map(r => { const v = r.split(",").map(Number); let x = 0, y = 0; const pts = []; for (let i = 0; i < v.length; i += 2) { x += v[i]; y += v[i + 1]; pts.push([y / 1e4, x / 1e4]); } return pts; }).filter(p => p.length > 3);
    const poly = L.polygon(rings, {color: "#ffffff", weight: 1.5, fillOpacity: 0.3, interactive: false}).addTo(shade);
    polys[key(name)] = {poly, name};
    all.extend(poly.getBounds());
  }
  map.fitBounds(all, {padding: [10, 10]});
}
// Taps near a home dot open it (fat-finger friendly). Schools are drawn as icons; tapping one shows its details.
map.on("click", e => {
  const p = map.latLngToContainerPoint(e.latlng);
  let best = null, bd = 36;
  for (const m of Object.values(marks)) { const d = p.distanceTo(map.latLngToContainerPoint(m.getLatLng())); if (d < bd) { bd = d; best = m; } }
  if (best) best.openPopup();
});
const schoolSvg = c => `<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M12 2 2 8v2h20V8z" fill="${c}"/><rect x="4" y="10" width="16" height="10" fill="${c}"/><rect x="10" y="14" width="4" height="6" fill="#fff"/><rect x="2" y="20" width="20" height="2" fill="${c}"/></svg>`;
function schoolPopup(name) {
  const k = key(name), f = facts[k] || {}, s = schoolDoc(k);
  const div = document.createElement("div"); div.className = "pop";
  const site = /^https:\/\//.test(f.url || "") ? `<a href="${esc(f.url)}" target="_blank" rel="noopener">School website ↗</a>` : "";
  div.innerHTML = `<h3>${esc(name)} School</h3><p>${esc(grp(name) === "Weaker (town)" ? "Town" : grp(name))} · Jersey Premium ${f.jp ?? "–"}% · multilingual ${f.mll5 ?? "–"}%</p>${f.ks2 ? `<p>KS2 combined: ${esc(f.ks2)}</p>` : ""}${f.secondary ? `<p>Catchment secondary: ${esc(f.secondary)}</p>` : ""}${s && s.notes ? `<p><i>Notes:</i> ${esc(String(s.notes).slice(0, 120))}${String(s.notes).length > 120 ? "…" : ""}</p>` : ""}<p>${site}</p><button type="button" class="go" style="border:0">School notes ›</button>`;
  div.querySelector("button").addEventListener("click", () => { map.closePopup(); pickSchool(name, true); });
  return div;
}
const zoomClass = () => map.getContainer().classList.toggle("far", map.getZoom() < 13);
map.on("zoomend", zoomClass);
function drawSchools() {
  zoomClass();
  schoolsL.clearLayers();
  for (const {name} of Object.values(polys)) {
    const f = facts[key(name)]; if (!f || f.lat == null) continue;
    const icon = L.divIcon({className: "sch" + (grp(name) === "Weaker (town)" ? " town" : ""), html: `<span class="ic">${schoolSvg(col[grp(name)])}</span><span class="sn">${esc(name)}</span>`, iconSize: [28, 28], iconAnchor: [14, 14]});
    L.marker([f.lat, f.lng], {icon, pane: "schools", title: name + " School", riseOnHover: true}).addTo(schoolsL).bindPopup(() => schoolPopup(name), {maxWidth: 270});
  }
}
function restyle() {
  drawSchools(); for (const {poly, name} of Object.values(polys)) { const g = grp(name); poly.setStyle({fillColor: col[g], fillOpacity: $("lShade").checked ? (g === "Weaker (town)" ? 0.22 : 0.32) : 0, opacity: $("lShade").checked ? 1 : 0.5}); } }

function priceLine(h) {
  const ph = Array.isArray(h.priceHistory) ? h.priceHistory : [];
  if (ph.length < 2) return "";
  const first = ph[0][1], drops = ph.length - 1;
  return `<p>Asking ${money(h.rent)}, first listed at ${money(first)} (${drops} change${drops > 1 ? "s" : ""}: ${ph.map(x => money(x[1])).join(" → ")})</p>`;
}
// Saved copy of the advert (description and photos), kept in the repo so it survives after Places removes the listing.
const savedCache = {};
async function loadSaved(h, pop) {
  if (!h.saved || h.saved === "unavailable") return;
  const sid = h.savedId || h.id;
  const el = pop.getElement() && pop.getElement().querySelector(`[data-saved="${CSS.escape(String(sid))}"]`);
  if (!el) return;
  try {
    const d = savedCache[sid] || (savedCache[sid] = await fetch("data/details/" + encodeURIComponent(sid) + ".json").then(r => r.ok ? r.json() : null));
    if (!d) return;
    const imgs = (d.photos || []).filter(p => /^photos\/\d+\/\d+\.jpg$/.test(p));
    el.innerHTML = (imgs.length ? `<div class="gal">${imgs.map(p => `<img src="${p}" alt="" loading="lazy">`).join("")}</div>` : "") +
      (d.description ? `<details><summary>Saved description</summary><p class="desc"></p></details>` : "");
    const pd = el.querySelector(".desc"); if (pd) { pd.textContent = d.description; pd.parentElement.addEventListener("toggle", () => fitPopup(pop)); }
    fitPopup(pop);
  } catch (e) {}
}
const daysTxt = h => h.daysOnMarket == null || h.status === "off the market?" ? "" : h.daysOnMarket + (h.daysOnMarket === 1 ? " day" : " days");
// Keep a home's popup no taller than the map: anything longer scrolls inside it.
// The map is then moved just enough to show all of it (done here because Leaflet's own version gives up when the popup changes mid-move).
const popMax = () => Math.max(160, map.getSize().y - 80);
let fitT = 0;
function fitPopup(p) {
  p.options.maxHeight = popMax(); p.update();
  clearTimeout(fitT);
  fitT = setTimeout(() => {
    const el = p.getElement(); if (!p.isOpen() || !el) return;
    map.stop();
    const b = el.getBoundingClientRect(), m = map.getContainer().getBoundingClientRect(), left = m.width > 450 ? 50 : 10;
    const dx = b.left < m.left + left ? b.left - m.left - left : b.right > m.right - 10 ? b.right - m.right + 10 : 0;
    const dy = b.top < m.top + 10 ? b.top - m.top - 10 : b.bottom > m.bottom - 10 ? b.bottom - m.bottom + 10 : 0;
    if (dx || dy) map.panBy([dx, dy], {duration: .2});
  }, 60);
}
function advertsBlock(h) {
  const ads = h.ads || [h];
  const st = a => a.status === "available" ? "available" : a.status;
  let out = "";
  if (ads.length > 1) {
    out += `<p><b>Advertised ${ads.length} times:</b></p><ul class="ads">` + ads.slice().sort((a, b) => String(a.listed).localeCompare(String(b.listed))).map(a =>
      `<li><a href="${advert(a.id)}" target="_blank" rel="noopener">${esc(a.agent || "Advert")} ↗</a> · ${money(a.rent)} · ${esc(st(a))}${a.statusNote && a.status !== "available" ? " <i>(" + esc(niceNote(a.statusNote)) + ")</i>" : ""} · listed ${esc(fmtDate(a.listed))}</li>`).join("") + "</ul>";
    if (ads.some(a => a.linkNote)) out += `<p><i>${esc(ads.find(a => a.linkNote).linkNote)}</i></p>`;
  } else if (h.agent) out += `<p>Agent: ${esc(h.agent)}</p>`;
  const sale = (ads.find(a => a.forSale) || {}).forSale;
  if (sale && sale.length) out += `<p>Also for sale: ${sale.map(x => `<a href="${advert(x.id)}" target="_blank" rel="noopener">${money(x.price)}${x.agent ? " (" + esc(x.agent) + ")" : ""} ↗</a>`).join(", ")}. Ask how long a let they'd offer.</p>`;
  return out;
}
function popup(h) {
  const s = schoolDoc(key(h.school));
  return `<div class="pop"><h3>${esc(h.name)}</h3><div class="r">${money(h.rent)} pcm</div>
  <p>${esc(h.beds)} bed ${esc(String(h.type || "").toLowerCase())} · parking ${esc(h.parking)}</p>
  <p><b>${esc(h.school)}</b> catchment${h.mapped ? "" : " (best guess)"} · ${esc(homeCat(h))}</p>
  ${h.est ? `<p><b style="color:#d39a2c">Check location:</b> <i>the agent hid the address. ${esc(h.estNote || "")}${h.est === "rough" ? " The catchment is a guess too." : " Catchment worked out from this guessed spot, so check it."}</i></p>` : h.approx ? "<p><i>Approximate location: the agent gave only a postcode, so the dot is at the middle of the postcode.</i></p>" : ""}
  ${priceLine(h)}
  ${h.note ? `<p>${esc(h.note)}</p>` : ""}
  ${(f => f ? `<p>${esc(h.school)} school: Jersey Premium ${f.jp}% · multilingual ${f.mll5}%${f.ks2 ? " · KS2 " + esc(f.ks2) : ""}${f.secondary ? " · then " + esc(f.secondary) : ""}</p>` : "")(facts[key(h.school)])}
  ${s && s.notes ? `<p><i>School notes:</i> ${esc(String(s.notes).slice(0, 140))}${String(s.notes).length > 140 ? "…" : ""}</p>` : ""}
  <p style="opacity:.75">Listed ${esc(fmtDate(h.listed))}${h.status && h.status !== "available" ? " · <b>" + esc(h.status) + "</b>" : ""}</p>
  ${h.statusNote ? `<p><i>${esc(niceNote(h.statusNote))}</i></p>` : ""}
  ${gone(h) && daysTxt(h) ? `<p>On the market for <b>${esc(daysTxt(h))}</b></p>` : ""}
  ${advertsBlock(h)}
  <div class="saved" data-saved="${esc(h.savedId || h.id)}"></div>
  <a class="go" href="${advert(h.id)}" target="_blank" rel="noopener">Open advert on Places ↗</a></div>`;
}
const gone = h => h.status && h.status !== "available";
// ---- houses for sale that have been hard to sell: the owners might let them (data/forsale.json)
const SALE = "#7b3fe4";
const r50 = n => Math.round(n / 50) * 50;
const saleRent = h => r50(h.price * 0.045 / 12);           // recommended: about 4.5% of the asking price a year
const saleRange = h => [r50(h.price * 0.04 / 12), r50(h.price * 0.05 / 12)];
const marketDays = h => h.listed ? Math.max(0, daysAgo(h.listed)) : null;
const oldAd = h => (marketDays(h) || 0) > 730;   // listed 2+ years: often an advert left up, or a seller who won't move
const saleOrder = (a, b) => oldAd(a) - oldAd(b) || (b.empty ? 1 : 0) - (a.empty ? 1 : 0) || (b.top > b.price) - (a.top > a.price) || (marketDays(b) || 0) - (marketDays(a) || 0);
const marketTxt = h => { const d = marketDays(h); if (d == null) return "–"; if (d < 60) return d + (d === 1 ? " day" : " days");
  const m = Math.round(d / 30.44); return m < 24 ? m + " months" : Math.floor(m / 12) + " yr" + (m % 12 ? " " + (m % 12) + " mo" : ""); };
function salePopup(h) {
  const [lo, hi] = saleRange(h), f = facts[key(h.school)], s = schoolDoc(key(h.school));
  const cut = h.top > h.price ? ` <span style="opacity:.75">(was ${money(h.top)})</span>` : "";
  const others = (h.others || []).map(o => `<a href="${advert(o.id)}" target="_blank" rel="noopener">${esc(o.agent || "Advert")} ↗</a>`).join(", ");
  return `<div class="pop"><p class="saletag">For sale · ask if they'd let it</p><h3>${esc(h.name)}</h3>
  <div class="r" style="color:${SALE}">Recommended rent ~${money(saleRent(h))} pcm</div>
  <p>Fair range ${money(lo)}–${money(hi)} (4–5% of the asking price a year). Open at about ${money(lo)}.</p>
  <p>Asking ${money(h.price)}${cut} · on the market <b>${esc(marketTxt(h))}</b> (since ${esc(fmtDate(h.listed))})</p>
  <p>${esc(h.beds)} bed ${esc(String(h.type || "house").toLowerCase())}${h.sqft ? " · " + Number(h.sqft).toLocaleString("en-GB") + " sq ft" : ""} · garden ${h.garden ? "mentioned" : "not mentioned"} · parking ${h.parking ? "mentioned" : "not mentioned"}</p>
  ${h.empty ? `<p><b>Empty or no onward chain</b> (from the advert): the owners may be paying for an empty house.</p>` : ""}
  <p><b>${esc(h.school)}</b> catchment · ${esc(homeCat(h))}</p>
  ${f ? `<p>${esc(h.school)} school: Jersey Premium ${f.jp}% · multilingual ${f.mll5}%${f.ks2 ? " · KS2 " + esc(f.ks2) : ""}${f.secondary ? " · then " + esc(f.secondary) : ""}</p>` : ""}
  ${s && s.notes ? `<p><i>School notes:</i> ${esc(String(s.notes).slice(0, 140))}${String(s.notes).length > 140 ? "…" : ""}</p>` : ""}
  <p>Agent: ${esc(h.agent || "–")}${others ? " · also with " + others : ""}</p>
  ${h.img && /^https:\/\/cdn\.places\.je\//.test(h.img) ? `<img class="simg" src="${esc(h.img)}" alt="" loading="lazy">` : ""}
  <p style="opacity:.75">${oldAd(h) ? "<b>Listed for over 2 years:</b> the advert may have been left up, or the price is unrealistic. " : ""}Ask the agent first whether it's still for sale.</p>
  <a class="go" href="${advert(h.id)}" target="_blank" rel="noopener">Open advert on Places ↗</a></div>`;
}
function saleVisible(h) {
  if (!$("fSale").checked) return false;
  if (saleRent(h) > Number($("fRent").value)) return false;
  if (Number(h.beds) < Number($("fBeds").value)) return false;
  const g = homeCat(h);
  if (g === "Preferred" && !$("gPref").checked || g === "Check" && !$("gChk").checked || g === "Weaker (town)" && !$("gWeak").checked) return false;
  if ($("fStar").checked && !starred(h.id)) return false;
  return true;
}
// ---- one entry per home: adverts for the same home (several agents, or a re-listing) share h.master.
// If any advert is under offer or let, the whole home counts as such, even when other agents haven't updated theirs.
let groups = [];
function buildGroups() {
  const by = new Map();
  for (const h of homes) { const k = h.master ? "m" + h.master : "i" + h.id; if (!by.has(k)) by.set(k, []); by.get(k).push(h); }
  groups = [...by.values()].map(ads => {
    const byListed = ads.slice().sort((a, b) => String(a.listed || "9").localeCompare(String(b.listed || "9")));
    const taken = ads.filter(h => h.status === "under offer" || h.status === "let / gone").sort((a, b) => String(a.statusDate || "9").localeCompare(String(b.statusDate || "9")));
    const live = ads.filter(h => h.status === "available");
    const pool = (live.length ? live : ads).slice().sort((a, b) => (a.saved ? 0 : 1) - (b.saved ? 0 : 1) || Number(a.rent) - Number(b.rent));
    const g = Object.assign({}, pool[0], {ads, listed: byListed[0].listed, firstAsk: byListed[0].firstAsk || byListed[0].rent});
    if (!g.saved) { const s = ads.find(h => h.saved && h.saved !== "unavailable"); if (s) { g.saved = s.saved; g.savedId = s.id; } }
    if (taken.length) {
      const t = taken[taken.some(h => h.status === "let / gone") ? taken.findIndex(h => h.status === "let / gone") : 0];
      g.status = t.status; g.statusDate = t.statusDate; g.rent = t.rent; g.priceHistory = t.priceHistory; g.id = t.id;
      if (!g.saved || ads.find(h => h.id === t.id && h.saved)) { g.saved = t.saved || g.saved; g.savedId = t.saved ? t.id : g.savedId; }
      const others = live.map(h => h.agent && h.agent !== t.agent ? h.agent : (h.agent ? h.agent + (/s$/.test(h.agent) ? "'" : "'s") + " other advert" : "Another advert"));
      g.statusNote = (t.statusNote || t.status) + (ads.length > 1 && t.agent ? " (" + t.agent + ")" : "") +
        (others.length ? ". " + others.join(", ") + " still show" + (others.length === 1 ? "s" : "") + " it as available, so check" : "");
    } else if (!live.length) { g.status = pool[0].status; g.statusNote = pool[0].statusNote; g.statusDate = pool[0].statusDate; }
    else { delete g.statusNote; delete g.statusDate; }
    if (g.statusDate && g.listed && g.status !== "off the market?") { const n = Math.round((parseD(g.statusDate) - parseD(g.listed)) / 864e5); if (n >= 0) g.daysOnMarket = n; else delete g.daysOnMarket; }
    else if (g.status === "available") delete g.daysOnMarket;
    return g;
  });
}
const gStarred = g => (g.ads || [g]).some(h => starred(h.id));
const groupOf = id => groups.find(g => (g.ads || [g]).some(h => String(h.id) === String(id)));
function visible(h) {
  if (!$("fGone").checked && gone(h)) return false;
  if (Number(h.rent) > Number($("fRent").value)) return false;
  if (Number(h.beds) < Number($("fBeds").value)) return false;
  const g = homeCat(h);
  // "Include let / under offer" ticked with no catchment group ticked: show only the let homes, from every group
  const onlyGone = $("fGone").checked && !$("gPref").checked && !$("gChk").checked && !$("gWeak").checked;
  if (onlyGone) { if (!gone(h)) return false; }
  else if (g === "Preferred" && !$("gPref").checked || g === "Check" && !$("gChk").checked || g === "Weaker (town)" && !$("gWeak").checked) return false;
  const w = Number($("fListed").value); if (w && daysAgo(h.listed) > w) return false;
  if ($("fStar").checked && !gStarred(h)) return false;
  return true;
}
function render() {
  restyle(); dots.clearLayers(); for (const k in marks) delete marks[k];
  buildGroups();
  const vis = groups.filter(visible).sort((a, b) => String(b.listed).localeCompare(String(a.listed)));
  for (const h of vis) {
    if (h.lat == null || h.lng == null) continue;
    const st = gStarred(h), fresh = daysAgo(h.listed) <= 7;
    const m = L.circleMarker([h.lat, h.lng], {renderer: dotR, pane: "homes", radius: st ? 10 : 8, color: st ? "#f2c200" : fresh ? "#e0115f" : "#ffffff", weight: st || fresh ? 3.5 : 2, dashArray: h.est === "rough" ? "1 4" : h.approx ? "3 3" : null, fillColor: col[homeCat(h)], fillOpacity: gone(h) ? 0.35 : 0.95}).addTo(dots);
    // an element, not a string: Leaflet's popup update() would reset a string and wipe the saved photos
    const pc = document.createElement("div"); pc.innerHTML = popup(h);
    m.bindPopup(pc, {maxWidth: 300, maxHeight: popMax(), autoPan: false});
    m.on("popupopen", e => { fitPopup(e.popup); loadSaved(h, e.popup); });
    marks[h.id] = m;
  }
  const sv = sales.filter(saleVisible).sort(saleOrder);
  for (const h of sv) {
    const st = starred(h.id);
    const m = L.circleMarker([h.lat, h.lng], {renderer: dotR, pane: "homes", radius: st ? 10 : 8, color: st ? "#f2c200" : col[homeCat(h)], weight: 3.5, fillColor: SALE, fillOpacity: 0.95}).addTo(dots);
    const pc = document.createElement("div"); pc.innerHTML = salePopup(h);
    m.bindPopup(pc, {maxWidth: 300, maxHeight: popMax(), autoPan: false});
    m.on("popupopen", e => { fitPopup(e.popup); const im = e.popup.getElement() && e.popup.getElement().querySelector(".simg"); if (im) im.addEventListener("load", () => fitPopup(e.popup), {once: true}); });
    marks[h.id] = m;
  }
  renderSales(sv);
  const noPin = vis.filter(h => h.lat == null).length;
  $("stat").innerHTML = `<b>${vis.length}</b> of ${groups.length} homes shown` + (sv.length ? ` · <b>${sv.length}</b> for sale (could rent)` : "") + (noPin ? ` · <a href="#rows" style="color:#fff">${noPin} not on the map (listed below)</a>` : "");
  $("lh").textContent = vis.length ? "Homes, newest listing first" : "No homes match these filters";
  $("rows").innerHTML = vis.map(h => `<div class="row${gone(h) ? " gone" : ""}" data-id="${esc(h.id)}">
    <span class="dot" style="background:${col[homeCat(h)]}"></span>
    <span class="nm" tabindex="0">${esc(h.name)}${daysAgo(h.listed) <= 7 ? '<span class="tag" style="background:#e0115f">New</span>' : ""}${gone(h) ? '<span class="tag" style="background:#53607a">' + esc(h.status) + '</span>' : ""}</span>
    <span class="rent">${money(h.rent)}</span>
    <span class="meta">${h.ads && h.ads.length > 1 ? esc(h.ads.length) + " adverts · " : ""}${esc(h.beds)} bed · ${esc(h.school)}${h.mapped ? "" : " (guess)"} · listed ${esc(fmtDate(h.listed))}${h.lat == null ? " · not on the map (the agent hid the address)" : h.est ? " · location guessed from the advert: check" : h.approx ? " · approx. location" : ""} · <a href="${advert(h.id)}" target="_blank" rel="noopener">advert ↗</a></span>
    <button aria-label="Star" aria-pressed="${gStarred(h)}" data-star="${esc(h.id)}">${gStarred(h) ? "★" : "☆"}</button></div>`).join("");
  renderSchools();
  renderLets();
}
function renderSales(sv) {
  $("salesN").textContent = sales.length ? `${sv.length} of ${sales.length} shown with the filters above.` : "";
  $("sales").innerHTML = sv.length ? `<thead><tr><th class="name">House</th><th>Beds</th><th>Catchment</th><th>Asking</th><th>On market</th><th>Rec. rent</th><th>Empty?</th><th></th></tr></thead><tbody>` + sv.map(h => `<tr data-sale="${esc(h.id)}"><td class="name"><span class="dot" style="background:${SALE};box-shadow:0 0 0 2px ${col[homeCat(h)]}"></span> ${esc(h.name)}</td><td>${esc(h.beds)}</td><td>${esc(h.school)}</td><td>${money(h.price)}${h.top > h.price ? " ↓" : ""}</td><td>${esc(marketTxt(h))}${oldAd(h) ? " <i>(check)</i>" : ""}</td><td><b>${money(saleRent(h))}</b></td><td>${h.empty ? "Yes" : ""}</td><td><button aria-label="Star" aria-pressed="${starred(h.id)}" data-sstar="${esc(h.id)}">${starred(h.id) ? "★" : "☆"}</button></td></tr>`).join("") + "</tbody>" : `<tbody><tr><td>${sales.length ? "None match the filters above (tick “For sale”, and check the rent and catchment filters)." : "No list yet: it fills in at the next weekly update."}</td></tr></tbody>`;
}
$("sales").addEventListener("click", e => {
  const s = e.target.closest("[data-sstar]");
  if (s) { local.stars[s.dataset.sstar] = !starred(s.dataset.sstar); store.set("local", local); render(); sync(); return; }
  const r = e.target.closest("[data-sale]"); if (!r) return;
  const m = marks[r.dataset.sale];
  if (m) { $("map").scrollIntoView({block: "start"}); openFromList(r.dataset.sale, m.getLatLng()); }
});
function renderLets() {
  const gone2 = groups.filter(gone).sort((a, b) => String(b.statusDate || b.statusNote || "").localeCompare(String(a.statusDate || a.statusNote || "")));
  $("lets").innerHTML = gone2.length ? `<thead><tr><th class="name">Home</th><th>Beds</th><th>Catchment</th><th>First asked</th><th>Last asked</th><th>Time on market</th><th>Status</th></tr></thead><tbody>` + gone2.map(h => `<tr data-id="${esc(h.id)}"><td class="name"><span class="dot" style="background:${col[homeCat(h)]}"></span> ${esc(h.name)}</td><td>${esc(h.beds)}</td><td>${esc(h.school)}</td><td>${money(h.firstAsk || h.rent)}</td><td>${money(h.rent)}</td><td>${esc(daysTxt(h) || "–")}</td><td>${esc(niceNote(h.statusNote || h.status))}</td></tr>`).join("") + "</tbody>" : "<tbody><tr><td>None yet. Homes appear here when they go under offer or are let.</td></tr></tbody>";
}
$("rows").addEventListener("click", e => {
  const s = e.target.closest("[data-star]");
  if (s) { const g = groupOf(s.dataset.star), on = !(g ? gStarred(g) : starred(s.dataset.star)); for (const h of (g ? g.ads : [{id: s.dataset.star}])) local.stars[h.id] = on; store.set("local", local); render(); sync(); return; }
  const n = e.target.closest(".nm"); if (!n) return;
  const h0 = n.parentElement.dataset.id, m = marks[h0];
  if (m) { $("map").scrollIntoView({block: "start"}); openFromList(h0, m.getLatLng()); }
  else { const h = homes.find(x => String(x.id) === n.parentElement.dataset.id); if (h) open(advert(h.id), "_blank", "noopener"); }
});
// Opening a home from the list: fly there with the home in the lower part of the map (the popup opens above it),
// and only open the popup once the flight has really finished (Leaflet's moveend can fire part-way through,
// and a short hop can still be pending when the map already looks centred).
let flyT = 0;
function openFromList(id, ll) {
  map.closePopup(); clearTimeout(flyT);
  const Z = 15, size = map.getSize(), off = Math.min(size.y * 0.3, Math.max(0, size.y / 2 - 60));
  const target = map.unproject(map.project(ll, Z).subtract([0, off]), Z), t0 = Date.now();
  map.flyTo(target, Z, {duration: .6});
  const wait = () => {
    const done = Math.abs(map.getZoom() - Z) < 0.01 && map.latLngToContainerPoint(target).distanceTo(map.latLngToContainerPoint(map.getCenter())) < 3;
    if (done && Date.now() - t0 > 700 || Date.now() - t0 > 2500) { const mk = marks[id]; if (mk) mk.openPopup(); } else flyT = setTimeout(wait, 50);
  };
  flyT = setTimeout(wait, 50);
}
$("lets").addEventListener("click", e => { const r = e.target.closest("[data-id]"); if (!r) return; window.open(advert(r.dataset.id), "_blank", "noopener"); });
$("rows").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.classList.contains("nm")) e.target.click(); });
for (const id of ["fRent", "fBeds", "fListed", "gPref", "gChk", "gWeak", "fStar", "fGone", "fSale", "lShade"]) {
  const el = $(id), v = store.get("f-" + id, null);
  if (v != null) { if (el.type === "checkbox") el.checked = v; else el.value = v; }
  el.addEventListener("change", () => { store.set("f-" + id, el.type === "checkbox" ? el.checked : el.value); render(); });
}
// ---- minimise everything below the map, so the map fills the window
function fold(on) {
  if (document.body.classList.contains("big") === on) return;
  document.body.classList.toggle("big", on); if (on) scrollTo(0, 0);
  $("fold").textContent = on ? "▲ Show options and lists" : "▼ Minimise options and lists";
  $("fold").setAttribute("aria-expanded", String(!on));
  store.set("fold", on); map.invalidateSize({animate: false});
  if (map._popup && map._popup.isOpen()) fitPopup(map._popup);
}
$("fold").addEventListener("click", () => fold(!document.body.classList.contains("big")));
$("stat").addEventListener("click", e => { if (e.target.closest("a")) fold(false); });
if (store.get("fold", false)) fold(true);
let me = null;
$("locate").addEventListener("click", () => {
  if (!navigator.geolocation) { $("msg").textContent = "Location isn't available on this device."; return; }
  navigator.geolocation.getCurrentPosition(p => {
    const ll = [p.coords.latitude, p.coords.longitude];
    if (me) me.setLatLng(ll); else me = L.circleMarker(ll, {radius: 8, color: "#fff", weight: 3, fillColor: "#1a73e8", fillOpacity: 1}).addTo(map).bindTooltip("You are here");
    map.flyTo(ll, 15);
  }, () => { $("msg").textContent = "Couldn't get your location."; }, {enableHighAccuracy: true, timeout: 10000});
});

// ---- school notes
let dirty = false;
function factLine(k) {
  const f = facts[k]; if (!f) return "";
  return `<b>Jersey Premium:</b> ${f.jp}% of pupils (2023/24; ${f.jp5}% average 2020–25) · <b>Multilingual learners:</b> ${f.mll5}%` + (f.ks2 ? ` · <b>KS2 combined:</b> ${esc(f.ks2)}` : "") + (f.secondary ? `<br><b>Catchment secondary:</b> ${esc(f.secondary)} (Jersey Premium ${f.secjp}%)` : "");
}
function fillSchool() {
  const n = $("sSchool").value, s = schoolDoc(key(n)) || {};
  $("sFacts").innerHTML = factLine(key(n)) || "No figures for this school.";
  $("sGroup").value = s.group && col[s.group] ? s.group : defGrp(n);
  $("sDate").value = s.visited || ""; $("sNotes").value = s.notes || ""; dirty = false;
  $("sMsg").textContent = s.updated ? "Last saved " + fmtDate(s.updated) : "";
}
function pickSchool(n, scroll) { $("sSchool").value = n; fillSchool(); if (scroll) fold(false); if (scroll) $("notes").scrollIntoView({behavior: "smooth", block: "start"}); }
$("sSchool").addEventListener("change", fillSchool);
for (const id of ["sGroup", "sDate", "sNotes"]) $(id).addEventListener("input", () => { dirty = true; $("sMsg").textContent = "Not saved yet"; });
$("sSave").addEventListener("click", () => {
  const n = $("sSchool").value;
  local.schools[key(n)] = {name: n, group: $("sGroup").value, visited: $("sDate").value, notes: $("sNotes").value.slice(0, 5000), updated: new Date().toISOString()};
  store.set("local", local); dirty = false;
  $("sMsg").textContent = "Saved on this phone"; render(); sync();
});
function renderSchools() {
  const ks = Object.keys(polys).filter(k => { const s = schoolDoc(k); return s && (s.notes || s.visited); });
  const rowsF = Object.keys(polys).map(k => ({k, n: polys[k].name, f: facts[k] || {}})).sort((a, b) => (a.f.jp ?? 999) - (b.f.jp ?? 999));
  $("sTable").innerHTML = `<thead><tr><th class="name">School</th><th>Group</th><th>Jersey Premium</th><th>Multilingual</th><th>KS2</th><th>Secondary</th><th>Homes</th></tr></thead><tbody>` + rowsF.map(r => { const cnt = groups.filter(h => key(h.school) === r.k && !gone(h)).length; return `<tr data-school="${esc(r.n)}"><td class="name"><span class="dot" style="background:${col[grp(r.n)]}"></span> ${esc(r.n)}</td><td>${grp(r.n) === "Weaker (town)" ? "Town" : esc(grp(r.n))}</td><td>${r.f.jp ?? "–"}%</td><td>${r.f.mll5 ?? "–"}%</td><td>${esc(r.f.ks2 || "–")}</td><td>${esc(r.f.secondary || "–")}</td><td>${cnt}</td></tr>`; }).join("") + "</tbody>";
  $("sList").innerHTML = ks.length ? ks.sort((a, b) => String(schoolDoc(b).visited || "").localeCompare(String(schoolDoc(a).visited || ""))).map(k => {
    const s = schoolDoc(k), n = polys[k].name, cnt = groups.filter(h => key(h.school) === k && !gone(h)).length;
    return `<div class="sitem" data-school="${esc(n)}"><span class="dot" style="background:${col[grp(n)]};margin-top:6px"></span><b>${esc(n)}</b><span class="meta">${s.visited ? "Visited " + esc(fmtDate(s.visited)) + " · " : ""}${cnt} home${cnt === 1 ? "" : "s"} on the map${s.notes ? "\n" + esc(String(s.notes).slice(0, 200)) + (String(s.notes).length > 200 ? "…" : "") : ""}</span></div>`;
  }).join("") : '<p class="hint">No school notes yet.</p>';
}
$("sTable").addEventListener("click", e => { const it = e.target.closest("[data-school]"); if (it) pickSchool(it.dataset.school, true); });
$("sList").addEventListener("click", e => { const it = e.target.closest("[data-school]"); if (it) pickSchool(it.dataset.school, false); });

// ---- GitHub sync (optional key on this device)
const tok = () => store.get("token", "");
$("tokSave").addEventListener("click", () => { const v = $("tok").value.trim(); if (!v) return; store.set("token", v); $("tok").value = ""; $("syncMsg").textContent = "Key saved on this device. Syncing…"; sync(true); });
$("tokClear").addEventListener("click", () => { store.set("token", ""); $("syncMsg").textContent = "Key removed. Notes and stars now save on this phone only."; });
let syncing = false;
async function sync(force) {
  const t = tok();
  if (!t) { if (force !== false) $("syncMsg").textContent = "No key on this device: notes and stars are saved on this phone only."; return; }
  if (syncing) return; syncing = true;
  const api = `https://api.github.com/repos/${REPO}/contents/data/user.json`;
  const hdr = {Authorization: "Bearer " + t, Accept: "application/vnd.github+json"};
  try {
    for (let attempt = 0; attempt < 2; attempt++) {
      const r = await fetch(api + "?ref=main&t=" + Date.now(), {headers: hdr, cache: "no-store"});
      if (!r.ok) throw new Error(r.status === 401 || r.status === 403 ? "the key was refused" : "GitHub answered " + r.status);
      const f = await r.json();
      const remote = JSON.parse(decodeURIComponent(escape(atob(f.content.replace(/\n/g, "")))));
      remote.stars = remote.stars || {}; remote.schools = remote.schools || {};
      for (const [id, v] of Object.entries(local.stars)) { if (v) remote.stars[id] = true; else delete remote.stars[id]; }
      for (const [k, d] of Object.entries(local.schools)) { const o = remote.schools[k]; if (!o || String(d.updated || "") >= String(o.updated || "")) remote.schools[k] = d; }
      const body = JSON.stringify(remote, null, 1) + "\n";
      const put = await fetch(api, {method: "PUT", headers: hdr, body: JSON.stringify({message: "Update notes and stars", content: btoa(unescape(encodeURIComponent(body))), sha: f.sha, branch: "main"})});
      if (put.status === 409) continue;
      if (!put.ok) throw new Error("GitHub answered " + put.status);
      shared = remote; local = {stars: {}, schools: {}}; store.set("local", local);
      $("syncMsg").textContent = "Synced to GitHub " + new Date().toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"}) + ".";
      if ($("sMsg").textContent === "Saved on this phone") $("sMsg").textContent = "Saved and synced";
      render(); break;
    }
  } catch (e) { $("syncMsg").textContent = "Couldn't sync (" + e.message + "). Your changes are kept on this phone and will sync next time."; }
  syncing = false;
}

// ---- load
(async () => {
  try {
    const bust = "?t=" + Math.floor(Date.now() / 60000);
    facts = await fetch("data/schools.json" + "?t=" + Math.floor(Date.now() / 60000)).then(r => r.json()).then(d => d.schools || {}).catch(() => ({}));
    const [enc, hs, us, fs] = await Promise.all([
      fetch("data/catchments.txt").then(r => r.text()),
      fetch("data/homes.json" + bust, {cache: "no-store"}).then(r => r.json()),
      fetch("data/user.json" + bust, {cache: "no-store"}).then(r => r.json()).catch(() => ({})),
      fetch("data/forsale.json" + bust, {cache: "no-store"}).then(r => r.json()).catch(() => ({}))
    ]);
    drawCatchments(enc);
    homes = hs; sales = (fs && fs.homes || []).filter(h => h.lat != null && h.price); shared = {stars: us.stars || {}, schools: us.schools || {}};
    const names = Object.values(polys).map(p => p.name).sort((a, b) => a.localeCompare(b));
    $("sSchool").innerHTML = names.map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
    pickSchool("La Moye", false);
    const last = homes.reduce((m, h) => String(h.added || "") > m ? String(h.added) : m, "");
    $("upd").textContent = last ? fmtDate(last) : "–";
    render();
    if (tok() && (Object.keys(local.stars).length || Object.keys(local.schools).length)) sync(false);
  } catch (e) {
    $("stat").textContent = "Couldn't load the data."; $("msg").textContent = "Check your connection and reload.";
  }
})();
// ---- updates: new code shows a refresh banner; new data loads quietly when the app comes back to the screen
let ver = null, lastCheck = Date.now();
async function checkVersion() {
  const v = await fetch("version.json?t=" + Date.now(), {cache: "no-store"}).then(r => r.json()).catch(() => null);
  if (!v) return;
  if (APP_V ? String(v.v).localeCompare(APP_V, undefined, {numeric: true}) > 0 : (ver != null && v.v !== ver)) $("upd-bar").hidden = false;
  if (ver == null) ver = v.v;
}
async function refreshData() {
  try {
    const bust = "?t=" + Date.now();
    const [hs, us, fs] = await Promise.all([
      fetch("data/homes.json" + bust, {cache: "no-store"}).then(r => r.json()),
      fetch("data/user.json" + bust, {cache: "no-store"}).then(r => r.json()).catch(() => null),
      fetch("data/forsale.json" + bust, {cache: "no-store"}).then(r => r.json()).catch(() => null)
    ]);
    homes = hs; if (fs && fs.homes) sales = fs.homes.filter(h => h.lat != null && h.price); if (us) shared = {stars: us.stars || {}, schools: us.schools || {}};
    if (!dirty) fillSchool();
    render();
  } catch (e) {}
}
$("upd-go").addEventListener("click", () => location.reload());
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && Date.now() - lastCheck > 60000) { lastCheck = Date.now(); checkVersion(); refreshData(); }
});
setInterval(() => { if (document.visibilityState === "visible") { lastCheck = Date.now(); checkVersion(); refreshData(); } }, 30 * 60000);
checkVersion();
if ("serviceWorker" in navigator) addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
}
