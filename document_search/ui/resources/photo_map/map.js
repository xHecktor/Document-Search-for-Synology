"use strict";

// Texts come translated from the app (texts.js, photo_map_texts.web_texts); %1 and %2 are replaced here.
const DEFAULT_TEXTS = {
    title: "Photo map", map: "Map of photo hits", fit: "Show all", follow: "Follows selection",
    crop: "Visible area only", menu: "Map menu", contact: "Enter contact for map tiles …", jump: "Jump there",
    outside: "Selected photo is outside", no_place: "Selected photo has no place",
    loading: "Loading places · %1", loading_total: "Loading places · %1 of %2",
    empty: "No photos with a place for the current hit filters",
    empty_without: "No photos with a place for the current hit filters (%1 without place)",
    without_location: "Photos without place ›", without_location_count: "%1 photos without place ›",
    place_guessed: "%1 · place guessed", group: "%1 photos", group_guessed: "%1 photos · %2 of them place guessed"
};
const TEXTS = Object.assign({}, DEFAULT_TEXTS, window.photoMapTexts || {});

function text(key, ...values) {
    let value = TEXTS[key];
    values.forEach((item, index) => { value = value.split("%" + (index + 1)).join(String(item)); });
    return value;
}

if (TEXTS.lang) document.documentElement.lang = TEXTS.lang;
document.title = text("title");
document.getElementById("map")?.setAttribute("aria-label", text("map"));
window.photoMapErrors = [];
window.addEventListener("error", event => {
    if (event instanceof ErrorEvent) window.photoMapErrors.push({type: "error", kind: "script"});
});
window.addEventListener("unhandledrejection", () => {
    window.photoMapErrors.push({type: "error", kind: "promise"});
});
const map = L.map("map", {zoomSnap: 0.25, scrollWheelZoom: false, boxZoom: false, zoom: 4, center: [50, 10]});
map.attributionControl.setPrefix(false);
map.attributionControl.addAttribution('<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap</a>');

const tiles = L.tileLayer("tile/{z}/{x}/{y}", {maxZoom: 19}).addTo(map);
const markers = L.layerGroup().addTo(map);
let points = [];
let selected = new Set();
let primary = null;
let focused = null;
let pending = [];
let frame = 0;
let mapMovedByUser = false;
let groupClickTimer = 0;
let controlState = {follow: true, crop: false, group: [], position: "right",
    listMode: "compact", detached: false, withoutLocation: 0, loading: false, empty: false,
    progress: [0, 0], tileContact: true};
let groupIds = new Set();
let selectedCoordinates = null;
let hasSelection = false;
const theme = document.head.appendChild(document.createElement("style"));

function emit(type, detail = {}) {
    pending.push({type, ...detail});
}

function control(position, root) {
    const item = L.control({position});
    item.onAdd = () => {
        L.DomEvent.disableClickPropagation(root);
        L.DomEvent.disableScrollPropagation(root);
        return root;
    };
    item.addTo(map);
}

function element(tag, className = "") {
    const node = document.createElement(tag);
    node.className = className;
    return node;
}

function button(label, callback) {
    const node = element("button", "map-button");
    node.type = "button";
    node.textContent = label;
    node.addEventListener("click", callback);
    return node;
}

const fitButton = button(text("fit"), () => emit("fit"));
map.zoomControl.getContainer().append(fitButton);
const tools = element("div", "map-tools");
const followButton = button(text("follow"), () => emit("follow", {enabled: !controlState.follow}));
const cropButton = button(text("crop"), () => emit("crop", {enabled: !controlState.crop}));
// Teil L10: ⋯ öffnet das native Menü „Ansicht › Karte“ (kein HTML-Menü am WebView-Rand).
const moreButton = button("⋯", () => {
    const box = moreButton.getBoundingClientRect();
    emit("menu", {right: box.right, bottom: box.bottom});
});
moreButton.setAttribute("aria-label", text("menu"));
moreButton.setAttribute("aria-haspopup", "menu");
tools.append(followButton, cropButton, moreButton);
control("topright", tools);

const mapInfo = element("div", "map-info");
const loadingLabel = element("span");
const progressBar = element("progress");
const noLocation = button("", () => emit("without_location"));
const contact = button(text("contact"), () => emit("tile_settings"));
// Teil P8: keine Fotos mit Ort für die aktuellen Trefferfilter – die Karte bleibt bedienbar.
const emptyLabel = element("span", "map-empty");
mapInfo.append(emptyLabel, loadingLabel, progressBar, noLocation, contact);
control("bottomleft", mapInfo);
L.control.scale({imperial: false}).addTo(map);

const selectionBand = element("div", "map-selection");
const selectionLabel = element("span");
const jump = button(text("jump"), () => {
    if (selectedCoordinates) window.photoMap.focusCoordinates(selectedCoordinates);
    updateSelectionBand();
});
selectionBand.append(selectionLabel, jump);
selectionBand.hidden = true;
map.getContainer().append(selectionBand);
L.DomEvent.disableClickPropagation(selectionBand);

function pressed(item, state) {
    item.setAttribute("aria-pressed", String(state));
}

function updateSelectionBand() {
    const outside = Boolean(selectedCoordinates && !map.getBounds().contains(selectedCoordinates));
    jump.hidden = !outside;
    selectionBand.hidden = !hasSelection || (selectedCoordinates && (controlState.follow || !outside));
    selectionLabel.textContent = outside ? text("outside") : text("no_place");
    selectionBand.dataset.state = outside ? "outside" : "no_place";
}

function updateControls(state) {
    const startFollowing = state.follow && !controlState.follow;
    const groupChanged = state.group.length !== groupIds.size || state.group.some(value => !groupIds.has(value));
    controlState = state;
    groupIds = new Set(state.group);
    pressed(followButton, state.follow);
    pressed(cropButton, state.crop);
    const [loaded, total] = state.progress;
    // Teil R4: ohne bekannte Gesamtzahl kein „von …“, Fortschritt unbestimmt.
    loadingLabel.textContent = total ? text("loading_total", loaded, total) : text("loading", loaded);
    loadingLabel.hidden = progressBar.hidden = !state.loading;
    if (total) {
        progressBar.max = Math.max(total, 1);
        progressBar.value = loaded;
    } else {
        progressBar.removeAttribute("value");
    }
    const empty = Boolean(state.empty) && !state.loading;
    emptyLabel.textContent = state.withoutLocation ? text("empty_without", state.withoutLocation) : text("empty");
    emptyLabel.hidden = !empty;
    noLocation.textContent = empty ? text("without_location") : text("without_location_count", state.withoutLocation);
    noLocation.hidden = state.loading || !state.withoutLocation;
    contact.hidden = state.tileContact;
    mapInfo.hidden = emptyLabel.hidden && loadingLabel.hidden && noLocation.hidden && contact.hidden;
    if (startFollowing && selectedCoordinates && !map.getBounds().contains(selectedCoordinates)) {
        map.panTo(selectedCoordinates, {animate: false});
    }
    updateSelectionBand();
    if (groupChanged) scheduleRender();
}

function pointIcon(point, count, markerIsPrimary, inGroup, size) {
    const icon = document.createElement("div");
    icon.className = "photo-pin";
    if (point.inferred) icon.classList.add("inferred");
    if (selected.has(point.id)) icon.classList.add("selected");
    if (markerIsPrimary) icon.classList.add("primary");
    if (inGroup) icon.classList.add("map-group");
    const image = document.createElement("img");
    image.src = "thumb/" + point.id;
    image.alt = "";
    image.addEventListener("error", () => image.classList.add("missing"), {once: true});
    const frame = document.createElement("div");
    frame.className = "photo-frame";
    frame.append(image);
    icon.append(frame);
    if (count > 1) {
        const label = document.createElement("span");
        label.textContent = count;
        icon.append(label);
    }
    return L.divIcon({html: icon, className: "photo-icon", iconSize: [size, size], iconAnchor: [size / 2, size / 2]});
}

function groupsInView() {
    const groups = new Map();
    const bounds = map.getBounds().pad(0);
    for (const point of points) {
        const coordinates = L.latLng(point.lat, point.lon);
        if (!bounds.contains(coordinates)) continue;
        const pixel = map.latLngToLayerPoint(coordinates);
        const key = point.id === focused ? point.id : Math.floor(pixel.x / 58) + ":" + Math.floor(pixel.y / 58);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(point);
    }
    return groups;
}

function render() {
    frame = 0;
    markers.clearLayers();
    const start = performance.now();
    const groups = groupsInView();
    const styles = getComputedStyle(document.documentElement);
    const size = (parseFloat(styles.getPropertyValue("--kit-height-control")) || 28)
        + (parseFloat(styles.getPropertyValue("--kit-space-l")) || 16);
    for (const bucket of groups.values()) {
        const point = bucket.find(candidate => candidate.id === primary) || bucket[0];
        const inferred = bucket.filter(candidate => candidate.inferred).length;
        const title = bucket.length === 1 ? (inferred ? text("place_guessed", point.name) : point.name)
            : inferred ? text("group_guessed", bucket.length, inferred) : text("group", bucket.length);
        const marker = L.marker([point.lat, point.lon], {
            icon: pointIcon(point, bucket.length, point.id === primary, bucket.some(item => groupIds.has(item.id)), size),
            title,
            riseOnHover: true
        });
        marker.on("click", event => {
            const toggle = Boolean(event.originalEvent.ctrlKey || event.originalEvent.metaKey);
            if (bucket.length > 1 && !toggle) {
                clearTimeout(groupClickTimer);
                const selectGroup = () => emit("group", {ids: bucket.map(item => item.id)});
                if (event.originalEvent.detail) groupClickTimer = setTimeout(selectGroup, 260);
                else selectGroup();
            } else if (toggle) {
                emit("select", {ids: [point.id], toggle});
            } else {
                // Teil L11: Einzelfoto wie eine Gruppe mit einem Foto (Liste gefiltert, Foto gewählt).
                emit("photo", {ids: [point.id]});
            }
        });
        marker.on("dblclick", event => {
            clearTimeout(groupClickTimer);
            L.DomEvent.stopPropagation(event.originalEvent);
            mapMovedByUser = true;
            map.setView(marker.getLatLng(), Math.min(19, map.getZoom() + 1), {animate: false});
        });
        marker.addTo(markers);
    }
    return {groups: groups.size, ms: performance.now() - start};
}

function scheduleRender() {
    if (!frame) frame = requestAnimationFrame(render);
}

function currentBounds() {
    const bounds = map.getBounds();
    return [bounds.getSouth(), bounds.getWest(), bounds.getNorth(), bounds.getEast()];
}

map.on("moveend zoomend resize", scheduleRender);
map.on("moveend", () => {
    emit("viewport", {bounds: currentBounds()});
    updateSelectionBand();
});

map.on("dragstart boxzoomstart", () => { mapMovedByUser = true; });
let drag = null;
const surface = map.getContainer();
surface.addEventListener("dblclick", () => { mapMovedByUser = true; });
surface.addEventListener("touchstart", event => {
    if (event.touches.length > 1) mapMovedByUser = true;
}, {passive: true});
surface.addEventListener("keydown", event => {
    if (event.key === "Escape") {
        emit("clear_group");
        event.preventDefault();
    }
    if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "+", "-"].includes(event.key)) {
        mapMovedByUser = true;
    }
});
surface.addEventListener("click", event => {
    if (event.target.closest(".leaflet-control-zoom") && event.target !== fitButton) mapMovedByUser = true;
}, true);
surface.addEventListener("wheel", event => {
    if (!event.deltaX && !event.deltaY) return;
    event.preventDefault();
    mapMovedByUser = true;
    const point = map.mouseEventToContainerPoint(event);
    const delta = Math.abs(event.deltaY);
    const wheelNotch = event.deltaMode !== WheelEvent.DOM_DELTA_PIXEL ||
        (event.deltaX === 0 && delta >= 100 && (delta % 100 === 0 || delta % 120 === 0));
    if (event.ctrlKey) {
        const previousSnap = map.options.zoomSnap;
        map.options.zoomSnap = 0;
        map.setZoomAround(point, map.getZoom() - event.deltaY / 120, {animate: false});
        map.options.zoomSnap = previousSnap;
    } else if (wheelNotch) {
        map.setZoomAround(point, map.getZoom() - Math.sign(event.deltaY), {animate: false});
    } else {
        map.panBy([event.deltaX, event.deltaY], {animate: false});
    }
}, {passive: false});

function exerciseWheel() {
    function dispatch(options) {
        const rect = surface.getBoundingClientRect();
        surface.dispatchEvent(new WheelEvent("wheel", {
            cancelable: true, clientX: rect.left + 60, clientY: rect.top + 60, ...options
        }));
    }
    const initial = map.getZoom();
    const center = map.getCenter();
    dispatch({deltaX: 21, deltaY: 12});
    const touchpad = map.getZoom() === initial && !center.equals(map.getCenter());
    dispatch({ctrlKey: true, deltaY: -12});
    const pinched = map.getZoom();
    const pinch = pinched > initial && pinched < initial + 0.25;
    dispatch({deltaY: -1, deltaMode: WheelEvent.DOM_DELTA_LINE});
    const wheel = Math.abs(map.getZoom() - (pinched + 1)) < 0.25;
    return {touchpad, pinch, wheel};
}

surface.addEventListener("mousedown", event => {
    if (!event.shiftKey || event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    map.dragging.disable();
    const overlay = document.createElement("div");
    overlay.className = "selection-box";
    surface.append(overlay);
    drag = {start: map.mouseEventToContainerPoint(event), overlay};
}, true);
document.addEventListener("mousemove", event => {
    if (!drag) return;
    const end = map.mouseEventToContainerPoint(event);
    const start = drag.start;
    Object.assign(drag.overlay.style, {
        left: Math.min(start.x, end.x) + "px", top: Math.min(start.y, end.y) + "px",
        width: Math.abs(start.x - end.x) + "px", height: Math.abs(start.y - end.y) + "px"
    });
});
document.addEventListener("mouseup", event => {
    if (!drag) return;
    const bounds = L.latLngBounds(map.containerPointToLatLng(drag.start), map.mouseEventToLatLng(event));
    drag.overlay.remove();
    drag = null;
    map.dragging.enable();
    const ids = points.filter(point => bounds.contains([point.lat, point.lon])).map(point => point.id);
    pending.push({type: "select", ids, toggle: false});
});

window.photoMap = {
    replace(items) {
        points = items;
        scheduleRender();
    },
    fit() {
        if (points.length === 1) map.setView([points[0].lat, points[0].lon], 13, {animate: false});
        const padding = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--kit-height-control")) || 28;
        if (points.length > 1) map.fitBounds(points.map(point => [point.lat, point.lon]), {padding: [padding, padding], maxZoom: 15, animate: false});
    },
    focusCoordinates(coordinates) {
        mapMovedByUser = true;
        map.setView(coordinates, Math.max(map.getZoom(), 13), {animate: false});
    },
    resetFit() {
        clearTimeout(groupClickTimer);
        mapMovedByUser = false;
    },
    fitIfUntouched() {
        if (!mapMovedByUser) this.fit();
    },
    events() {
        const current = pending;
        pending = [];
        return current;
    },
    theme(css) { theme.textContent = css; },
    controls: updateControls,
    select([ids, active, coordinates, current]) {
        const changed = primary !== active || hasSelection !== current;
        selected = new Set(ids);
        primary = active;
        focused = active;
        selectedCoordinates = coordinates;
        hasSelection = current;
        if (changed && controlState.follow && coordinates && !map.getBounds().contains(coordinates)) {
            map.panTo(coordinates, {animate: false});
        }
        updateSelectionBand();
        scheduleRender();
    },
    bounds: currentBounds,
    // Testlauf (0460c): sichtbare Texte der Kartenhinweise.
    labels() {
        return {empty: emptyLabel.hidden ? "" : emptyLabel.textContent,
                loading: loadingLabel.hidden ? "" : loadingLabel.textContent,
                empty_shown: !emptyLabel.hidden};
    },
    reloadTiles() { tiles.redraw(); },
    exercise() {
        const original = {points, selected, primary, focused, pending, mapMovedByUser, center: map.getCenter(), zoom: map.getZoom()};
        points = Array.from({length: 18000}, (_, index) => ({
            id: index.toString(16).padStart(24, "0"), name: "Testfoto",
            lat: 50 + (index % 120) * 0.008, lon: 10 + (index % 150) * 0.01, inferred: index % 9 === 0
        }));
        selected = new Set();
        primary = null;
        focused = null;
        pending = [];
        map.setView([50.5, 10.7], 8, {animate: false});
        const measured = render();
        const sample = markers.getLayers().slice(0, 4);
        for (const marker of sample) marker.fire("click", {originalEvent: {ctrlKey: true}});
        const sampleImage = surface.querySelector(".photo-frame img");
        const square = Boolean(sampleImage && getComputedStyle(sampleImage).objectFit === "cover"
            && sampleImage.clientWidth === sampleImage.clientHeight
            && getComputedStyle(sampleImage.parentElement).overflow === "hidden");
        const count = pending.filter(event => event.type === "select").length;
        const attribution = Boolean(document.querySelector(".leaflet-control-attribution")
            ?.textContent.includes("© OpenStreetMap"));
        const wheelEvents = exerciseWheel();
        const savedControls = controlState;
        const savedSelection = [selectedCoordinates, hasSelection];
        points = [{id: "a", lat: 50, lon: 8}, {id: "b", lat: 50, lon: 8}];
        map.setView([50, 8], 8, {animate: false});
        render();
        const clickZoom = map.getZoom();
        markers.getLayers()[0].fire("click", {originalEvent: {}});
        const groupClick = pending.some(event => event.type === "group" && event.ids.length === 2)
            && clickZoom === map.getZoom();
        updateControls({...controlState, follow: false, crop: true, group: ["a", "b"], detached: true});
        this.select([["c"], "c", [0, 0], true]);
        const status = this.status();
        const mapControls = status.controls && !status.follow && status.crop && status.detached
            && status.group.length === 2;
        const outsideBand = status.bandState === "outside";
        updateControls(savedControls);
        [selectedCoordinates, hasSelection] = savedSelection;
        points = [{id: "left", lat: 50, lon: 8}];
        this.resetFit();
        this.fitIfUntouched();
        points.push({id: "right", lat: 51, lon: 10});
        this.fitIfUntouched();
        const refit = points.every(point => map.getBounds().contains([point.lat, point.lon]));
        exerciseWheel();
        const movedCenter = map.getCenter();
        this.fitIfUntouched();
        const preservesView = movedCenter.equals(map.getCenter());
        ({points, selected, primary, focused, mapMovedByUser} = original);
        map.setView(original.center, original.zoom, {animate: false});
        pending = original.pending;
        scheduleRender();
        return {points: 18000, clicks: count, attribution, square, refit, preservesView, mapControls, groupClick, outsideBand, ...wheelEvents, ...measured};
    },
    resize() { map.invalidateSize({pan: false}); },
    status() {
        return {follow: followButton.getAttribute("aria-pressed") === "true",
            crop: cropButton.getAttribute("aria-pressed") === "true",
            group: [...groupIds], listMode: controlState.listMode, detached: controlState.detached,
            band: selectionBand.hidden ? "" : selectionLabel.textContent,
            bandState: selectionBand.hidden ? "" : selectionBand.dataset.state || "",
            tilesLoaded: map.getContainer().querySelectorAll(".leaflet-tile-loaded").length,
            markers: markers.getLayers().length,
            controls: [fitButton, followButton, cropButton, moreButton].every(node => node.isConnected)};
    },
    measure: render
};
