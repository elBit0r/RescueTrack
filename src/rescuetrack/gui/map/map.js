"use strict";

const map = L.map("map", {zoomControl: false, maxZoom: 20}).setView([42.4, 12.5], 6);
L.control.zoom({zoomInTitle: "Ingrandisci", zoomOutTitle: "Riduci"}).addTo(map);
L.control.scale({imperial: false}).addTo(map);
map.attributionControl.setPrefix("Leaflet");

const notice = document.getElementById("notice");
let base;
let follow = null;
let staleAfter = 900;
const operators = new Map();
const layers = new Map();

let activeProvider;
let bridge;
const onlineTiles = new Set();

function finishOnlineTile(image) {
    if (onlineTiles.delete(image)) bridge?.tileDownloadsChanged(onlineTiles.size);
}

function provider(name, url, maxNativeZoom, credit, creditUrl, localOnly) {
    if (base) base.remove();
    activeProvider = name;
    notice.hidden = true;
    const attribution = document.createElement(creditUrl ? "a" : "span");
    attribution.textContent = credit;
    if (creditUrl) attribution.href = creditUrl;
    const layer = L.tileLayer(url, {maxNativeZoom, maxZoom: 20, attribution: attribution.outerHTML});
    layer.createTile = (coords, done) => {
        const image = document.createElement("img");
        image.alt = "";
        image.referrerPolicy = "strict-origin-when-cross-origin";
        image.onload = () => {
            finishOnlineTile(image);
            done(null, image);
        };
        image.onerror = error => {
            if (localOnly) {
                done(error, image);
                return;
            }
            onlineTiles.add(image);
            bridge?.tileDownloadsChanged(onlineTiles.size);
            image.onerror = error => {
                finishOnlineTile(image);
                done(error, image);
            };
            image.src = layer.getTileUrl(coords);
        };
        image.src = `rescuetrack-tile:/${name}/${coords.z}/${coords.x}/${coords.y}`;
        return image;
    };
    layer.on("tileabort tileunload", ({tile}) => {
        tile.onload = null;
        tile.onerror = null;
        finishOnlineTile(tile);
    });
    layer.on("loading", () => { notice.hidden = true; });
    layer.on("tileerror", () => {
        notice.textContent = "Cartografia non disponibile in parte della vista";
        notice.hidden = false;
    });
    base = layer.addTo(map);
}

const symbols = {
    Radio: '<rect x="8" y="9" width="12" height="13" rx="2"/><path d="M11 9V4m1 9h4m-4 4h4"/>',
    Squadra: '<circle cx="14" cy="8" r="3"/><path d="M7 21v-2a7 7 0 0 1 14 0v2Z"/>',
    Veicolo: '<path d="M6 17v-3l3-5h10l3 5v3ZM8 17v3m12-3v3M6 14h16"/>',
    Base: '<path d="M14 5v15M8 20h12M9 10a6 6 0 0 1 10 0M6 7a10 10 0 0 1 16 0"/>',
    Ripetitore: '<path d="m10 22 4-12 4 12m-7-4h6M9 6a7 7 0 0 0 0 8m10-8a7 7 0 0 1 0 8"/><circle cx="14" cy="8" r="2"/>',
    Waypoint: '<circle cx="14" cy="14" r="4"/>',
    SMS: '<rect x="6" y="8" width="16" height="11" rx="2"/><path d="m6 10 8 5 8-5"/>',
};

function markerIcon(data) {
    const symbol = Object.hasOwn(symbols, data.icon) ? symbols[data.icon] : symbols.Radio;
    const color = /^#[0-9a-f]{6}$/i.test(data.color) ? data.color : "#247cb6";
    return L.divIcon({className: "pin", iconSize: [28, 33], iconAnchor: [14, 33],
        popupAnchor: [0, -31], html:
        '<svg width="28" height="33" viewBox="0 0 28 33" xmlns="http://www.w3.org/2000/svg">' +
        '<path d="M14 32C11 27 1 20 1 14a13 13 0 1 1 26 0c0 6-10 13-13 18Z" fill="' +
        color + '" stroke="white" stroke-width="1.5"/><g stroke="white" fill="none" stroke-width="1.5">' +
        symbol + "</g></svg>"});
}

function textNode(tag, text) {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
}

function age(data) {
    return Math.max(0, Math.floor(Date.now() / 1000 - data.latest.time));
}

function popup(data) {
    const point = data.latest;
    const elapsed = age(data);
    const container = textNode("div", "");
    container.append(textNode("strong", data.name));
    for (const line of [
        "ID radio: " + data.id, "Latitudine: " + point.lat, "Longitudine: " + point.lon,
        ...point.extra, point.label, "Ultimo aggiornamento: " + elapsed + " s"
    ]) container.append(textNode("div", line));
    return container;
}

function refreshAge(entry) {
    if (!entry.marker || !entry.data.latest) return;
    const stale = age(entry.data) >= staleAfter;
    entry.marker.setOpacity(stale ? .5 : 1);
    if (entry.marker.isPopupOpen()) entry.marker.setPopupContent(popup(entry.data));
}

function visibility(layer, visible) {
    if (visible && !map.hasLayer(layer)) layer.addTo(map);
    else if (!visible && map.hasLayer(layer)) layer.remove();
}

function update(data) {
    if (!operators.has(data.id)) {
        operators.set(data.id, {track: L.polyline([], {weight: 3}), waypoints: new Map()});
    }
    const entry = operators.get(data.id);
    entry.data = data;
    if (data.track !== null) entry.track.setLatLngs(data.track);
    if (data.append !== null) entry.track.addLatLng(data.append);
    entry.track.setStyle({color: data.color});
    visibility(entry.track, data.visible && data.showTrack);
    for (const point of data.waypoints) {
        if (!entry.waypoints.has(point.key)) {
            const marker = point.sms
                ? L.marker(point.coords, {icon: markerIcon({icon: "SMS", color: data.color})})
                : L.circleMarker(point.coords, {radius: 5, fillColor: "#fff", fillOpacity: 1});
            const content = textNode("div", point.label);
            if (point.sms) content.append(textNode("p", point.sms));
            marker.bindPopup(content);
            entry.waypoints.set(point.key, marker);
        }
        const marker = entry.waypoints.get(point.key);
        if (point.sms) marker.setIcon(markerIcon({icon: "SMS", color: data.color}));
        else marker.setStyle({color: data.color});
        visibility(marker, data.visible && data.showWaypoints && point.visible);
    }
    if (data.latest) {
        const coords = [data.latest.lat, data.latest.lon];
        if (!entry.marker) {
            entry.marker = L.marker(coords, {icon: markerIcon(data), autoPanOnFocus: false});
            entry.marker.bindPopup(() => popup(entry.data), {autoPan: false});
            entry.marker.bindTooltip(textNode("span", data.name), {permanent: true, direction: "bottom"});
        }
        entry.marker.setLatLng(coords);
        if (entry.icon !== data.icon || entry.color !== data.color) {
            entry.marker.setIcon(markerIcon(data));
            entry.icon = data.icon;
            entry.color = data.color;
        }
        if (entry.name !== data.name) {
            entry.marker.setTooltipContent(textNode("span", data.name));
            entry.name = data.name;
        }
        visibility(entry.marker, data.visible);
        refreshAge(entry);
        if (data.visible && data.positionChanged && follow === data.id) map.panTo(coords);
    }
}

function fit(points) {
    if (points.length) map.fitBounds(points, {padding: [28, 28], maxZoom: 16});
}

function removeLayer(key) {
    layers.get(key)?.remove();
    layers.delete(key);
}

function setLayer(key, data, visible) {
    removeLayer(key);
    let layer;
    if (data.segments) {
        layer = L.featureGroup(data.segments.map(points => points.length === 1
            ? L.circleMarker(points[0], {color: data.color, radius: 5})
            : L.polyline(points, {color: data.color, weight: 4})));
    } else if (data.coords) {
        const marker = L.marker(data.coords, {icon: markerIcon(data)});
        marker.bindTooltip(textNode("span", data.name), {permanent: true, direction: "bottom"});
        layer = L.featureGroup([marker]);
    } else {
        return;
    }
    layer.bindPopup(() => textNode("div", data.name));
    layers.set(key, layer);
    visibility(layer, visible);
}

window.consoleMap = {
    provider, update, setLayer, removeLayer,
    coordinatesAt: (x, y) => {
        const point = map.mouseEventToContainerPoint({clientX: x, clientY: y});
        const coords = map.containerPointToLatLng(point).wrap();
        return [coords.lat, coords.lng];
    },
    view: () => {
        const bounds = map.getPixelBounds();
        const center = map.getCenter().wrap();
        return {
            provider: activeProvider,
            zoom: map.getZoom(),
            center: [center.lat, center.lng],
            pixels: [bounds.min.x, bounds.min.y, bounds.max.x, bounds.max.y],
        };
    },
    restoreView: (center, zoom) => map.setView(center, zoom, {animate: false}),
    refreshTiles: name => {
        if (activeProvider === name) base.redraw();
    },
    showLayer: (key, visible) => {
        const layer = layers.get(key);
        if (layer) visibility(layer, visible);
    },
    fitLayer: key => {
        const bounds = layers.get(key)?.getBounds();
        if (bounds?.isValid()) fit([bounds.getSouthWest(), bounds.getNorthEast()]);
    },
    fitLayers: () => {
        const bounds = L.latLngBounds([]);
        for (const layer of layers.values()) {
            if (map.hasLayer(layer)) bounds.extend(layer.getBounds());
        }
        if (bounds.isValid()) fit([bounds.getSouthWest(), bounds.getNorthEast()]);
    },
    clearSession: () => {
        for (const entry of operators.values()) {
            entry.track.remove();
            entry.marker?.remove();
            for (const waypoint of entry.waypoints.values()) waypoint.remove();
        }
        operators.clear();
        follow = null;
    },
    theme: dark => document.body.classList.toggle("dark", dark),
    stale: seconds => { staleAfter = seconds; operators.forEach(refreshAge); },
    center: (lat, lon) => map.setView([lat, lon], Math.max(map.getZoom(), 14)),
    fitTrack: id => fit(operators.get(id)?.track.getLatLngs() || []),
    fitAll: () => fit(Array.from(operators.values())
        .filter(entry => entry.data.visible && entry.marker).map(entry => entry.marker.getLatLng())),
    follow: id => { follow = id; },
};

setInterval(() => operators.forEach(refreshAge), 1000);
new QWebChannel(qt.webChannelTransport, channel => {
    bridge = channel.objects.bridge;
    const reportZoom = () => bridge.zoomChanged(map.getZoom());
    map.on("zoomend", reportZoom);
    bridge.ready();
    reportZoom();
    let last = 0;
    map.on("mousemove", e => {
        if (performance.now() - last < 80) return;
        last = performance.now();
        bridge.pointer(e.latlng.lat, e.latlng.wrap().lng);
    });
    map.getContainer().addEventListener("mouseleave", () => bridge.clearPointer());
});
