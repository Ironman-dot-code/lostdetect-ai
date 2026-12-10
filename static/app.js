const $ = (id) => document.getElementById(id);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; };
const toast = (msg, ok = true) => { const t = el("p", msg, "toast" + (ok ? "" : " bad")); $("toasts").append(t); setTimeout(() => t.remove(), 5000); };
const localTime = (min = 0) => new Date(Date.now() - new Date().getTimezoneOffset() * 6e4 + min * 6e4).toISOString().slice(0, 16);
const MAX_IMAGE = 5 * 1024 * 1024;
let step = 1;
let gMap = null;
let gMarker = null;

function go(n) {
  step = n;
  $$(".step").forEach((s) => (s.hidden = Number(s.dataset.step) !== n));
  $$(".progress li").forEach((li, i) => li.classList.toggle("on", i < n));
  $(`[data-step="${n}"]`).querySelector("input:not([type=radio]),textarea,select")?.focus();
  if (n === 2 && gMap && window.google?.maps) {
    google.maps.event.trigger(gMap, "resize");
    gMap.setCenter({ lat: Number($("lat").value), lng: Number($("lng").value) });
  }
}

$$("[data-next]").forEach((b) => b.addEventListener("click", () => {
  if ($$("input,textarea,select", b.closest(".step")).every((i) => i.reportValidity())) go(step + 1);
}));
$$("[data-back]").forEach((b) => b.addEventListener("click", () => go(step - 1)));
$$("[data-kind]").forEach((b) => b.addEventListener("click", () => {
  document.querySelector(`input[name=type][value=${b.dataset.kind}]`).checked = true;
  $("report").scrollIntoView(); go(1); $("text").focus({ preventScroll: true });
}));

function setCoords(lat, lng, label) {
  $("lat").value = Number(lat).toFixed(6);
  $("lng").value = Number(lng).toFixed(6);
  if (label) $("location").value = label;
  if (gMap && gMarker) {
    const pos = { lat: Number(lat), lng: Number(lng) };
    gMap.setCenter(pos);
    gMap.setZoom(16);
    gMarker.setPosition(pos);
  } else {
    $("mapBox").innerHTML = `<iframe title="Selected location map" width="100%" height="240" style="border:0" loading="lazy" src="https://openstreetmap.org{lng - 0.01}%2C${lat - 0.01}%2C${Number(lng) + 0.01}%2C${Number(lat) + 0.01}&layer=mapnik&marker=${lat}%2C${lng}"></iframe>`;
  }
}

// Trigger browser location permission popup
$("useGps").addEventListener("click", () => {
  if (!navigator.geolocation) {
    toast("Geolocation is not supported by your browser.", false);
    return;
  }
  toast("Requesting live location permission...");
  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      const { latitude, longitude } = pos.coords;
      let placeName = `Live GPS (${latitude.toFixed(4)}, ${longitude.toFixed(4)})`;
      try {
        const res = await fetch(`https://openstreetmap.org{latitude}&lon=${longitude}`);
        if (res.ok) {
          const data = await res.json();
          if (data.display_name) placeName = data.display_name.split(",").slice(0, 3).join(", ");
        }
      } catch { /* fallback to coordinate label */ }
      setCoords(latitude, longitude, placeName);
      toast("Live GPS location locked!");
    },
    (err) => {
      toast(`Location permission denied (${err.message}). You can search or pin manually.`, false);
    },
    { enableHighAccuracy: true, timeout: 10000 }
  );
});

// Geocode manual address anywhere in the world
$("searchAddr").addEventListener("click", async () => {
  const q = $("location").value.trim();
  if (!q) { toast("Type a location or landmark first.", false); return; }
  try {
    const res = await fetch(`https://openstreetmap.org{encodeURIComponent(q)}`);
    const data = await res.json();
    if (!data.length) { toast("Location not found. Try a broader city or landmark name.", false); return; }
    setCoords(Number(data[0].lat), Number(data[0].lon), data[0].display_name.split(",").slice(0, 3).join(", "));
    toast("Pinned location on map!");
  } catch {
    toast("Could not look up address right now.", false);
  }
});

// Load Google Maps JavaScript API + Places Autocomplete when MAPS_API_KEY is configured
async function initMaps() {
  try {
    const cfg = await (await fetch("/api/config")).json();
    if (!cfg.maps_api_key) {
      setCoords(Number($("lat").value), Number($("lng").value));
      return;
    }
    window.onGoogleMapsReady = () => {
      const center = { lat: Number($("lat").value), lng: Number($("lng").value) };
      gMap = new google.maps.Map($("mapBox"), { center, zoom: 15, mapTypeControl: false });
      gMarker = new google.maps.Marker({ position: center, map: gMap, draggable: true });
      gMarker.addListener("dragend", () => {
        const p = gMarker.getPosition();
        setCoords(p.lat(), p.lng(), `Pinned (${p.lat().toFixed(4)}, ${p.lng().toFixed(4)})`);
      });
      gMap.addListener("click", (e) => {
        setCoords(e.latLng.lat(), e.latLng.lng(), `Pinned (${e.latLng.lat().toFixed(4)}, ${e.latLng.lng().toFixed(4)})`);
      });
      const ac = new google.maps.places.Autocomplete($("location"));
      ac.addListener("place_changed", () => {
        const place = ac.getPlace();
        if (place.geometry?.location) {
          setCoords(place.geometry.location.lat(), place.geometry.location.lng(), place.formatted_address || $("location").value);
        }
      });
    };
    const s = document.createElement("script");
    s.src = `https://googleapis.com{encodeURIComponent(cfg.maps_api_key)}&libraries=places&callback=onGoogleMapsReady`;
    s.async = true;
    document.head.appendChild(s);
  } catch {
    setCoords(Number($("lat").value), Number($("lng").value));
  }
}

$("image").addEventListener("change", (e) => {
  const file = e.target.files[0];
  if (file && file.size > MAX_IMAGE) { toast("That photo is over 5 MB. Choose a smaller one.", false); e.target.value = ""; }
  const ok = e.target.files[0];
  $("preview").hidden = !ok;
  if (ok) $("preview").src = URL.createObjectURL(ok);
  $("dropText").textContent = ok ? ok.name : "Drop a photo here or tap to take/choose picture";
});

async function send(data) {
  const res = await fetch("/api/reports", { method: "POST", body: data });
  const body = await res.json();
  if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Check the form and try again.");
  return body;
}

function renderCase(c) {
  const pct = Math.round(c.score * 100), card = el("article", "", "case");
  card.dataset.id = c.id;
  const ring = el("div", "", "ring"); ring.style.setProperty("--p", pct); ring.append(el("span", pct + "%"));
  ring.setAttribute("role", "img"); ring.setAttribute("aria-label", `${pct} percent match`);
  const head = el("div");
  head.append(el("h3", `${c.lost_zone} ↔ ${c.found_zone}`), el("p", `Case ${c.id} • ${c.reason}`));
  const top = el("div", "", "top"); top.append(ring, head);
  const mini = el("ol", "", "mini");
  ["Matched", "Verify owner", "Handover"].forEach((t, i) => mini.append(el("li", t, i === 0 ? "on" : "")));
  const chat = el("div"); chat.append(el("p", c.question, "bubble"));
  const f = el("form"), input = el("input"), btn = el("button", "Send answer");
  input.id = "a-" + c.id; input.required = true; input.maxLength = 300; input.setAttribute("aria-label", "Your answer"); btn.type = "submit";
  f.append(input, btn);
  f.addEventListener("submit", async (e) => {
    e.preventDefault(); btn.disabled = true;
    const mine = el("p", input.value, "bubble me"); f.before(mine);
    try {
      const res = await fetch(`/api/cases/${c.id}/claim`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer: input.value }) });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail);
      if (d.verified) {
        mini.children[1].className = mini.children[2].className = "on";
        f.replaceWith(el("p", d.why, "bubble ok"), el("div", d.handover, "ticket"));
        return;
      }
      f.before(el("p", `${d.why} Tries left: ${d.tries_left}`, "bubble bad")); input.value = "";
    } catch (err) { f.before(el("p", err.message, "bubble bad")); }
    btn.disabled = false; input.focus();
  });
  chat.append(f); card.append(top, mini, chat);
  return card;
}

async function refresh() {
  try {
    const cases = await (await fetch("/api/cases")).json();
    $("count").textContent = cases.length;
    $("empty").hidden = cases.length > 0;
    const known = new Set($$(".case").map((n) => n.dataset.id));
    cases.filter((c) => !known.has(c.id)).forEach((c) => {
      $("cases").prepend(renderCase(c));
      toast(`New match case ${c.id} opened!`);
    });
  } catch { /* offline */ }
}

$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!$$("input,textarea,select", e.target.querySelector('[data-step="3"]')).every((i) => i.reportValidity())) return;
  const btn = $("send"); btn.disabled = true; btn.textContent = "Analyzing report...";
  try {
    const r = await send(new FormData(e.target));
    toast(`Report ${r.id} filed. Detective searching globally.`);
    if (r.imei_registered) {
      $("findHubPanel").hidden = false;
      $("hubMsg").textContent = `IMEI registered for Report ${r.id}. If another user reports a found device with this IMEI, you'll get an instant 99% hardware match.`;
    }
    e.target.reset();
    $("time").value = localTime();
    $("lat").value = "17.3457";
    $("lng").value = "78.5522";
    $("preview").hidden = true;
    $("dropText").textContent = "Drop a photo here or tap to take/choose picture";
    go(1);
    $("board").scrollIntoView();
    setTimeout(refresh, 1000);
  } catch (err) { toast(err.message, false); }
  btn.disabled = false; btn.textContent = "Send to the detective";
});

$("demo").addEventListener("click", async () => {
  const mk = (type, text, location, lat, lng, min) => {
    const d = new FormData();
    Object.entries({ type, text, location, lat, lng, time: localTime(min), contact: "demo@lostdetect.ai" }).forEach(([k, v]) => d.append(k, v));
    return d;
  };
  try {
    await send(mk("FOUND", "Black steel water bottle with a blue dragon sticker, found on bench", "Secunderabad Railway Station", 17.4344, 78.5013, -10));
    await send(mk("LOST", "Lost my black steel water bottle, dent near the base", "Parade Ground Metro", 17.4435, 78.4983, -90));
    toast("Demo reports filed across city locations. Matching now.");
    $("board").scrollIntoView();
    setTimeout(refresh, 1000);
  } catch (err) { toast(err.message, false); }
});

$("time").value = localTime();
initMaps();
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 4000);

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
let installEvent = null;
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvent = e; $("install").hidden = false; });
$("install").addEventListener("click", async () => { if (!installEvent) return; installEvent.prompt(); await installEvent.userChoice; installEvent = null; $("install").hidden = true; });

