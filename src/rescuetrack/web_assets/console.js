"use strict";

const $ = selector => document.querySelector(selector);
const sessionBinding = $('meta[name="rescuetrack-session"]').content;
const map = L.map("map").setView([42.5, 12.5], 5);
const tracks = L.featureGroup().addTo(map);
const hiddenRadioIds = new Set();
const frequency = $("#frequency");
const channel = $("#channel");
const start = $("#start");
const stop = $("#stop");
const status = $("#status");
const receiverStatusDetail = $("#receiver-status-detail");
const radios = $("#radios");
const log = $("#log");
const mobileLog = $("#mobile-log");
const mobileLayout = matchMedia("(max-width: 640px), (max-width: 950px) and (orientation: landscape) and (pointer: coarse)");
const workspace = $("main");
const mobileViews = $("#mobile-views");
const pickCoordinates = $("#pick-coordinates");
let logColumnLabels = [];
const filters = $("#filters");
const provider = $("#provider");
const localOnly = $("#local-only");
const downloadMap = $("#download-map");
const cancelMap = $("#cancel-map");
const restoreMap = $("#restore-map");
const mapStatus = $("#map-status");
const catalogDialog = $("#catalog-dialog");
const catalogRows = $("#catalog-rows");
const catalogError = $("#catalog-error");
const receiverStates = {
    stopped: ["Ricevitore non in ascolto", "START", "Start"],
    starting: ["Avvio in corso", "Avvio…", "Attesa"],
    active: ["In ascolto", "STOP", "Stop"],
    retrying: ["Riavvio automatico in attesa", "STOP", "Stop"],
    stopping: ["Arresto in corso", "Arresto…", "Attesa"],
    error: ["Errore ricevitore", "RIPROVA", "Errore"],
};
const menu = $("#console-menu");
const confirmDialog = $("#confirm-dialog");
const accessDialog = $("#access-dialog");
const usersDialog = $("#users-dialog");
let canEditCatalog = false;
const accessClientKey = "rescuetrack-access-client";
const accessClient = localStorage.getItem(accessClientKey) || crypto.randomUUID();
localStorage.setItem(accessClientKey, accessClient);
let onlineSignature;
let accessBefore;
let accessRequest;

let revision;
let logSignature;
let logRows = [];
let logSmsIds = [];
let logAudioIds = [];
let logAudioDurations = [];
const callPlayer = $("#call-player");
const callPlayback = $("#call-playback");
let smsSenders = {};
const readSmsKey = "rescuetrack-read-sms";
let readSms = new Set(JSON.parse(localStorage.getItem(readSmsKey) ?? "[]"));
let visibleLogColumns = [];
let c2Position;
let centered = false;
let busy = false;
let commandError = "";
let catalogs;
let editor;
let sources = new Map();
let providersSignature;
let missingTiles = new Set();
const blankTile = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
let symbols = {};
let tileLayer;
let mapJob = {};
let mapViewPending;
let latestState;
let nextRefresh;
let requestNumber = 0;

function resizableSplit({handle, first, second, axis, shares}) {
    const workspace = handle.parentElement;
    const horizontal = axis === "x";
    const size = horizontal ? "width" : "height";
    const edge = horizontal ? "left" : "top";
    const position = horizontal ? "clientX" : "clientY";
    const storageKey = "rescuetrack-split-" + axis;
    let activePointer;
    let grabOffset;
    let fraction;

    function updateValue() {
        const extent = first.getBoundingClientRect()[size];
        const available = extent + second.getBoundingClientRect()[size];
        if (available) handle.setAttribute("aria-valuenow", Math.round(100 * extent / available));
    }

    function apply(value) {
        fraction = Math.max(0, Math.min(1, value));
        workspace.style.setProperty(shares[0], fraction + "fr");
        workspace.style.setProperty(shares[1], (1 - fraction) + "fr");
    }

    const saved = localStorage.getItem(storageKey);
    if (saved !== null && Number.isFinite(Number(saved))) apply(Number(saved));
    new ResizeObserver(updateValue).observe(first);

    handle.addEventListener("pointerdown", event => {
        if (event.button !== 0 || activePointer !== undefined) return;
        handle.focus({preventScroll: true});
        grabOffset = event[position] - handle.getBoundingClientRect()[edge];
        handle.setPointerCapture(event.pointerId);
        activePointer = event.pointerId;
        handle.classList.add("dragging");
        event.preventDefault();
    });
    handle.addEventListener("pointermove", event => {
        if (event.pointerId !== activePointer) return;
        const bounds = first.getBoundingClientRect();
        const available = bounds[size] + second.getBoundingClientRect()[size];
        if (available) apply((event[position] - bounds[edge] - grabOffset) / available);
    });
    handle.addEventListener("lostpointercapture", event => {
        if (event.pointerId !== activePointer) return;
        activePointer = undefined;
        handle.classList.remove("dragging");
        if (fraction !== undefined) localStorage.setItem(storageKey, fraction);
    });
    handle.addEventListener("keydown", event => {
        const backward = horizontal ? "ArrowLeft" : "ArrowUp";
        const forward = horizontal ? "ArrowRight" : "ArrowDown";
        const extent = first.getBoundingClientRect()[size];
        const available = extent + second.getBoundingClientRect()[size];
        if (event.key === "Home") apply(0);
        else if (event.key === "End") apply(1);
        else if (event.key === backward && available) apply((extent - 24) / available);
        else if (event.key === forward && available) apply((extent + 24) / available);
        else return;
        event.preventDefault();
        localStorage.setItem(storageKey, fraction);
    });
}

resizableSplit({
    handle: $("#radio-divider"), first: $("#radio-panel"), second: $("#map-panel"),
    axis: "x", shares: ["--radio-share", "--map-share"],
});
resizableSplit({
    handle: $("#log-divider"), first: $("#map-panel"), second: $("#log-panel"),
    axis: "y", shares: ["--upper-share", "--lower-share"],
});
const mapContainer = map.getContainer();
function resizeVisibleMap() {
    if (mapContainer.offsetWidth && mapContainer.offsetHeight) {
        map.invalidateSize({debounceMoveend: true});
    }
}
new ResizeObserver(resizeVisibleMap).observe(mapContainer);

function setCoordinatePicking(active) {
    pickCoordinates.setAttribute("aria-pressed", String(active));
    $("#pick-instructions").hidden = !active;
}

function selectMobileView(view, focus = false) {
    workspace.dataset.view = view;
    for (const button of mobileViews.querySelectorAll("button")) {
        if (button.dataset.view === view) {
            button.setAttribute("aria-current", "true");
            if (focus) button.focus({preventScroll: true});
        } else {
            button.removeAttribute("aria-current");
        }
    }
    setCoordinatePicking(false);
    if (view === "map") {
        resizeVisibleMap();
        centerInitialTracks();
    }
}

function revealMap() {
    if (mobileLayout.matches && workspace.dataset.view !== "map") selectMobileView("map", true);
}

mobileViews.addEventListener("click", event => {
    const view = event.target.closest("button")?.dataset.view;
    if (view) selectMobileView(view);
});

mobileLayout.addEventListener("change", () => {
    if (!mobileLayout.matches) {
        setCoordinatePicking(false);
        resizeVisibleMap();
        centerInitialTracks();
    }
    renderLogRows();
});

for (const selector of ["#mobile-receiver", "#mobile-map-options", "#mobile-filters"]) {
    const button = $(selector);
    button.addEventListener("click", () => {
        button.setAttribute("aria-expanded", String(button.getAttribute("aria-expanded") !== "true"));
    });
}

pickCoordinates.addEventListener("click", () => {
    setCoordinatePicking(pickCoordinates.getAttribute("aria-pressed") !== "true");
});
mapContainer.addEventListener("click", event => {
    if (pickCoordinates.getAttribute("aria-pressed") !== "true"
        || event.target.closest(".leaflet-control, .leaflet-popup")) return;
    event.preventDefault();
    event.stopPropagation();
    setCoordinatePicking(false);
    showCoordinates(map.mouseEventToLatLng(event));
}, {capture: true});

function fitRadios() {
    const bounds = tracks.getBounds();
    if (bounds.isValid()) map.fitBounds(bounds, {maxZoom: 14, padding: [24, 24]});
}

function centerInitialTracks() {
    const hasTracks = tracks.getBounds().isValid();
    $("#fit-radios").disabled = !hasTracks;
    if (!hasTracks) centered = false;
    if (hasTracks && !centered && $("#map").offsetWidth) {
        fitRadios();
        centered = true;
    }
}
$("#fit-radios").addEventListener("click", fitRadios);


function element(tag, label) {
    const node = document.createElement(tag);
    node.textContent = label;
    return node;
}

function downloadLink(label, href) {
    const link = element("a", label);
    link.className = "button";
    link.href = href;
    return link;
}

const rowActions = $("#row-actions");
let activeRowTrigger;

function closeRowActions(restoreFocus = false) {
    const trigger = document.getElementById(activeRowTrigger);
    activeRowTrigger = undefined;
    rowActions.hidden = true;
    trigger?.setAttribute("aria-expanded", "false");
    if (restoreFocus) trigger?.focus();
}

function rowAction(label, action) {
    const button = element("button", label);
    button.type = "button";
    button.addEventListener("click", action);
    return button;
}

function rowActionsTrigger(id, label, surface, actions) {
    const trigger = rowAction("⋯", () => {
        if (activeRowTrigger === id) {
            closeRowActions(true);
            return;
        }
        const bounds = trigger.getBoundingClientRect();
        open(bounds.left, bounds.bottom);
    });
    trigger.id = id;
    trigger.className = "row-actions-trigger";
    trigger.title = `Azioni per ${label}`;
    trigger.setAttribute("aria-label", trigger.title);
    trigger.setAttribute("aria-controls", rowActions.id);
    trigger.setAttribute("aria-expanded", String(activeRowTrigger === id));

    function open(x, y) {
        closeRowActions();
        const controls = actions();
        if (!controls.length) return;
        activeRowTrigger = id;
        trigger.setAttribute("aria-expanded", "true");
        rowActions.setAttribute("aria-label", `Azioni per ${label}`);
        rowActions.replaceChildren(...controls);
        rowActions.hidden = false;
        const {offsetWidth, offsetHeight} = rowActions;
        rowActions.style.left = `${Math.max(0, Math.min(x, document.documentElement.clientWidth - offsetWidth))}px`;
        rowActions.style.top = `${Math.max(0, Math.min(y, document.documentElement.clientHeight - offsetHeight))}px`;
        rowActions.querySelector("button:enabled, a").focus();
    }

    function contextMenu(event) {
        event.preventDefault();
        event.stopPropagation();
        open(event.clientX, event.clientY);
    }
    surface.addEventListener("contextmenu", contextMenu);
    trigger.addEventListener("contextmenu", contextMenu);
    return trigger;
}

rowActions.addEventListener("click", event => {
    if (event.target.closest("button:enabled, a")) closeRowActions(true);
}, true);
document.addEventListener("pointerdown", event => {
    if (activeRowTrigger && !rowActions.contains(event.target) &&
        !document.getElementById(activeRowTrigger)?.contains(event.target)) closeRowActions();
});
document.addEventListener("focusin", event => {
    if (activeRowTrigger && !rowActions.contains(event.target) &&
        event.target.id !== activeRowTrigger) closeRowActions();
});
document.addEventListener("keydown", event => {
    if (activeRowTrigger && event.key === "Escape") {
        event.preventDefault();
        closeRowActions(true);
    }
});
window.addEventListener("resize", () => {
    if (activeRowTrigger) closeRowActions(true);
});

function radioIcon(icon, color) {
    const symbol = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    symbol.setAttribute("viewBox", "0 0 24 24");
    symbol.setAttribute("fill", "none");
    symbol.setAttribute("stroke", color);
    symbol.setAttribute("stroke-width", "1.8");
    symbol.setAttribute("aria-hidden", "true");
    symbol.classList.add("radio-icon");
    symbol.innerHTML = Object.hasOwn(symbols, icon) ? symbols[icon] : symbols.Radio;
    return symbol;
}

const fixFormat = new Intl.DateTimeFormat("it-IT", {dateStyle: "short", timeStyle: "medium"});

function updateFixTime(time, now) {
    const date = new Date(time.dateTime);
    const seconds = Math.max(0, Math.floor((now - date) / 1000));
    const days = Math.floor(seconds / 86400);
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor(seconds / 60);
    const age = days ? `${days} g ${hours % 24} h` : hours ? `${hours} h ${minutes % 60} min`
        : minutes ? `${minutes} min ${seconds % 60} s` : `${seconds} s`;
    const label = `${fixFormat.format(date)} · ${age} fa`;
    if (time.textContent !== label) time.textContent = label;
}

function fixTime(stamp) {
    const time = element("time");
    time.className = "fix-time";
    time.dateTime = stamp;
    updateFixTime(time, Date.now());
    return time;
}

function radioPointButton(label, title, position, stamp, marker, layer, reveal, notes = "") {
    const popup = element("div", title);
    if (notes) popup.append(document.createElement("br"), document.createTextNode(notes));
    const popupTime = fixTime(stamp);
    const [latitude, longitude] = position;
    popup.append(popupTime, element("div", `Latitudine: ${latitude}°`),
                 element("div", `Longitudine: ${longitude}°`));
    const coordinates = coordinateControls(L.latLng(position), () => marker.getPopup().update());
    coordinates.classList.add("mobile-only", "radio-map-coordinates");
    popup.append(coordinates);
    marker.bindPopup(popup).addTo(layer);
    marker.on("popupopen", () => updateFixTime(popupTime, Date.now()));
    const button = element("button", label);
    button.addEventListener("click", () => {
        reveal();
        revealMap();
        map.setView(position, Math.max(map.getZoom(), 14));
        marker.openPopup();
    });
    return button;
}

const radioOrder = $("#radio-order");
const radioOrderKey = "rescuetrack-radio-order";
const savedRadioOrder = localStorage.getItem(radioOrderKey);
if ([...radioOrder.options].some(option => option.value === savedRadioOrder)) {
    radioOrder.value = savedRadioOrder;
}

function orderRadios() {
    const key = radioOrder.value;
    const entries = [...radios.children];
    entries.sort((first, second) => {
        if (key !== "id") {
            const firstTime = first.dataset[key] ? Date.parse(first.dataset[key]) : -Infinity;
            const secondTime = second.dataset[key] ? Date.parse(second.dataset[key]) : -Infinity;
            if (firstTime !== secondTime) return secondTime - firstTime;
        }
        return Number(first.dataset.id) - Number(second.dataset.id);
    });
    for (const [index, item] of entries.entries()) {
        if (radios.children[index] !== item) radios.insertBefore(item, radios.children[index]);
    }
}

radioOrder.addEventListener("change", () => {
    localStorage.setItem(radioOrderKey, radioOrder.value);
    orderRadios();
});

function showRadios(entries) {
    const openBranches = new Set([...radios.querySelectorAll("details[open]")].map(branch => branch.id));
    const focusedControl = document.activeElement.matches("#radios :is(.row-actions-trigger, .radio-visibility)")
        ? document.activeElement.id : undefined;
    tracks.clearLayers();
    radios.replaceChildren();
    for (const {id, name, color, icon, notes, track, waypoints, latestTime, activityTime} of entries) {
        const stroke = color || `hsl(${(id * 137) % 360} 70% 48%)`;
        const latest = track.at(-1);
        const title = `${name} · ${id}`;
        const layer = L.featureGroup();
        const toggle = element("input");
        toggle.type = "checkbox";
        toggle.id = `radio-visibility-${id}`;
        toggle.className = "radio-visibility";
        toggle.setAttribute("aria-label", `Mostra sulla mappa · ${title}`);
        toggle.title = "Mostra sulla mappa";
        toggle.checked = !hiddenRadioIds.has(id);
        toggle.disabled = !latest && !waypoints.length;
        const reveal = () => {
            hiddenRadioIds.delete(id);
            toggle.checked = true;
            tracks.addLayer(layer);
        };
        toggle.addEventListener("change", () => {
            if (toggle.checked) {
                reveal();
            } else {
                hiddenRadioIds.add(id);
                tracks.removeLayer(layer);
            }
        });
        const branch = document.createElement("details");
        branch.id = `radio-${id}`;
        branch.open = openBranches.has(branch.id);
        const summary = element("summary", title);
        summary.prepend(radioIcon(icon, stroke));
        const badge = element("span");
        badge.className = "radio-sms";
        badge.dataset.radioId = id;
        badge.hidden = true;
        summary.append(badge);
        if (notes) summary.title = notes;
        branch.append(summary);
        if (latest) {
            L.polyline(track, {color: stroke}).addTo(layer);
            const pin = L.divIcon({className: "radio-pin", html: radioIcon(icon, stroke),
                                   iconSize: [27, 27], iconAnchor: [13, 13]});
            summary.append(fixTime(latestTime));
            const marker = L.marker(latest, {icon: pin})
                .bindTooltip(element("span", `${name} · ID ${id} · Ultima posizione ricevuta`));
            const positionButton = radioPointButton("Ultima posizione", title, latest, latestTime,
                                                    marker, layer, reveal, notes);
            positionButton.replaceChildren(element("span", "Ultima posizione"),
                                           element("span", "Mostra sulla mappa"));
            positionButton.className = "radio-position";
            branch.append(positionButton);
        } else {
            branch.append(element("p", "Nessuna posizione ricevuta"));
        }
        if (waypoints.length) {
            const waypointBranch = document.createElement("details");
            waypointBranch.id = `radio-${id}-waypoints`;
            waypointBranch.open = openBranches.has(waypointBranch.id);
            const list = document.createElement("ul");
            const origins = {ptt: "GPS da PTT", data: "GPS da pacchetto dati", sms: "Posizione da SMS"};
            for (const {position, time, origin} of waypoints) {
                const coordinates = position.map(value => `${value}°`).join(", ");
                const label = `${fixFormat.format(new Date(time))} · ${coordinates}`;
                const source = origins[origin] ?? "Waypoint";
                const marker = L.circleMarker(position, {radius: 4, color: stroke, fillOpacity: 0.8});
                const point = document.createElement("li");
                const button = radioPointButton(label, `${source} · ${title}`, position, time, marker, layer, reveal);
                button.title = source;
                button.setAttribute("aria-label", `${label} · ${source}`);
                point.append(button);
                list.append(point);
            }
            waypointBranch.append(element("summary", `Waypoint ricevuti (${waypoints.length})`), list);
            branch.append(waypointBranch);
        }
        const item = document.createElement("li");
        item.className = "radio-branch";
        item.dataset.id = id;
        item.dataset.activity = activityTime ?? "";
        item.dataset.position = latestTime ?? "";
        const actionTrigger = rowActionsTrigger(`radio-actions-${id}`, title, summary, () => [
            ...(latest ? [downloadLink("Scarica GPX", `/export/gpx/${id}`)] : []),
            ...(canEditCatalog ? [rowAction("Modifica anagrafica ID…",
                                         () => openCatalog("profiles", "Anagrafica ID", id))] : []),
        ]);
        actionTrigger.hidden = !latest && !canEditCatalog;
        if (toggle.checked && !toggle.disabled) tracks.addLayer(layer);
        item.append(toggle, branch, actionTrigger);
        radios.append(item);
    }
    orderRadios();
    if (activeRowTrigger && !document.getElementById(activeRowTrigger)) closeRowActions();
    if (focusedControl) document.getElementById(focusedControl)?.focus({preventScroll: true});
    centerInitialTracks();
}

function updateSmsBadges() {
    const counts = new Map();
    for (const [smsId, radioId] of Object.entries(smsSenders)) {
        if (!readSms.has(smsId)) counts.set(radioId, (counts.get(radioId) ?? 0) + 1);
    }
    for (const badge of radios.querySelectorAll(".radio-sms")) {
        const count = counts.get(Number(badge.dataset.radioId)) ?? 0;
        badge.hidden = count === 0;
        if (!count || badge.dataset.count === String(count)) continue;
        badge.dataset.count = count;
        const label = `${count} SMS da leggere`;
        badge.title = label;
        badge.setAttribute("role", "img");
        badge.setAttribute("aria-label", label);
        badge.replaceChildren(radioIcon("SMS", "currentColor"), count > 1 ? String(count) : "");
    }
}

function showLog(rows, kinds, smsIds, audioIds, audioDurations = []) {
    const select = filters.elements.kind;
    const selected = select.value;
    const options = [...new Set([...(selected ? [selected] : []), ...kinds])];
    select.replaceChildren(new Option("Tutti i tipi", ""), ...options.map(kind => new Option(kind, kind)));
    select.value = selected;
    const signature = JSON.stringify([rows, smsIds, audioIds, audioDurations]);
    if (signature === logSignature) return;
    logSignature = signature;
    logRows = rows;
    logSmsIds = smsIds;
    logAudioIds = audioIds;
    logAudioDurations = audioDurations;
    renderLogRows();
}

const logCoordinateColumn = 4;
const logRssiColumn = 11;
const logColumnsStorageKey = "rescuetrack-log-columns";
const distanceFormat = new Intl.NumberFormat("it-IT", {maximumFractionDigits: 3});
const azimuthFormat = new Intl.NumberFormat("it-IT", {maximumFractionDigits: 1});
const audioSecondsFormat = new Intl.NumberFormat("it-IT", {minimumIntegerDigits: 2, maximumFractionDigits: 3});

function c2Measurements(coordinates) {
    if (!c2Position || !coordinates) return ["", ""];
    const position = coordinates.split(",").map(Number);
    const distance = map.distance(c2Position, position);
    const radians = Math.PI / 180;
    const lat1 = c2Position[0] * radians;
    const lat2 = position[0] * radians;
    const deltaLongitude = (position[1] - c2Position[1]) * radians;
    const east = Math.sin(deltaLongitude) * Math.cos(lat2);
    const north = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(deltaLongitude);
    const bearing = (Math.atan2(east, north) / radians + 360) % 360;
    const azimuth = Math.hypot(east, north) > 1e-12 ? azimuthFormat.format((Math.round(bearing * 10) % 3600) / 10) : "";
    return [distanceFormat.format(distance / 1000), azimuth];
}

function renderMobileLog() {
    const openCards = new Set([...mobileLog.querySelectorAll("details[open]")].map(card => card.dataset.key));
    const active = document.activeElement;
    const activeCard = active.closest("#mobile-log details");
    const fragment = document.createDocumentFragment();
    let focus;
    for (const [index, row] of logRows.entries()) {
        const [kind, received, radioId, operator] = row;
        const smsId = logSmsIds[index];
        const audioId = logAudioIds[index];
        const unread = smsId && !readSms.has(smsId);
        const item = element("li");
        if (unread) item.className = "sms-unread";
        const card = element("details");
        card.dataset.key = smsId || audioId || JSON.stringify(row);
        card.open = openCards.has(card.dataset.key);
        const identity = [operator, radioId && `ID ${radioId}`].filter(Boolean).join(" · ");
        const heading = element("summary", [kind, identity, unread && "Da leggere"].filter(Boolean).join(" · "));
        if (received) {
            const time = element("span", received);
            time.className = "log-card-time";
            heading.append(time);
        }
        const values = element("dl");
        for (const [field, value] of [...row, ...c2Measurements(row[logCoordinateColumn])].entries()) {
            if (field <= 3 || !value) continue;
            values.append(element("dt", logColumnLabels[field]), element("dd", value));
        }
        card.append(heading);
        if (values.childElementCount) card.append(values);
        const actions = element("div");
        actions.className = "log-card-actions";
        if (unread) {
            const read = element("button", "Segna come letto");
            read.type = "button";
            read.className = "sms-status";
            read.dataset.readSms = smsId;
            actions.append(read);
        }
        if (audioId) {
            const play = element("button", "▶ Play");
            play.type = "button";
            play.dataset.recording = audioId;
            play.setAttribute("aria-label", "Riproduci chiamata");
            actions.append(play);
        }
        if (actions.childElementCount) card.append(actions);
        if (activeCard?.dataset.key === card.dataset.key) {
            focus = active.dataset.recording ? actions.querySelector("[data-recording]") : heading;
        }
        item.append(card);
        fragment.append(item);
    }
    if (!logRows.length) fragment.append(element("li", "Nessuna comunicazione."));
    mobileLog.replaceChildren(fragment);
    focus?.focus({preventScroll: true});
}

function renderLogRows() {
    if (mobileLayout.matches) {
        renderMobileLog();
        return;
    }

    const focusedSms = document.activeElement?.closest("#log tr[data-sms-id]")?.dataset.smsId;
    const focusedAudio = document.activeElement?.dataset.recording;
    let focusedButton;
    const fragment = document.createDocumentFragment();
    const smsColumn = visibleLogColumns.some(({index}) => index === 0) ? 0 : visibleLogColumns[0]?.index;
    for (const [rowIndex, row] of logRows.entries()) {
        const tr = document.createElement("tr");
        const smsId = logSmsIds[rowIndex];
        const audioId = logAudioIds[rowIndex];
        const unread = smsId && !readSms.has(smsId);
        if (smsId) {
            tr.dataset.smsId = smsId;
            tr.classList.add("sms-row");
            tr.classList.toggle("sms-unread", unread);
        }
        const values = visibleLogColumns.some(({index}) => index >= row.length)
            ? [...row, ...c2Measurements(row[logCoordinateColumn])] : row;
        for (const {index} of visibleLogColumns) {
            const cell = element("td", values[index] || (index === logRssiColumn ? "N/D" : "—"));
            if (smsId && index === smsColumn) {
                const status = element(unread ? "button" : "span", unread ? "SMS · Da leggere" : "SMS");
                status.className = "sms-status";
                if (unread) {
                    status.type = "button";
                    status.title = "Segna come letto";
                    status.setAttribute("aria-label", "SMS · Segna come letto");
                }
                if (smsId === focusedSms) {
                    if (!unread) status.tabIndex = -1;
                    focusedButton = status;
                }
                if (index === 0) cell.textContent = "";
                cell.prepend(status);
            }
            if (audioId && index === smsColumn) {
                const play = element("button", "▶");
                play.type = "button";
                play.dataset.recording = audioId;
                play.title = "Riproduci chiamata";
                play.setAttribute("aria-label", "Riproduci chiamata");
                if (audioId === focusedAudio) focusedButton = play;
                cell.append(" ", play);
                const duration = logAudioDurations[rowIndex];
                if (duration != null) {
                    const minutes = Math.floor(duration / 60000);
                    const seconds = audioSecondsFormat.format((duration % 60000) / 1000);
                    cell.append(" ", element("span", `${minutes}:${seconds}`));
                }
            }
            tr.append(cell);
        }
        fragment.append(tr);
    }
    log.replaceChildren(fragment);
    focusedButton?.focus({preventScroll: true});
}

function closeCallPlayer() {
    callPlayer.pause();
    callPlayer.removeAttribute("src");
    callPlayer.load();
    callPlayback.hidden = true;
}

$("#close-call-player").addEventListener("click", closeCallPlayer);

async function playRecording(audioId) {
    callPlayer.src = "/api/recordings/" + audioId;
    callPlayback.hidden = false;
    try {
        await callPlayer.play();
    } catch (error) {
        if (error.name !== "AbortError") sessionStatus.textContent = "Registrazione non riproducibile.";
    }
}

function markSmsRead(smsId) {
    readSms.add(smsId);
    readSms = new Set([...readSms].filter(id => Object.hasOwn(smsSenders, id)));
    localStorage.setItem(readSmsKey, JSON.stringify([...readSms]));
    renderLogRows();
    updateSmsBadges();
}

log.addEventListener("click", event => {
    const audioId = event.target.closest("button[data-recording]")?.dataset.recording;
    if (audioId) {
        playRecording(audioId);
        return;
    }
    const smsId = event.target.closest("tr.sms-unread")?.dataset.smsId;
    if (smsId) markSmsRead(smsId);
});

mobileLog.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (button?.dataset.recording) playRecording(button.dataset.recording);
    if (button?.dataset.readSms) markSmsRead(button.dataset.readSms);
});

window.addEventListener("storage", event => {
    if (event.key !== readSmsKey) return;
    readSms = new Set(JSON.parse(event.newValue ?? "[]"));
    renderLogRows();
    updateSmsBadges();
});

function configureLogColumns(headers) {
    const labels = logColumnLabels = [...headers, "Distanza da CCR (km)", "Azimut da CCR (°)"];
    const headingTips = {
        "Distanza da CCR (km)": "Distanza in linea d’aria dal CCR",
        "Azimut da CCR (°)": "Direzione dal CCR, misurata in senso orario dal nord geografico",
    };
    const defaultHidden = [...headers.slice(logCoordinateColumn + 1, logRssiColumn + 1), "Slot"];
    const savedHidden = localStorage.getItem(logColumnsStorageKey)?.split("|");
    const hidden = new Set(savedHidden?.map(label =>
        label.replace(/^((?:Distanza|Azimut) da )C2(?= \()/, "$1CCR")
    ) ?? defaultHidden);
    if (labels.every(label => hidden.has(label))) hidden.delete(labels[0]);
    const options = $("#log-column-options");
    options.replaceChildren();
    const groups = [
        ["Rapporto", [0, 1, 2, 3, 12, 13, 14]], ["GPS", [4, 5, 6, 7, 8]],
        ["Segnale", [9, 10, 11]], ["CCR", [headers.length, headers.length + 1]],
    ];
    const columns = [];
    for (const [title, indices] of groups) {
        const group = element("fieldset");
        group.append(element("legend", title));
        for (const index of indices) {
            const name = labels[index];
            const label = element("label", name);
            const checkbox = element("input");
            checkbox.type = "checkbox";
            checkbox.checked = !hidden.has(name);
            label.prepend(checkbox);
            group.append(label);
            columns.push({name, index, checkbox});
        }
        options.append(group);
    }
    columns.sort((first, second) => first.index - second.index);

    function update() {
        visibleLogColumns = columns.filter(({checkbox}) => checkbox.checked);
        for (const {checkbox} of columns) {
            checkbox.disabled = checkbox.checked && visibleLogColumns.length === 1;
        }
        $("#log-headings").replaceChildren(...visibleLogColumns.map(({name}) => {
            const heading = element("th", name);
            if (Object.hasOwn(headingTips, name)) heading.title = headingTips[name];
            return heading;
        }));
        renderLogRows();
    }

    function persist() {
        const hidden = columns.filter(({checkbox}) => !checkbox.checked).map(({name}) => name);
        localStorage.setItem(logColumnsStorageKey, hidden.join("|"));
        update();
    }
    options.onchange = persist;
    $("#reset-log-columns").onclick = () => {
        for (const {name, checkbox} of columns) checkbox.checked = !defaultHidden.includes(name);
        persist();
    };
    update();
    $("#configure-log").disabled = false;
}

$("#configure-log").addEventListener("click", () => $("#log-columns-dialog").showModal());

let catalogRevisions;
let catalogEditorRevision;
let configuredFrequency;
let nextCatalogRow = 0;
const startupChannel = $("#startup-channel");
const autoListen = $("#auto-listen");
const profileSearch = $("#profile-search");
const catalogForm = $("#catalog-form");

function showCatalog(records, revisions) {
    catalogRevisions = revisions;
    if (catalogs && JSON.stringify(catalogs) === JSON.stringify(records)) return;
    catalogs = records;
    const selection = channel.value;
    channel.replaceChildren(new Option("Frequenza manuale", ""), ...records.channels.map(
        item => new Option(`${item.name} · ${item.frequency} Hz`, item.frequency),
    ));
    channel.value = [...channel.options].some(option => option.value === selection) ? selection : "";
    updateFrequencyField();
}

const fields = {
    channels: [
        ["name", "Nome", "text"], ["frequency", "Frequenza (Hz)", "number"], ["notes", "Note", "textarea"],
    ],
    profiles: [
        ["radio_id", "ID radio", "number"], ["name", "Nome", "text"], ["notes", "Note", "textarea"],
        ["icon", "Icona", ["Radio", "Squadra", "Veicolo", "Base"]], ["color", "Colore", "color"],
    ],
};

function addRecord(record = {}) {
    const row = element("fieldset", "");
    for (const [key, caption, type] of fields[editor]) {
        const label = element("label", caption);
        let input;
        if (Array.isArray(type)) {
            input = document.createElement("select");
            input.append(...type.map(value => new Option(value, value)));
        } else if (type === "textarea") {
            input = document.createElement("textarea");
            input.rows = 2;
            input.maxLength = 2000;
        } else {
            input = document.createElement("input");
            input.type = type;
            if (type === "number") {
                input.min = 1;
                input.step = 1;
                input.max = key === "frequency" ? 4294967295 : 16777215;
            }
            if (type === "text") input.maxLength = 200;
        }
        input.name = key;
        input.required = key !== "notes";
        input.value = record[key] ?? (Array.isArray(type) ? type[0] : key === "color" ? "#247cb6" : "");
        label.append(input);
        row.append(label);
    }
    let entry = row;
    if (editor === "profiles") {
        entry = element("details");
        entry.className = "profile-entry";
        const summary = element("summary");
        const updateSummary = () => {
            const id = row.querySelector('[name="radio_id"]').value;
            const name = row.querySelector('[name="name"]').value.trim();
            summary.textContent = [name, id].filter(Boolean).join(" · ") || "Nuova radio";
        };
        entry.append(summary, row);
        row.addEventListener("input", updateSummary);
        updateSummary();
        const symbol = row.querySelector('[name="icon"]');
        const color = row.querySelector('[name="color"]');
        const preview = element("span", "");
        preview.className = "icon-preview";
        symbol.before(preview);
        preview.append(symbol);
        const updatePreview = () => {
            preview.querySelector("svg")?.remove();
            preview.prepend(radioIcon(symbol.value, color.value));
        };
        symbol.addEventListener("change", updatePreview);
        color.addEventListener("input", updatePreview);
        updatePreview();
    }
    entry.dataset.row = String(++nextCatalogRow);
    const remove = element("button", "Rimuovi");
    remove.type = "button";
    remove.addEventListener("click", () => {
        entry.remove();
        updateCatalogEditor();
        $("#add-record").focus();
    });
    row.append(remove);
    const nameInput = row.querySelector('[name="name"]');
    nameInput.pattern = ".*\\S.*";
    nameInput.title = "Inserisci un nome con almeno un carattere diverso da uno spazio.";
    catalogRows.append(entry);
    return entry;
}

function updateCatalogEditor() {
    const rows = [...catalogRows.children];
    const profiles = editor === "profiles";
    const key = profiles ? "radio_id" : "frequency";
    const inputs = rows.map(row => row.querySelector(`[name="${key}"]`));
    const counts = new Map();
    for (const {valueAsNumber} of inputs) {
        if (Number.isFinite(valueAsNumber)) counts.set(valueAsNumber, (counts.get(valueAsNumber) ?? 0) + 1);
    }
    for (const [index, input] of inputs.entries()) {
        const duplicate = counts.get(input.valueAsNumber) > 1;
        const message = duplicate ? `${profiles ? "ID radio duplicato" : "Frequenza duplicata"}: ${input.value}.` : "";
        input.setCustomValidity(message);
        const errorId = `catalog-row-${rows[index].dataset.row}-error`;
        let error = document.getElementById(errorId);
        if (!error) {
            error = element("small");
            error.id = errorId;
            error.className = "field-error";
            input.after(error);
            input.setAttribute("aria-describedby", errorId);
        }
        error.textContent = message;
        if (duplicate) input.setAttribute("aria-invalid", "true");
        else input.removeAttribute("aria-invalid");
    }
    if (profiles) {
        const query = profileSearch.value.trim().toLocaleLowerCase("it");
        for (const row of rows) {
            row.hidden = query !== "" && !row.querySelector("summary").textContent.toLocaleLowerCase("it").includes(query);
        }
        $("#profile-no-results").hidden = !query || rows.some(row => !row.hidden);
    } else {
        const selection = startupChannel.value;
        const configured = configuredFrequency == null ? "" : ` · ${configuredFrequency} Hz`;
        startupChannel.replaceChildren(new Option("Frequenza da configurazione" + configured, ""),
            ...rows.filter(row => Number.isFinite(row.querySelector('[name="frequency"]').valueAsNumber) || row.dataset.row === selection).map(row => {
                const name = row.querySelector('[name="name"]').value.trim() || "Canale senza nome";
                return new Option(`${name} · ${row.querySelector('[name="frequency"]').value} Hz`, row.dataset.row);
            }));
        startupChannel.value = [...startupChannel.options].some(option => option.value === selection) ? selection : "";
    }
}

function defaultFrequencyDraft() {
    const row = [...catalogRows.children].find(entry => entry.dataset.row === startupChannel.value);
    return row?.querySelector('[name="frequency"]').valueAsNumber ?? null;
}

function selectDefaultFrequency(value) {
    const row = [...catalogRows.children].find(entry => entry.querySelector('[name="frequency"]').valueAsNumber === value);
    startupChannel.value = row?.dataset.row ?? "";
    if (startupChannel.selectedIndex === -1) startupChannel.value = "";
}

function openCatalog(key, title, radioId) {
    if (!canEditCatalog || !catalogs) return;
    editor = key;
    catalogEditorRevision = catalogRevisions[key];
    $("#catalog-title").textContent = title;
    catalogRows.replaceChildren();
    profileSearch.value = "";
    catalogError.removeAttribute("data-imported");
    catalogError.textContent = "";
    $("#default-frequency-option").hidden = key !== "channels";
    $("#auto-listen-option").hidden = key !== "channels";
    $("#profile-search-option").hidden = key !== "profiles";
    $("#profile-no-results").hidden = true;
    catalogs[key].forEach(addRecord);
    updateCatalogEditor();
    if (key === "channels") {
        selectDefaultFrequency(catalogs.default_frequency);
        autoListen.checked = catalogs.auto_listen === true;
    }
    openEditor(catalogDialog);
    if (key === "profiles" && radioId !== undefined) {
        let row = [...catalogRows.children].find(entry =>
            entry.querySelector('[name="radio_id"]').valueAsNumber === radioId);
        if (row) profileSearch.value = String(radioId);
        else row = addRecord({radio_id: radioId});
        updateCatalogEditor();
        row.open = true;
        row.querySelector('[name="name"]').focus();
    }
}

function savedView() {
    try {
        const view = JSON.parse(localStorage.getItem("rescuetrack-view:" + provider.value));
        return view?.cacheKey && view.cacheKey !== sources.get(provider.value)?.cacheKey ? null : view;
    } catch {
        return null;
    }
}

function showMapControls() {
    const source = sources.get(provider.value);
    const running = Boolean(mapJob.running);
    let downloadHint = "";
    if (running) downloadHint = "Attendi la fine del download in corso";
    else if (localOnly.checked) downloadHint = "Disattiva Solo mappe locali per scaricare";
    else if (!source?.download) downloadHint = "Configura una fonte autorizzata in Gestione provider";
    else if (!source.cacheMb) downloadHint = "Imposta una cache maggiore di 0 MB in Gestione provider";
    else if (map.getZoom() < 12) downloadHint = "Aumenta lo zoom almeno a 12";
    downloadMap.disabled = Boolean(downloadHint);
    downloadMap.parentElement.title = downloadHint;
    cancelMap.hidden = !running;
    restoreMap.disabled = !savedView();
    if (running) mapStatus.textContent = `Tasselli ${mapJob.done}/${mapJob.total}`;
    else if (localOnly.checked && missingTiles.size) mapStatus.textContent = "Tasselli locali mancanti";
    else mapStatus.textContent = mapJob.message || (localOnly.checked ? "Solo mappe locali" : "");
}

function mapTiles(source, onMissing = () => {}) {
    const cacheOnly = localOnly.checked;
    const attribution = element(source.attributionUrl ? "a" : "span", source.attribution);
    if (source.attributionUrl) attribution.href = source.attributionUrl;
    const LocalTileLayer = L.TileLayer.extend({
        createTile(coords, done) {
            const tile = document.createElement("img");
            tile.alt = "";
            tile.onload = () => done(null, tile);
            tile.onerror = () => {
                if (!tile.isConnected) return;
                if (cacheOnly || localOnly.checked) {
                    tile.classList.add("missing-tile");
                    onMissing(tile);
                    tile.onerror = null;
                    tile.src = blankTile;
                    return;
                }
                tile.onerror = () => done(new Error("Tassello non disponibile"), tile);
                tile.src = L.Util.template(source.online, {...coords, s: "abc"[(coords.x + coords.y) % 3]});
            };
            tile.src = `/tiles/${source.key}/${coords.z}/${coords.x}/${coords.y}`;
            return tile;
        },
    });
    return new LocalTileLayer("", {maxZoom: source.maxZoom, attribution: attribution.outerHTML});
}

function updateTileLayer() {
    const source = sources.get(provider.value);
    if (!source) return;
    if (tileLayer) tileLayer.remove();
    missingTiles = new Set();
    map.setMaxZoom(source.maxZoom);
    tileLayer = mapTiles(source, tile => {
        missingTiles.add(tile);
        showMapControls();
    });
    tileLayer.on("tileunload tileabort", ({tile}) => {
        if (missingTiles.delete(tile)) showMapControls();
    });
    tileLayer.addTo(map);
    showMapControls();
}

function showProviders(records) {
    const signature = JSON.stringify(records);
    if (providersSignature === signature) return;
    providersSignature = signature;
    const defaultKey = records.find(source => source.isDefault)?.key;
    const previousDefault = [...sources.values()].find(source => source.isDefault)?.key;
    const selected = previousDefault === defaultKey ? provider.value : defaultKey;
    sources = new Map(records.map(source => [source.key, source]));
    provider.replaceChildren(...records.map(source => new Option(source.name, source.key)));
    if (sources.has(selected)) provider.value = selected;
    else if (sources.has(defaultKey)) provider.value = defaultKey;
    updateTileLayer();
}

function showMapJob(job) {
    if (mapJob.revision !== undefined && job.revision !== mapJob.revision) {
        if (mapViewPending && job.message === "Mappa pronta offline") {
            localStorage.setItem("rescuetrack-view:" + mapViewPending.provider, JSON.stringify(mapViewPending));
        }
        mapViewPending = undefined;
        tileLayer?.redraw();
    }
    mapJob = job;
    showMapControls();
}

async function fetchResponse(path, options = {}) {
    const headers = new Headers(options.headers);
    headers.set("X-RescueTrack-Session", sessionBinding);
    const response = await fetch(path, {...options, headers});
    if (response.status === 401) {
        window.location.replace("/login");
        throw new Error("Autenticazione richiesta");
    }
    if (!response.ok) {
        const error = await response.json();
        if (response.status === 409 && error.code === "session_changed") window.location.replace("/");
        throw new Error(error.error);
    }
    return response;
}

async function request(path, options) {
    return (await fetchResponse(path, options)).json();
}

function postOptions(body, extraHeaders = {}) {
    const upload = body instanceof File;
    return {
        method: "POST",
        headers: {"X-RescueTrack": "1", "Content-Type": upload ? "application/octet-stream" : "application/json", ...extraHeaders},
        body: upload ? body : JSON.stringify(body),
    };
}

function filterQuery() {
    return new URLSearchParams(new FormData(filters));
}

function updateFrequencyField() {
    $("#manual-frequency").hidden = Boolean(channel.value);
    const selected = catalogs?.channels.find(item => String(item.frequency) === channel.value);
    $("#mobile-channel").textContent = selected?.name ?? (frequency.value ? `${frequency.value} Hz` : "");
}

function showReceiverStatus(state, detail = "") {
    const label = receiverStates[state]?.[0] ?? "Stato del ricevitore non disponibile";
    if (status.textContent !== label) status.textContent = label;
    if (receiverStatusDetail.textContent !== detail) receiverStatusDetail.textContent = detail;
}

function showState(state) {
    const current = state?.state;
    const idle = current === "stopped" || current === "error";
    start.hidden = Boolean(state && !idle);
    stop.hidden = !start.hidden;
    start.disabled = channel.disabled = frequency.disabled = busy || !idle || state?.checkingDevices || diagnosing;
    stop.disabled = busy || !["starting", "active", "retrying"].includes(current);
    $("#new-session").disabled = $("#export-session").disabled = busy || !state;
    const record = $("#record-audio");
    const recording = Boolean(state?.recording);
    record.disabled = busy || !state || current === "stopping" || state.checkingDevices;
    record.setAttribute("aria-pressed", String(recording));
    record.textContent = recording ? "Interrompi registrazione" : "Registra audio";
    $("#edit-channels").disabled = $("#edit-profiles").disabled = !state;

    updateReceiverControls();
    const toolbar = $("header");
    if (toolbar.dataset.state === (current ?? "")) return;
    toolbar.dataset.state = current ?? "";
    const [, label, symbol] = receiverStates[current] ?? receiverStates.stopped;
    const control = idle || !state ? start : stop;
    control.querySelector("span").textContent = label;
    control.querySelector("svg")?.remove();
    control.prepend(radioIcon(symbol, "currentColor"));
}

function closeMenu() {
    menu.querySelector("summary").focus();
    menu.open = false;
}

menu.querySelector("nav").addEventListener("click", event => {
    if (event.target.closest("button:enabled, a")) closeMenu();
}, {capture: true});
document.addEventListener("pointerdown", event => {
    if (!menu.contains(event.target)) menu.open = false;
});
menu.addEventListener("keydown", event => {
    if (event.key === "Escape" && menu.open) {
        event.preventDefault();
        closeMenu();
    }
});

const theme = $("#theme");
theme.value = localStorage.getItem("rescuetrack-theme") === "light" ? "light" : "dark";
document.documentElement.dataset.theme = theme.value;
theme.addEventListener("change", () => {
    document.documentElement.dataset.theme = theme.value;
    localStorage.setItem("rescuetrack-theme", theme.value);
});
$("#appearance").addEventListener("click", () => $("#appearance-dialog").showModal());
$("#close-appearance").addEventListener("click", () => $("#appearance-dialog").close());
$("#about").addEventListener("click", () => $("#about-dialog").showModal());
$("#close-about").addEventListener("click", () => $("#about-dialog").close());

function confirmAction(title, message, action, {offerDiscard = false} = {}) {
    $("#confirm-title").textContent = title;
    const body = $("#confirm-message");
    body.replaceChildren(message);
    $("#accept-confirm").textContent = action;
    $("#discard-session").hidden = !offerDiscard;
    confirmDialog.returnValue = "";
    confirmDialog.showModal();
    return new Promise(resolve => {
        confirmDialog.addEventListener("close", () => resolve(offerDiscard ? confirmDialog.returnValue : confirmDialog.returnValue === "yes"), {once: true});
    });
}
$("#discard-session").addEventListener("click", () => confirmDialog.close("discard"));
$("#cancel-confirm").addEventListener("click", () => confirmDialog.close());
$("#accept-confirm").addEventListener("click", () => confirmDialog.close("yes"));

const editorStates = new WeakMap();

function editorSnapshot(dialog) {
    return JSON.stringify([...dialog.querySelectorAll("input[name], select[name], textarea[name]")].map(input =>
        [input.closest("fieldset[data-key]")?.dataset.key, input.name,
         ["checkbox", "radio"].includes(input.type) ? input.checked : input.value]));
}

function updateEditorNotice(dialog) {
    const state = editorStates.get(dialog);
    state.notice.hidden = state.initial === editorSnapshot(dialog);
}

function openEditor(dialog) {
    const state = editorStates.get(dialog);
    state.opener = document.activeElement;
    state.initial = editorSnapshot(dialog);
    updateEditorNotice(dialog);
    dialog.showModal();
}

function showDialogError(target, message) {
    target.textContent = message;
    target.tabIndex = -1;
    target.focus();
}

for (const dialog of document.querySelectorAll("dialog:has(form):not(#users-dialog)")) {
    const notice = element("span", "Modifiche da salvare");
    notice.className = "draft-notice";
    notice.setAttribute("role", "status");
    dialog.querySelector(".dialog-actions").prepend(notice);
    editorStates.set(dialog, {notice});
    dialog.addEventListener("input", () => updateEditorNotice(dialog));
    dialog.addEventListener("change", () => updateEditorNotice(dialog));
    dialog.addEventListener("click", () => updateEditorNotice(dialog));
    const cancel = async () => {
        if (dialog.dataset.pending || confirmDialog.open || dialog.inert) return;
        const state = editorStates.get(dialog);
        if (state.initial !== editorSnapshot(dialog) &&
            !await confirmAction("Modifiche da salvare", "Vuoi scartare le modifiche a questa finestra?",
                                 "Scarta modifiche")) return;
        dialog.close();
    };
    dialog.querySelector("[data-cancel-editor]").addEventListener("click", cancel);
    dialog.addEventListener("keydown", event => {
        if (event.key === "Escape") {
            event.preventDefault();
            cancel();
        }
    });
    dialog.addEventListener("cancel", event => {
        if (event.cancelable) {
            event.preventDefault();
            cancel();
        }
    });
    dialog.addEventListener("close", () => {
        const {opener} = editorStates.get(dialog);
        if (opener?.isConnected) opener.focus({preventScroll: true});
        else {
            const replacement = opener?.id && document.getElementById(opener.id);
            (replacement || menu.querySelector("summary")).focus({preventScroll: true});
        }
    });
}

function showAccessPresence(data) {
    const count = data?.onlineCount;
    $("#online-count").textContent = count ?? "–";
    $("#accesses").setAttribute("aria-label", count === undefined
        ? "Client online e registro accessi" : `Client online: ${count}. Apri il registro accessi`);
    if (!accessDialog.open || (data && !data.onlineClients)) return;
    const clients = data?.onlineClients;
    const signature = JSON.stringify(clients ?? null);
    if (signature === onlineSignature) return;
    onlineSignature = signature;
    const items = (clients?.length ? clients.map(({username, ip}) => `${username ?? "Accesso locale"} · ${ip}`)
        : [clients ? "Nessun client online." : "Stato non disponibile."]).map(label => {
        const item = document.createElement("li");
        item.textContent = label;
        return item;
    });
    $("#online-clients").replaceChildren(...items);
}

async function loadAccessHistory(before = null) {
    accessRequest?.abort();
    const controller = new AbortController();
    accessRequest = controller;
    const older = $("#access-older");
    const status = $("#access-status");
    older.disabled = true;
    status.textContent = "Caricamento…";
    try {
        const path = before === null ? "/api/accesses" : `/api/accesses?before=${before}`;
        const data = await request(path, {signal: controller.signal});
        if (controller.signal.aborted) return;
        const rows = data.entries.map(({started, username, ip}) => {
            const row = document.createElement("tr");
            for (const value of [new Date(started).toLocaleString(), username ?? "Accesso locale", ip]) {
                row.insertCell().textContent = value;
            }
            return row;
        });
        $("#access-history").replaceChildren(...rows);
        accessBefore = data.before;
        status.textContent = rows.length ? "" : "Nessun accesso registrato.";
    } catch (error) {
        if (!controller.signal.aborted) status.textContent = error.message;
    } finally {
        if (!controller.signal.aborted) older.disabled = accessBefore == null;
    }
}

$("#accesses").addEventListener("click", async () => {
    onlineSignature = undefined;
    $("#online-clients").innerHTML = "<li>Caricamento…</li>";
    $("#access-history").replaceChildren();
    accessBefore = null;
    accessDialog.showModal();
    await refresh();
    if (accessDialog.open) loadAccessHistory();
});
$("#access-latest").addEventListener("click", () => loadAccessHistory());
$("#access-older").addEventListener("click", () => loadAccessHistory(accessBefore));
accessDialog.addEventListener("close", () => {
    if (!accessDialog.open) accessRequest?.abort();
});

async function refresh() {
    window.clearTimeout(nextRefresh);
    const number = ++requestNumber;
    const query = filterQuery();
    $("#mobile-filters").textContent = [...query.values()].some(Boolean) ? "Filtri attivi" : "Filtri";
    $("#export-log").href = "/export/log.csv?" + query;
    if (revision !== undefined) query.set("revision", revision);
    if (accessDialog.open) query.set("online", "1");
    try {
        const data = await request("/api/state?" + query, {
            headers: {"X-RescueTrack-Client": accessClient},
        });
        if (number !== requestNumber) return;
        showAccountPermissions(data);
        showAccessPresence(data);
        showCatalog(data.catalog, data.catalogRevisions);
        if (revision === undefined && !frequency.value && data.frequency !== null) {
            frequency.value = data.frequency;
            if ([...channel.options].some(option => option.value === frequency.value)) {
                channel.value = frequency.value;
                updateFrequencyField();
            }
        }
        if (data.radios) showRadios(data.radios);
        updateFrequencyField();
        revision = data.revision;
        smsSenders = data.sms;
        if (latestState && latestState.sessionId !== data.sessionId) {
            closeCallPlayer();
        }
        showLog(data.log, data.kinds, data.logSmsIds, data.logAudioIds, data.logAudioDurationsMs);
        updateSmsBadges();
        showProviders(data.providers);
        showMapJob(data.mapJob);
        latestState = data;
        showState(data);
        const detail = commandError || data.message
            || (data.state === "stopped" && !start.disabled ? "Premi START per iniziare la ricezione DMR." : "");
        showReceiverStatus(data.state, detail);
        refreshDecoderLog();
    } catch (error) {
        if (number !== requestNumber) return;
        showAccessPresence();
        status.textContent = "Connessione al server persa";
        receiverStatusDetail.textContent = error.message;
        latestState = undefined;
        showState(undefined);
        revision = undefined;
    } finally {
        if (number === requestNumber) nextRefresh = window.setTimeout(refresh, 1000);
    }
}

async function command(path, body = {}, errorTarget = null, {headers, filename} = {}) {
    if (busy) return false;
    busy = true;
    const dialog = errorTarget?.closest("dialog");
    if (dialog) {
        dialog.dataset.pending = "true";
        dialog.querySelectorAll("input, select, textarea, button").forEach(control => control.inert = true);
        dialog.setAttribute("aria-busy", "true");
    }
    let failure;
    commandError = "";
    showState(latestState);
    try {
        const options = postOptions(body, headers);
        if (filename) await downloadFile(path, filename, options);
        else await request(path, options);
        return true;
    } catch (error) {
        if (errorTarget) failure = error.message;
        else commandError = error.message;
        return false;
    } finally {
        busy = false;
        if (dialog) {
            delete dialog.dataset.pending;
            dialog.querySelectorAll("input, select, textarea, button").forEach(control => control.inert = false);
            dialog.removeAttribute("aria-busy");
        }
        if (failure) showDialogError(errorTarget, failure);
        refresh();
    }
}

channel.addEventListener("change", () => {
    if (channel.value) frequency.value = channel.value;
    updateFrequencyField();
});
frequency.addEventListener("input", () => {
    if (frequency.value !== channel.value) channel.value = "";
    updateFrequencyField();
});
$("#receiver").addEventListener("submit", event => {
    event.preventDefault();
    command("/api/start", {frequency: Number(frequency.value)});
});
stop.addEventListener("click", async () => {
    if (mobileLayout.matches && !await confirmAction("Ferma ricevitore",
        "La ricezione DMR sul server verrà interrotta.", "Ferma ricevitore")) return;
    if (!stop.disabled) command("/api/stop");
});
filters.addEventListener("input", refresh);
filters.addEventListener("reset", () => window.setTimeout(refresh, 0));
filters.addEventListener("submit", event => { event.preventDefault(); refresh(); });
$("#edit-channels").addEventListener("click", () => openCatalog("channels", "Gestione canali"));
$("#edit-profiles").addEventListener("click", () => openCatalog("profiles", "Anagrafica ID"));

function showAccountPermissions(data) {
    const accountName = data.username ?? "Accesso locale";
    const username = $("#console-username");
    if (username.textContent !== accountName) {
        username.textContent = accountName;
        username.title = accountName;
    }
    $("#console-account").hidden = false;
    $("#logout").hidden = data.username == null;
    const mayEdit = data.role === "admin";
    if (canEditCatalog !== mayEdit) closeRowActions();
    canEditCatalog = mayEdit;
    $("#edit-channels").hidden = $("#edit-profiles").hidden = !mayEdit;
    $("#edit-users").hidden = !data.manageUsers;
    if (!mayEdit && catalogDialog.open) catalogDialog.close();
    if (!data.manageUsers && usersDialog.open) usersDialog.close();
}

$("#logout").addEventListener("click", async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
        await request("/api/logout", postOptions({}));
        window.location.replace("/login");
    } catch (error) {
        button.disabled = false;
        commandError = error.message;
        refresh();
    }
});
window.addEventListener("pageshow", event => {
    if (event.persisted) refresh();
});

const userAccount = $("#user-account");
const newUsername = $("#new-username");
const userRole = $("#user-role");
const userPassword = $("#user-password");
const usersStatus = $("#users-status");
let currentUsername;
let usersBusy = false;

function showSelectedAccount() {
    const creating = !userAccount.value;
    $("#new-user-field").hidden = !creating;
    newUsername.required = userPassword.required = creating;
    userRole.value = userAccount.selectedOptions[0]?.dataset.role ?? "user";
    userPassword.value = "";
    $("#user-password-label").textContent = creating ? "Password" : "Nuova password";
    $("#save-user").textContent = creating ? "Crea utente" : "Salva ruolo";
    $("#reset-user-password").hidden = $("#delete-user").hidden = creating;
    usersStatus.textContent = "";
}

async function loadUsers(selected = "") {
    const data = await request("/api/users");
    currentUsername = data.username;
    const add = new Option("Nuovo utente", "");
    userAccount.replaceChildren(add, ...data.users.map(({username, role}) => {
        const label = role === "admin" ? "Amministratore" : "Utente";
        const option = new Option(`${username} · ${label}`, username);
        option.dataset.role = role;
        return option;
    }));
    userAccount.value = data.users.some(user => user.username === selected) ? selected : "";
    showSelectedAccount();
}

async function updateUsers(action, username, fields = {}) {
    if (usersBusy) return;
    usersBusy = true;
    usersStatus.textContent = "";
    const controls = usersDialog.querySelectorAll("input, select, button");
    controls.forEach(control => control.inert = true);
    try {
        await request(`/api/users/${action}`, postOptions({username, ...fields}));
        if (action === "add") newUsername.value = "";
        userPassword.value = "";
        if (username === currentUsername && (action === "delete" || action === "passwd"
            || (action === "role" && fields.role === "user"))) {
            usersDialog.close();
            refresh();
            return;
        }
        await loadUsers(username);
        usersStatus.textContent = "Modifiche salvate.";
    } catch (error) {
        showDialogError(usersStatus, error.message);
    } finally {
        controls.forEach(control => control.inert = false);
        usersBusy = false;
    }
}

$("#edit-users").addEventListener("click", async () => {
    closeMenu();
    try {
        await loadUsers();
        if (!$("#edit-users").hidden && !usersDialog.open) usersDialog.showModal();
    } catch (error) {
        commandError = error.message;
        refresh();
    }
});
userAccount.addEventListener("change", showSelectedAccount);
usersDialog.addEventListener("cancel", event => {
    if (usersBusy) event.preventDefault();
});
usersDialog.addEventListener("close", () => {
    newUsername.value = userPassword.value = "";
    menu.querySelector("summary").focus();
});
$("#users-form").addEventListener("submit", event => {
    event.preventDefault();
    if (userAccount.value) {
        updateUsers("role", userAccount.value, {role: userRole.value});
    } else {
        updateUsers("add", newUsername.value.trim(), {role: userRole.value, password: userPassword.value});
    }
});
userPassword.addEventListener("keydown", event => {
    if (event.key === "Enter" && userAccount.value) {
        event.preventDefault();
        $("#reset-user-password").click();
    }
});
$("#reset-user-password").addEventListener("click", () => {
    if (!userPassword.value) {
        showDialogError(usersStatus, "Inserisci la nuova password.");
        return;
    }
    updateUsers("passwd", userAccount.value, {password: userPassword.value});
});
$("#delete-user").addEventListener("click", async () => {
    const username = userAccount.value;
    if (await confirmAction("Elimina utente", `Vuoi eliminare l’account ${username}?`, "Elimina")) {
        updateUsers("delete", username);
    }
});
$("#add-record").addEventListener("click", () => {
    profileSearch.value = "";
    const row = addRecord();
    if (editor === "profiles") row.open = true;
    updateCatalogEditor();
    row.querySelector("input").focus();
});
catalogRows.addEventListener("input", updateCatalogEditor);
profileSearch.addEventListener("input", updateCatalogEditor);
catalogForm.addEventListener("invalid", event => {
    const entry = event.target.closest(".profile-entry");
    if (entry) {
        if (entry.hidden) {
            profileSearch.value = "";
            updateCatalogEditor();
        }
        entry.open = true;
    }
}, true);

function catalogDraft() {
    return [...catalogRows.children].map(row => Object.fromEntries(
        [...row.querySelectorAll("input, select, textarea")].map(input => [
            input.name, input.type === "number" ? input.valueAsNumber : input.value,
        ]),
    ));
}

function csvPreview(file, incoming, current) {
    const identity = editor === "profiles" ? "radio_id" : "frequency";
    const existing = new Map(current.map(record => [record[identity], record]));
    const actions = {Aggiunte: [], Aggiornate: [], Rimosse: []};
    for (const record of incoming) {
        const previous = existing.get(record[identity]);
        if (!previous) actions.Aggiunte.push(record);
        else if (Object.keys(record).some(key => record[key] !== previous[key])) actions.Aggiornate.push(record);
        existing.delete(record[identity]);
    }
    actions.Rimosse = [...existing.values()];
    const preview = element("div");
    preview.append(element("p", `${file.name} · ${incoming.length} voci nel file. Premi Salva dopo aver applicato l’anteprima.`));
    for (const [label, rows] of Object.entries(actions)) {
        const group = element("details");
        group.open = rows.length > 0;
        group.append(element("summary", `${label} (${rows.length})`));
        if (rows.length) {
            const list = element("ul");
            list.append(...rows.slice(0, 5).map(record => element("li",
                `${record.name || "Senza nome"} · ${record[identity] ?? "valore mancante"}${identity === "frequency" ? " Hz" : ""}`)));
            if (rows.length > 5) list.append(element("li", `Altre ${rows.length - 5} voci`));
            group.append(list);
        }
        preview.append(group);
    }
    return preview;
}

$("#import-catalog").addEventListener("click", () => $("#catalog-file").click());
$("#catalog-file").addEventListener("change", async event => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    const key = editor;
    catalogError.removeAttribute("data-imported");
    catalogError.textContent = "Lettura del CSV…";
    catalogDialog.dataset.pending = "true";
    $("#import-catalog").disabled = $("#save-catalog").disabled = true;
    try {
        const {records} = await request(`/api/${key}/import`, postOptions(file));
        const preview = csvPreview(file, records, catalogDraft());
        catalogError.textContent = "";
        if (!await confirmAction("Anteprima importazione CSV", preview, "Applica all’elenco")) return;
        const defaultFrequency = defaultFrequencyDraft();
        catalogRows.replaceChildren();
        profileSearch.value = "";
        records.forEach(addRecord);
        updateCatalogEditor();
        if (key === "channels") selectDefaultFrequency(defaultFrequency);
        catalogError.setAttribute("data-imported", "");
        catalogError.textContent = "CSV caricato. Premi Salva per applicare le modifiche.";
        updateEditorNotice(catalogDialog);
    } catch (error) {
        showDialogError(catalogError, error.message);
    } finally {
        delete catalogDialog.dataset.pending;
        $("#import-catalog").disabled = $("#save-catalog").disabled = false;
        $("#import-catalog").focus();
    }
});

$("#export-catalog").addEventListener("click", async () => {
    if (!catalogForm.reportValidity()) return;
    const key = editor;
    catalogError.removeAttribute("data-imported");
    catalogError.textContent = "";
    try {
        const response = await fetchResponse(`/api/${key}/export`, postOptions({records: catalogDraft()}));
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = key === "profiles" ? "anagrafica-id.csv" : "canali.csv";
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
        catalogError.textContent = error.message;
    }
});

$("#catalog-form").addEventListener("submit", async event => {
    event.preventDefault();
    catalogError.removeAttribute("data-imported");
    catalogError.textContent = "";
    const payload = {records: catalogDraft(), previous: catalogEditorRevision};
    if (editor === "channels") {
        payload.default_frequency = defaultFrequencyDraft();
        payload.auto_listen = autoListen.checked;
    }
    if (await command("/api/" + editor, payload, catalogError)) catalogDialog.close();
});
const sessionStatus = $("#session-status");

async function changeSession() {
    await refresh();
    if (!latestState || confirmDialog.open || busy) return;
    const sessionId = latestState.sessionId;
    const title = "Nuova sessione";
    const description = "L’elenco delle radio, la mappa e il log delle comunicazioni ripartiranno vuoti.";
    const reception = ["starting", "active", "retrying"].includes(latestState.state)
        ? " Il ricevitore riprenderà automaticamente l’ascolto sulla stessa frequenza."
        : "";
    const unsaved = latestState.unsavedSession;
    const choice = await confirmAction(
        title, description + reception + (unsaved ? " Vuoi esportare la sessione corrente?" : ""),
        unsaved ? "Esporta ZIP e continua" : title, {offerDiscard: unsaved},
    );
    if (!choice) return;
    const save = unsaved && choice === "yes";
    sessionStatus.textContent = save ? "Preparazione dello ZIP…" : title + "…";
    const success = await command("/api/session/new", {}, sessionStatus, {
        headers: {"X-Session-Action": save ? "save" : choice === "discard" ? "discard" : "continue",
                  "X-Session-Id": sessionId},
        filename: save ? "sessione.zip" : undefined,
    });
    if (success) sessionStatus.textContent = "Nuova sessione avviata.";
}

async function downloadFile(path, filename, options) {
    const response = await fetchResponse(path, options);
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

$("#new-session").addEventListener("click", () => changeSession());
$("#record-audio").addEventListener("click", async () => {
    if (!latestState || busy) return;
    const {recording, state, sessionId} = latestState;
    sessionStatus.textContent = ["starting", "active", "retrying"].includes(state)
        ? "Riavvio del decoder per applicare la registrazione…" : "";
    if (await command("/api/recording", {enabled: !recording}, sessionStatus, {
        headers: {"X-Session-Id": sessionId},
    })) {
        sessionStatus.textContent = recording ? "Registrazione audio disattivata."
            : "Registrazione audio attiva durante l’ascolto.";
    }
});
$("#export-session").addEventListener("click", async () => {
    if (!await confirmAction("Esporta sessione",
        "Lo ZIP contiene un GPX per radio, il log CSV e le registrazioni WAV completate.",
        "Scarica ZIP")) return;
    try {
        await downloadFile("/export/session.zip", "sessione.zip");
        sessionStatus.textContent = "Esportazione della sessione pronta.";
    } catch (error) {
        sessionStatus.textContent = error.message;
    }
});
provider.addEventListener("change", () => {
    updateTileLayer();
});
localOnly.addEventListener("change", () => {
    localStorage.setItem("rescuetrack-local-only", String(localOnly.checked));
    updateTileLayer();
});
map.on("zoomend", showMapControls);
mapContainer.addEventListener("contextmenu", event => {
    if (event.target.closest(".leaflet-control, .leaflet-popup")) return;
    event.preventDefault();
    setCoordinatePicking(false);
    showCoordinates(map.mouseEventToLatLng(event));
});

function coordinateControls(clickedPoint, updatePopup) {
    const point = map.wrapLatLng(clickedPoint);
    const coordinates = `${point.lat.toFixed(6)}, ${point.lng.toFixed(6)}`;

    const content = document.createElement("div");
    content.className = "map-coordinates";
    const field = document.createElement("input");
    field.readOnly = true;
    field.value = coordinates;
    field.setAttribute("aria-label", "Coordinate del punto (latitudine, longitudine)");
    const copy = document.createElement("button");
    copy.type = "button";
    copy.textContent = "Copia coordinate";
    const feedback = document.createElement("div");
    feedback.setAttribute("role", "status");
    content.append(field, copy, feedback);

    copy.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(coordinates);
            feedback.textContent = "Coordinate copiate.";
        } catch {
            field.focus({preventScroll: true});
            field.select();
            feedback.textContent = "Usa il comando Copia del browser o della tastiera.";
        }
        updatePopup();
    });
    return content;
}

function showCoordinates(clickedPoint) {
    const popup = L.popup({className: "map-coordinates-popup"}).setLatLng(clickedPoint);
    const content = coordinateControls(clickedPoint, () => popup.update());
    popup.setContent(content).openOn(map);
    content.querySelector("button").focus({preventScroll: true});
}
restoreMap.addEventListener("click", () => {
    const view = savedView();
    if (view) map.setView(view.center, view.zoom, {animate: false});
});
cancelMap.addEventListener("click", () => command("/api/maps/cancel"));
downloadMap.addEventListener("click", async () => {
    const bounds = map.getPixelBounds();
    const center = map.getCenter();
    const view = {provider: provider.value, cacheKey: sources.get(provider.value).cacheKey, zoom: map.getZoom(), center: [center.lat, center.lng],
                  pixels: [bounds.min.x, bounds.min.y, bounds.max.x, bounds.max.y]};
    mapViewPending = view;
    if (!await command("/api/maps/download", view)) mapViewPending = undefined;
});

const receiverDialog = $("#receiver-dialog");
const receiverForm = $("#receiver-settings-form");
let receiverDetails;
let diagnosing = false;

function updateReceiverControls() {
    const current = latestState?.state;
    const receiving = ["starting", "active", "retrying", "stopping"].includes(current);
    const available = Boolean(receiverDetails && current && !receiving
                              && !latestState.checkingDevices && !diagnosing && !busy);
    const notice = receiving ? "Ferma l’acquisizione per modificare le impostazioni o elencare i ricevitori." : "";
    if ($("#receiver-availability").textContent !== notice) $("#receiver-availability").textContent = notice;
    for (const input of receiverForm.querySelectorAll("input")) input.disabled = !available;
    $("#save-receiver").disabled = !available;
    $("#diagnose-decoder").disabled = !available || !receiverDetails.available;
}

for (const button of document.querySelectorAll("[data-close]")) {
    button.addEventListener("click", () => button.closest("dialog").close());
}

$("#receiver-settings").addEventListener("click", async () => {
    closeMenu();
    receiverDetails = undefined;
    $("#receiver-error").textContent = "";
    $("#decoder-status").textContent = "Caricamento…";
    if (!diagnosing) {
        $("#diagnostic-status").textContent = "";
        $("#diagnostic-output").hidden = true;
    }
    updateReceiverControls();
    openEditor(receiverDialog);
    const state = editorStates.get(receiverDialog);
    const loading = request("/api/receiver");
    state.loading = loading;
    try {
        const details = await loading;
        if (!receiverDialog.open || state.loading !== loading) return;
        receiverDetails = details;
        for (const [key, value] of Object.entries(receiverDetails.settings)) {
            const input = receiverForm.elements[key];
            if (input.type === "checkbox") input.checked = value;
            else input.value = value;
        }
        state.initial = editorSnapshot(receiverDialog);
        updateEditorNotice(receiverDialog);
        $("#decoder-status").textContent = `Decoder ${receiverDetails.decoder}`
            + (receiverDetails.available ? " · disponibile" : " · non disponibile");
    } catch (error) {
        if (receiverDialog.open && state.loading === loading) $("#decoder-status").textContent = error.message;
    } finally {
        if (state.loading === loading) updateReceiverControls();
    }
});
receiverForm.addEventListener("submit", async event => {
    event.preventDefault();
    const settings = {};
    for (const input of receiverForm.querySelectorAll("input")) {
        settings[input.name] = input.type === "checkbox" ? input.checked : input.valueAsNumber;
    }
    if (await command("/api/receiver", settings, $("#receiver-error"))) receiverDialog.close();
});
$("#diagnose-decoder").addEventListener("click", async () => {
    const output = $("#diagnostic-output");
    const diagnosticStatus = $("#diagnostic-status");
    diagnosing = true;
    showState(latestState);
    output.hidden = true;
    diagnosticStatus.textContent = "Ricerca ricevitori…";
    try {
        const result = await request("/api/decoder/devices", postOptions({}));
        diagnosticStatus.textContent = result.code === 0 ? "Diagnostica completata."
            : `Il decoder è terminato con codice ${result.code}.`;
        output.textContent = result.output || "Nessun output dal decoder.";
        output.hidden = false;
    } catch (error) {
        diagnosticStatus.textContent = error.message;
    } finally {
        diagnosing = false;
        showState(latestState);
        refresh();
    }
});

const decoderDialog = $("#decoder-dialog");
let loadingDecoderLog = false;
async function refreshDecoderLog() {
    if (!decoderDialog.open || loadingDecoderLog) return;
    loadingDecoderLog = true;
    try {
        const {name, output} = await request("/api/decoder/log");
        const logStatus = name ? `${name} · Ultimi 64 KiB` : "Nessun log del decoder disponibile.";
        if ($("#decoder-log-status").textContent !== logStatus) $("#decoder-log-status").textContent = logStatus;
        const view = $("#decoder-output");
        if (view.textContent !== output) {
            const follow = view.scrollHeight - view.scrollTop - view.clientHeight < 4;
            view.textContent = output;
            if (follow) view.scrollTop = view.scrollHeight;
        }
    } catch (error) {
        $("#decoder-log-status").textContent = error.message;
    } finally {
        loadingDecoderLog = false;
    }
}
$("#decoder-log").addEventListener("click", () => {
    closeMenu();
    decoderDialog.showModal();
    refreshDecoderLog();
});

const providersDialog = $("#providers-dialog");
const providerRows = $("#provider-rows");
const providerError = $("#providers-error");
const providerFields = [
    ["name", "Nome", {required: true}],
    ["online_url", "URL XYZ online", {required: true}],
    ["offline_url", "URL XYZ per download (facoltativo)"],
    ["max_zoom", "Zoom massimo", {type: "number", min: 1, max: 22, required: true}],
    ["cache_mb", "Cache offline (MB)", {type: "number", min: 0, max: 1000000, required: true}],
    ["attribution", "Attribuzione", {required: true}],
    ["attribution_url", "Link di attribuzione (HTTPS)"],
    ["authorized", "La fonte consente il download offline", {type: "checkbox"}],
    ["is_default", "Mappa predefinita", {type: "radio"}],
];
let providerSettings;

function addProvider(record = {key: crypto.randomUUID?.() || `mappa-${Date.now()}-${Math.random().toString(36).slice(2)}`, max_zoom: 19}) {
    const row = element("fieldset");
    row.dataset.key = record.key;
    row.append(element("legend", record.name || "Nuovo provider"));
    const grid = element("div");
    grid.className = "settings-grid";
    for (const [name, text, attributes] of providerFields) {
        const label = element("label", text);
        const input = element("input");
        Object.assign(input, {name, maxLength: 2048}, attributes);
        if (["checkbox", "radio"].includes(input.type)) {
            input.checked = Boolean(record[name]);
            label.prepend(input);
        } else {
            input.value = record[name] ?? (name === "cache_mb" ? 500 : "");
            label.append(input);
        }
        if (name === "name" || name === "attribution") {
            input.pattern = ".*\\S.*";
            input.title = "Inserisci almeno un carattere diverso da uno spazio.";
        }
        if (name.endsWith("_url")) label.classList.add("provider-url");
        grid.append(label);
    }
    const nameInput = grid.querySelector('[name="name"]');
    nameInput.addEventListener("input", () => {
        row.querySelector("legend").textContent = nameInput.value.trim() || "Nuovo provider";
    });
    grid.addEventListener("input", () => validateProviderFields(row));
    const remove = element("button", "Rimuovi provider");
    remove.type = "button";
    remove.addEventListener("click", () => {
        row.remove();
        if (!providerRows.querySelector('[name="is_default"]:checked')) {
            const fallback = providerRows.querySelector('[data-key="freemap"] [name="is_default"]')
                || providerRows.querySelector('[name="is_default"]');
            if (fallback) fallback.checked = true;
        }
    });
    row.append(grid, remove);
    providerRows.append(row);
    return row;
}
function validateProviderFields(row) {
    for (const input of row.querySelectorAll('input[name$="_url"]')) {
        const value = input.value.trim();
        input.setCustomValidity("");
        if (!value) continue;
        const attribution = input.name === "attribution_url";
        const missingMarkers = !attribution && ["{z}", "{x}", "{y}"].some(marker => !value.includes(marker));
        if (missingMarkers) {
            input.setCustomValidity("L’URL XYZ deve contenere {z}, {x} e {y}.");
            continue;
        }
        const sample = attribution ? value : value.replace(/\{[zxys]\}/g, "1");
        let url;
        try {
            url = new URL(sample);
        } catch {
            // The same field-specific message also covers malformed URLs.
        }
        if (!url?.hostname || (attribution && url.protocol !== "https:") ||
            (!attribution && (!["https:", "http:"].includes(url.protocol) || url.username || /[{}\s\\]/.test(sample)))) {
            input.setCustomValidity(attribution ? "Inserisci un link HTTPS." : "Inserisci un URL XYZ HTTP o HTTPS valido.");
        }
    }
}

$("#edit-providers").addEventListener("click", async () => {
    closeMenu();
    providerSettings = undefined;
    $("#save-providers").disabled = $("#add-provider").disabled = $("#reset-providers").disabled = true;
    providerRows.replaceChildren();
    providerError.textContent = "Caricamento…";
    openEditor(providersDialog);
    const state = editorStates.get(providersDialog);
    const loading = request("/api/maps/providers");
    state.loading = loading;
    try {
        const settings = await loading;
        if (!providersDialog.open || state.loading !== loading) return;
        providerSettings = settings;
        providerSettings.records.forEach(record => addProvider(record));
        state.initial = editorSnapshot(providersDialog);
        updateEditorNotice(providersDialog);
        providerError.textContent = "";
        $("#save-providers").disabled = $("#add-provider").disabled = $("#reset-providers").disabled = false;
    } catch (error) {
        if (providersDialog.open && state.loading === loading) showDialogError(providerError, error.message);
    }
});
$("#add-provider").addEventListener("click", () => {
    if (providerRows.children.length >= 16) {
        providerError.textContent = "Sono ammessi al massimo 16 provider.";
        return;
    }
    addProvider().querySelector("input").focus();
});
$("#reset-providers").addEventListener("click", async () => {
    const state = editorStates.get(providersDialog);
    if (state.initial !== editorSnapshot(providersDialog) &&
        !await confirmAction("Ripristina provider predefiniti", "Il ripristino sostituirà le modifiche in corso. Premi Salva per applicarlo.",
                             "Ripristina elenco")) return;
    providerRows.replaceChildren();
    providerSettings.defaults.forEach(record => addProvider(record));
    providerError.textContent = "";
    updateEditorNotice(providersDialog);
});
$("#providers-form").addEventListener("submit", async event => {
    event.preventDefault();
    const records = [...providerRows.children].map(row => {
        const record = {key: row.dataset.key};
        for (const input of row.querySelectorAll("input")) {
            record[input.name] = ["checkbox", "radio"].includes(input.type) ? input.checked
                : input.type === "number" ? input.valueAsNumber : input.value;
        }
        return record;
    });
    providerError.textContent = "";
    $("#save-providers").disabled = true;
    try {
        if (await command("/api/maps/providers", {records, previous: providerSettings.records}, providerError)) {
            providersDialog.close();
        }
    } finally {
        $("#save-providers").disabled = false;
    }
});

const waypointDialog = $("#waypoint-dialog");
const waypointForm = $("#waypoint-form");

const waypointPair = $("#waypoint-pair");
const waypointError = $("#waypoint-error");
const waypointPreview = $("#waypoint-preview");
let previewMap;

function closeWaypointPreview() {
    previewMap?.remove();
    previewMap = undefined;
    waypointPreview.hidden = true;
}

waypointDialog.addEventListener("close", closeWaypointPreview);
waypointForm.addEventListener("input", closeWaypointPreview);
waypointForm.addEventListener("input", event => {
    if (event.target.name === "latitude" || event.target.name === "longitude") {
        waypointPair.value = "";
        waypointPair.setCustomValidity("");
        waypointError.textContent = "";
    }
});
waypointPair.addEventListener("input", () => {
    const value = waypointPair.value.trim();
    const pair = value.includes(";")
        ? value.split(";").map(part => part.trim().replace(",", "."))
        : value.split(",").map(part => part.trim());
    const [lat, lon] = pair.map(Number);
    const valid = pair.length === 2 && pair.every(part => /^[+-]?\d+(?:\.\d+)?$/.test(part))
        && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
    const message = value && !valid ? "Inserisci latitudine (da −90 a 90) e longitudine (da −180 a 180), per esempio 45.0701, 7.6821." : "";
    waypointPair.setCustomValidity(message);
    waypointError.textContent = message;
    if (valid) {
        waypointForm.elements.latitude.value = lat;
        waypointForm.elements.longitude.value = lon;
    }
});

$("#preview-waypoint").addEventListener("click", () => {
    if (!waypointForm.reportValidity()) return;
    const {latitude, longitude} = waypointForm.elements;
    const position = [latitude.valueAsNumber, longitude.valueAsNumber];
    closeWaypointPreview();
    waypointPreview.hidden = false;
    const source = sources.get(provider.value);
    previewMap = L.map(waypointPreview, {scrollWheelZoom: false, maxZoom: source?.maxZoom})
        .setView(position, Math.min(14, source?.maxZoom ?? 14));
    if (source) mapTiles(source).addTo(previewMap);
    L.marker(position).addTo(previewMap);
});

function fixedWaypoint(id, name, icon, color) {
    const storageKey = "rescuetrack-waypoint-" + id;
    const saved = localStorage.getItem(storageKey)?.split(",").map(Number);
    const pin = L.divIcon({className: "radio-pin", html: radioIcon(icon, color),
                           iconSize: [27, 27], iconAnchor: [13, 13]});
    const item = element("li");
    const label = element("label", name);
    const tooltip = id === "c2" ? "CCR – Centro di Comando e Controllo" : "Posizione del ricevitore";
    if (id === "c2") label.title = tooltip;
    label.prepend(radioIcon(icon, color));
    const toggle = element("input");
    toggle.type = "checkbox";
    label.prepend(toggle);
    item.append(label);
    let marker;

    function setPosition(position) {
        marker?.remove();
        marker = L.marker(position, {icon: pin})
            .bindPopup(element("span", name))
            .bindTooltip(element("span", tooltip))
            .addTo(map);
        if (id === "c2") c2Position = position;
        toggle.disabled = false;
        toggle.checked = true;
    }

    toggle.disabled = true;
    if (saved?.length === 2 && Math.abs(saved[0]) <= 90 && Math.abs(saved[1]) <= 180) {
        setPosition(saved);
    }
    toggle.addEventListener("change", () => toggle.checked ? marker.addTo(map) : marker.remove());
    function focus() {
        toggle.checked = true;
        marker.addTo(map);
        revealMap();
        map.setView(marker.getLatLng(), Math.max(map.getZoom(), 14));
        marker.openPopup();
    }
    function editPosition() {
        const position = marker?.getLatLng();
        const {latitude, longitude} = waypointForm.elements;
        $("#waypoint-title").textContent = `Imposta posizione · ${name}`;
        closeWaypointPreview();
        waypointPair.value = "";
        waypointPair.setCustomValidity("");
        waypointError.textContent = "";
        latitude.value = position?.lat ?? "";
        longitude.value = position?.lng ?? "";
        waypointForm.onsubmit = event => {
            event.preventDefault();
            const coordinates = [latitude.valueAsNumber, longitude.valueAsNumber];
            localStorage.setItem(storageKey, coordinates.join(","));
            setPosition(coordinates);
            if (id === "c2") renderLogRows();
            waypointDialog.close();
            focus();
        };
        openEditor(waypointDialog);
    }
    item.classList.add("fixed-waypoint-actions");
    item.append(rowActionsTrigger(`${id}-actions`, name, item, () => {
        const inquadra = rowAction("Inquadra", focus);
        inquadra.disabled = !marker;
        return [rowAction("Imposta posizione…", editPosition), inquadra];
    }));
    return item;
}

const gpxList = $("#gpx-list");
const gpxStatus = $("#gpx-status");
const gpxUploadButton = $("#import-gpx");
gpxUploadButton.addEventListener("click", () => $("#gpx-file").click());

function showGpx(file, {segments, waypoints}) {
    const color = "#a855f7";
    const layer = L.featureGroup();
    for (const points of segments) {
        const shape = points.length > 1 ? L.polyline(points, {color, dashArray: "6 5"})
            : L.circleMarker(points[0], {color, radius: 4});
        shape.addTo(layer);
    }
    for (const point of waypoints) {
        L.circleMarker(point, {color, radius: 5})
            .bindTooltip(element("span", `Waypoint GPX · ${file.name}`))
            .addTo(layer);
    }
    layer.addTo(map);
    const zoom = () => {
        revealMap();
        map.fitBounds(layer.getBounds(), {maxZoom: 15, padding: [24, 24]});
    };
    const item = element("li");
    const label = element("label", file.name);
    const toggle = element("input");
    toggle.type = "checkbox";
    toggle.checked = true;
    toggle.addEventListener("change", () => toggle.checked ? layer.addTo(map) : layer.remove());
    label.prepend(toggle);
    const locate = element("button", "Inquadra");
    locate.addEventListener("click", () => {
        if (!toggle.checked) {
            toggle.checked = true;
            layer.addTo(map);
        }
        zoom();
    });
    const remove = element("button", "Rimuovi");
    remove.addEventListener("click", () => {
        layer.remove();
        item.remove();
        gpxStatus.textContent = gpxList.children.length ? "" : "Nessun GPX caricato.";
    });
    item.append(label, locate, remove);
    gpxList.append(item);
    zoom();
}
$("#gpx-file").addEventListener("change", async event => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    gpxStatus.textContent = "Caricamento GPX…";
    gpxUploadButton.disabled = true;
    try {
        showGpx(file, await request("/api/maps/gpx", postOptions(file)));
        gpxStatus.textContent = "Livello GPX caricato.";
        gpxList.lastElementChild.scrollIntoView({block: "nearest"});
    } catch (error) {
        gpxStatus.textContent = error.message;
    } finally {
        gpxUploadButton.disabled = false;
    }
});

async function initialize() {
    try {
        const data = await request("/api/bootstrap");
        showAccountPermissions(data);
        symbols = data.icons;
        configuredFrequency = data.configuredFrequency;
        for (const control of document.querySelectorAll("[data-icon]")) {
            control.querySelector("svg")?.remove();
            control.prepend(radioIcon(control.dataset.icon, "currentColor"));
        }
        $("#receiver-dot").replaceChildren(radioIcon("Stato", "currentColor"));
        $("#fixed-waypoints").append(
            fixedWaypoint("receiver", "Ricevitore", "Ricevitore", "#d97706"),
            fixedWaypoint("c2", "CCR", "Base", "#a65bd1"),
        );
        localOnly.checked = localStorage.getItem("rescuetrack-local-only") === "true";
        showProviders(data.providers);
        configureLogColumns(data.logHeaders);
        refresh();
    } catch (error) {
        status.textContent = "Connessione al server persa";
        receiverStatusDetail.textContent = error.message;
        window.setTimeout(initialize, 2000);
    }
}

function updateClock() {
    const now = new Date();
    $("#clock").textContent = now.toLocaleTimeString("it-IT");
    for (const time of document.querySelectorAll(".fix-time")) updateFixTime(time, now);
}
updateClock();
window.setInterval(updateClock, 1000);
initialize();
