"use strict";
// All URLs are relative: under Ingress the page lives at /api/hassio_ingress/<token>/.

const $ = (id) => document.getElementById(id);
const state = { images: [], status: null, currentContentId: null, file: null, tab: "local", tvLoaded: false };

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (res.status === 204) return null;
  const body = res.headers.get("content-type")?.includes("json") ? await res.json() : await res.text();
  if (!res.ok) throw new Error(errorText(body, res.status));
  return body;
}
function errorText(body, status) {
  if (body && typeof body === "object") {
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((d) => d.msg).join(", ");
  }
  return `Fehler ${status}`;
}

let toastTimer;
function toast(text, bad = false) {
  const t = $("toast");
  t.textContent = text;
  t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), bad ? 6000 : 3000);
}
function confirmDialog(text, okLabel = "Löschen", cancelLabel = "Abbrechen") {
  return new Promise((resolve) => {
    const d = $("confirm");
    $("confirm-text").textContent = text;
    $("confirm-ok").textContent = okLabel;
    $("confirm-cancel").textContent = cancelLabel;
    d.addEventListener("close", () => resolve(d.returnValue === "ok"), { once: true });
    d.showModal();
  });
}
const fmtDate = (iso) => new Date(iso).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" });
// ---------------- matte (Passepartout) ----------------
const MATTE_TYPES = {
  modernthin: "Modern schmal", modern: "Modern", modernwide: "Modern breit", flexible: "Flexibel",
  shadowbox: "Schattenbox", panoramic: "Panorama", triptych: "Triptychon", mix: "Mix", squares: "Quadrate",
};
const MATTE_COLORS = {
  polar: ["Polarweiß", "#f4f3ef"], antique: ["Antik", "#e9e0cc"], warm: ["Warm", "#efe4d2"], neutral: ["Neutral", "#d9d7d2"],
  sand: ["Sand", "#d8c8a8"], seafoam: ["Meeresgrün", "#a9c9bf"], sage: ["Salbei", "#b5bfa1"], burgandy: ["Bordeaux", "#6e2633"],
  navy: ["Marine", "#25324d"], apricot: ["Aprikose", "#f0b98d"], byzantine: ["Byzantinisch", "#7d4f8f"],
  lavender: ["Lavendel", "#c7bce0"], redorange: ["Rotorange", "#d9573a"], skyblue: ["Himmelblau", "#9cc6e6"],
  turqoise: ["Türkis", "#3fa9a5"], black: ["Schwarz", "#1c1c1c"],
};
const FALLBACK_MATTES = { types: ["modernthin", "modern", "modernwide", "flexible", "shadowbox"], colors: ["polar", "antique", "warm", "neutral", "black"] };
const titleCase = (x) => x.charAt(0).toUpperCase() + x.slice(1);
function paintMatte(card, id) {
  const [t, c] = (id && id !== "none") ? id.split("_") : ["none", null];
  card.dataset.matte = t;
  if (t === "shadowbox") card.dataset.shadow = ""; else delete card.dataset.shadow;
  if (c) card.querySelector(".matte").style.setProperty("--mat", (MATTE_COLORS[c] || [0, "#f4f3ef"])[1]);
}
function matteLabel(id) {
  if (!id || id === "none") return "Ohne Passepartout";
  const [t, c] = id.split("_");
  return `${MATTE_TYPES[t] || titleCase(t)}, ${(MATTE_COLORS[c] || [titleCase(c || "")])[0]}`;
}
let matteCatalog = null;
async function loadMatteCatalog() {
  if (matteCatalog) return matteCatalog;
  try { matteCatalog = { ...(await api("api/frame/mattes")), fromTv: true }; }
  catch { matteCatalog = { ...FALLBACK_MATTES, fromTv: false }; }
  return matteCatalog;
}
async function pickMatte(current, thumbUrl) {
  const cat = await loadMatteCatalog();
  const d = $("matte-dialog");
  const [curType, curColor] = (current && current !== "none") ? current.split("_") : ["none", null];
  const types = $("matte-types"), colors = $("matte-colors"), preview = $("matte-preview");
  types.querySelectorAll("label").forEach((n) => n.remove());
  colors.querySelectorAll("label").forEach((n) => n.remove());
  const addChip = (value, text) => {
    const l = document.createElement("label");
    l.innerHTML = '<input type="radio" name="mtype"><span></span>';
    l.firstChild.value = value; l.firstChild.checked = value === curType;
    l.lastChild.textContent = text;
    types.append(l);
  };
  addChip("none", "Ohne");
  cat.types.forEach((t) => addChip(t, MATTE_TYPES[t] || titleCase(t)));
  cat.colors.forEach((c, i) => {
    const l = document.createElement("label");
    l.innerHTML = '<input type="radio" name="mcolor"><span></span>';
    l.firstChild.value = c;
    l.firstChild.checked = c === curColor || (!curColor && i === 0);
    const [name, hex] = MATTE_COLORS[c] || [titleCase(c), "#cccccc"];
    l.lastChild.style.setProperty("--sw", hex);
    l.title = name; l.lastChild.setAttribute("aria-label", name);
    colors.append(l);
  });
  $("matte-preview-img").src = thumbUrl || "";
  $("matte-note").textContent = cat.fromTv ? "" : "Die Liste kam nicht vom Fernseher; nicht jede Variante ist sicher verfügbar.";
  const value = () => {
    const t = types.querySelector("input:checked")?.value || "none";
    if (t === "none") return "none";
    return `${t}_${colors.querySelector("input:checked")?.value || cat.colors[0]}`;
  };
  const sync = () => {
    const t = types.querySelector("input:checked")?.value || "none";
    preview.dataset.type = t;
    colors.hidden = t === "none";
    const c = colors.querySelector("input:checked")?.value;
    preview.querySelector(".mp-mat").style.setProperty("--mat", (MATTE_COLORS[c] || [0, "#f4f3ef"])[1]);
  };
  types.onchange = colors.onchange = sync;
  sync();
  return new Promise((resolve) => {
    d.addEventListener("close", () => resolve(d.returnValue === "ok" ? value() : null), { once: true });
    d.returnValue = "";
    d.showModal();
  });
}

const fmtBytes = (n) => (n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.round(n / 1024) + " kB");

// ---------------- status ----------------
const POWER = { art: "Art Mode", tv: "TV-Betrieb", on: "Eingeschaltet", standby: "Standby", off: "Ausgeschaltet" };

async function loadStatus() {
  const el = $("tv-status");
  try {
    const s = await api("api/frame/status");
    state.status = s;
    const f = s.frame;
    let cls = "bad", text;
    if (!f.configured) text = "Nicht eingerichtet – IP-Adresse in der Add-on-Konfiguration eintragen";
    else if (!f.paired) { cls = "warn"; text = "Noch nicht gekoppelt – unter Einstellungen koppeln"; }
    else if (!f.reachable) text = f.error || "Nicht erreichbar";
    else {
      cls = f.error ? "warn" : "ok";
      text = "Verbunden · " + (f.art_mode === true ? "Art Mode" : f.art_mode === false ? "TV-Betrieb" : POWER[f.power_state] || f.power_state);
      if (f.error) text += " · " + f.error;
    }
    el.className = "status " + cls;
    el.lastElementChild.textContent = text;
    const am = $("artmode");
    am.disabled = !(f.reachable && f.paired && f.art_mode !== null);
    am.checked = f.art_mode === true;

    state.currentContentId = f.current?.content_id || null;
    const local = s.current_local_image;
    const nf = $("now-frame");
    if (local) {
      nf.innerHTML = `<img alt="" src="api/images/${local.id}/thumbnail">`;
      $("now-title").textContent = local.title;
    } else if (state.currentContentId) {
      nf.innerHTML = `<img alt="" src="api/frame/remote-images/${encodeURIComponent(state.currentContentId)}/thumbnail" onerror="this.remove()">`;
      $("now-title").textContent = "Bild " + state.currentContentId;
    } else {
      nf.innerHTML = "<span>Kein Bild</span>";
      $("now-title").textContent = "";
    }
    if (s.home_assistant?.name) $("tv-name").textContent = s.home_assistant.name;
    markOnTv();
  } catch (e) {
    el.className = "status bad";
    el.lastElementChild.textContent = e.message;
  }
}

$("artmode").addEventListener("change", async (ev) => {
  const on = ev.target.checked;
  ev.target.disabled = true;
  try {
    await api("api/frame/artmode", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ on }) });
    toast(on ? "Art Mode eingeschaltet" : "Art Mode ausgeschaltet");
  } catch (e) { ev.target.checked = !on; toast(e.message, true); }
  ev.target.disabled = false;
  setTimeout(loadStatus, 1500);
});

$("btn-random").addEventListener("click", async (ev) => {
  const b = ev.currentTarget;
  b.disabled = true;
  try {
    const res = await api("api/frame/random", { method: "POST" });
    toast(`„${res.title}“ wird angezeigt`);
    await refreshAll();
  } catch (e) { toast(e.message, true); }
  b.disabled = false;
});

// ---------------- local gallery ----------------
async function loadImages() {
  state.images = await api("api/images");
  $("count-local").textContent = state.images.length ? state.images.length : "";
  renderLocal();
}
function renderLocal() {
  const grid = $("panel-local");
  grid.replaceChildren();
  if (!state.images.length) {
    grid.innerHTML = '<div class="empty"><strong>Noch keine Bilder gespeichert.</strong>Lade oben dein erstes Bild hoch.</div>';
    return;
  }
  const tpl = $("tpl-card");
  for (const img of state.images) {
    const card = tpl.content.firstElementChild.cloneNode(true);
    card.dataset.id = img.id;
    card.dataset.contentId = img.tv_content_id || "";
    const pic = card.querySelector("img");
    pic.src = img.thumbnail_url;
    pic.alt = img.title;
    card.querySelector(".label-title").textContent = img.title;
    card.querySelector(".label-meta").textContent =
      `${fmtDate(img.created_at)} · Original ${img.source_width}×${img.source_height} · ${img.fit_mode === "crop" ? "zugeschnitten" : "eingepasst"} · ${matteLabel(img.matte)}`;
    paintMatte(card, img.matte);
    card.querySelector(".show").addEventListener("click", (ev) => showLocal(img, ev.currentTarget));
    card.querySelector(".matte-btn").addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      const m = await pickMatte(img.matte, img.thumbnail_url);
      if (m === null || m === img.matte) return;
      await applyMatte(btn, `api/images/${img.id}/matte`, m,
        img.tv_content_id ? "auf dem Fernseher geändert" : "gespeichert – gilt beim Anzeigen");
    });
    card.querySelector(".plan-btn").addEventListener("click", () => planImage(img));
    const plan = (state.schedules || []).find((p) => p.image_id === img.id && p.status === "pending");
    if (plan) card.querySelector(".label-meta").textContent += ` · geplant ${plan.run_at_text}`;
    card.querySelector(".del").addEventListener("click", () => deleteLocal(img));
    card.querySelector(".dl").href = `api/images/${img.id}/file?download=true`;
    grid.append(card);
  }
  markOnTv();
}
function markOnTv() {
  document.querySelectorAll("#panel-local .card, #panel-tv .card").forEach((c) => {
    const on = !!state.currentContentId && c.dataset.contentId === state.currentContentId;
    c.classList.toggle("on-tv", on);
    const b = c.querySelector(".show");
    if (b) { b.textContent = on ? "Läuft gerade" : "Anzeigen"; b.disabled = on; }
  });
}
async function applyMatte(btn, url, matte, doneText) {
  btn.disabled = true;
  try {
    const res = await api(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ matte }) });
    const old = res?.replaced_tv_content_id;
    if (old) {
      toast(matte === "none"
        ? "Ohne Passepartout: die Version in voller Auflösung ist jetzt auf dem Fernseher"
        : `${matteLabel(matte)}: passende Version auf dem Fernseher`);
      await refreshAll();
      const del = await confirmDialog(
        (matte === "none"
          ? "Die Version in voller Auflösung wurde neu auf den Fernseher geladen. "
          : "Der Fernseher lässt das Passepartout nicht nachträglich ändern. Deshalb wurde eine neue Version mit diesem Passepartout hochgeladen. ")
        + `Die bisherige Version (${old}) liegt noch auf dem Fernseher. Behältst du sie, wird sie beim Zurückwechseln wiederverwendet statt neu hochgeladen. Soll sie gelöscht werden?`,
        "Vom Fernseher löschen", "Behalten");
      if (del) {
        await api(`api/frame/remote-images/${encodeURIComponent(old)}?confirm=true`, { method: "DELETE" });
        toast(`${old} vom Fernseher gelöscht`);
      }
    } else {
      toast(`${matteLabel(matte)}: ${doneText}`);
    }
    await loadImages();
    if (state.tab === "tv") await loadTv();
  } catch (e) { toast(e.message, true); }
  btn.disabled = false;
}

async function showLocal(img, btn) {
  btn.disabled = true;
  btn.textContent = img.tv_content_id ? "Wird gewählt …" : "Wird übertragen …";
  try {
    await api(`api/images/${img.id}/display`, { method: "POST" });
    toast(`„${img.title}“ wird angezeigt`);
    await refreshAll();
  } catch (e) { toast(e.message, true); btn.textContent = "Anzeigen"; }
  btn.disabled = false;
}
async function deleteFromTv(it, btn) {
  const name = it.local_title ? `„${it.local_title}“ (${it.content_id})` : it.content_id;
  const showing = it.content_id === state.currentContentId;
  const text = `${name} vom Fernseher löschen? Das lässt sich nicht rückgängig machen.`
    + (it.local_id ? " Das Original bleibt in der Galerie gespeichert und kann wieder angezeigt werden."
                   : " Das Bild liegt nur auf dem Fernseher – es ist danach endgültig weg.")
    + (showing ? " Es wird gerade angezeigt; der Fernseher wechselt danach zu einem anderen Bild." : "");
  if (!(await confirmDialog(text, "Vom Fernseher löschen"))) return;
  btn.disabled = true;
  try {
    await api(`api/frame/remote-images/${encodeURIComponent(it.content_id)}?confirm=true`, { method: "DELETE" });
    toast(`${it.local_title || it.content_id} vom Fernseher gelöscht`);
    await Promise.all([loadTv(), loadImages(), loadStatus()]);
  } catch (e) { toast(e.message, true); btn.disabled = false; }
}

async function deleteLocal(img) {
  const ok = await confirmDialog(`„${img.title}“ aus der Galerie löschen? Ein bereits auf den Fernseher übertragenes Bild bleibt dort erhalten.`);
  if (!ok) return;
  try {
    await api(`api/images/${img.id}`, { method: "DELETE" });
    toast("Bild gelöscht");
    await loadImages();
  } catch (e) { toast(e.message, true); }
}

// ---------------- TV gallery ----------------
async function loadTv() {
  const grid = $("panel-tv");
  grid.innerHTML = '<div class="empty">Bilder werden vom Fernseher geladen …</div>';
  try {
    const res = await api("api/frame/remote-images");
    state.tvLoaded = true;
    grid.replaceChildren();
    if (!res.supported) {
      grid.innerHTML = `<div class="empty"><strong>Der Fernseher liefert gerade keine Bildliste.</strong></div>`;
      grid.firstElementChild.append(res.message || "Prüfe unter Einstellungen, ob er gekoppelt und eingeschaltet ist.");
      return;
    }
    if (!res.images.length) {
      grid.innerHTML = '<div class="empty"><strong>Auf dem Fernseher sind keine eigenen Bilder gespeichert.</strong>Bilder aus dem Art Store werden hier nicht angezeigt.</div>';
      return;
    }
    const tpl = $("tpl-card");
    for (const it of res.images) {
      const card = tpl.content.firstElementChild.cloneNode(true);
      card.querySelector(".dl").remove();  // the TV only hands out previews
      card.dataset.contentId = it.content_id;
      const pic = card.querySelector("img");
      pic.src = it.thumbnail_url;
      pic.alt = it.local_title || it.content_id;
      pic.addEventListener("error", () => {
        if (it.local_id) pic.src = `api/images/${it.local_id}/thumbnail`;
        else { pic.alt = ""; pic.removeAttribute("src"); }
      }, { once: true });
      card.querySelector(".label-title").textContent = it.local_title || it.content_id;
      const meta = [it.local_id ? "Aus The Frame Bridge" : "Nur auf dem Fernseher"];
      if (it.width && it.height) meta.push(`${it.width}×${it.height}`);
      if (it.image_date) meta.push(it.image_date.split(" ")[0].replaceAll(":", "-"));
      meta.push(matteLabel(it.matte_id));
      paintMatte(card, it.matte_id);
      card.querySelector(".label-meta").textContent = meta.join(" · ");
      card.querySelector(".matte-btn").addEventListener("click", async (ev) => {
        const btn = ev.currentTarget;
        const m = await pickMatte(it.matte_id || "none", pic.src);
        if (m === null || m === (it.matte_id || "none")) return;
        await applyMatte(btn, `api/frame/remote-images/${encodeURIComponent(it.content_id)}/matte`, m,
          "auf dem Fernseher geändert");
      });
      const delBtn = card.querySelector(".del");
      delBtn.title = delBtn.ariaLabel = "Vom Fernseher löschen";
      delBtn.addEventListener("click", () => deleteFromTv(it, delBtn));
      card.querySelector(".show").addEventListener("click", async (ev) => {
        const b = ev.currentTarget;
        b.disabled = true;
        try {
          await api(`api/frame/remote-images/${encodeURIComponent(it.content_id)}/display`, { method: "POST" });
          toast("Bild wird angezeigt");
          await loadStatus();
        } catch (e) { toast(e.message, true); }
        b.disabled = false;
      });
      grid.append(card);
    }
    markOnTv();
  } catch (e) {
    grid.innerHTML = '<div class="empty"><strong>Bildliste nicht abrufbar.</strong></div>';
    grid.firstElementChild.append(e.message);
  }
}

document.querySelectorAll(".tabs button").forEach((b) =>
  b.addEventListener("click", () => {
    state.tab = b.dataset.tab;
    document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    $("panel-local").hidden = state.tab !== "local";
    $("panel-tv").hidden = state.tab !== "tv";
    if (state.tab === "tv") loadTv();
  })
);

// ---------------- upload ----------------
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => pickFile(e.dataTransfer.files[0]));
$("file").addEventListener("change", (e) => pickFile(e.target.files[0]));

let previewUrl;
function pickFile(f) {
  if (!f) return;
  if (!["image/jpeg", "image/png"].includes(f.type)) { toast("Bitte eine JPG- oder PNG-Datei wählen.", true); return; }
  const maxMb = state.settings?.max_upload_mb || 25;
  if (f.size > maxMb * 1048576) { toast(`Die Datei ist größer als ${maxMb} MB.`, true); return; }
  state.file = f;
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = URL.createObjectURL(f);
  $("prep-img").src = previewUrl;
  $("prep-bg").style.backgroundImage = `url("${previewUrl}")`;
  $("title").value = f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim();
  $("upload-msg").textContent = "";
  $("upload-msg").className = "msg";
  state.uploadMatte = state.settings?.matte || "none";
  $("upload-matte-label").textContent = matteLabel(state.uploadMatte);
  drop.hidden = true;
  $("prep").hidden = false;
  $("title").focus();
}
$("mode").addEventListener("change", () => {
  const mode = document.querySelector('input[name="mode"]:checked').value;
  $("prep-preview").dataset.mode = mode;
  $("mode-hint").textContent = mode === "fit"
    ? "Das ganze Bild bleibt sichtbar, freie Flächen werden unscharf aufgefüllt."
    : "Das Bild füllt den Bildschirm, die Ränder werden abgeschnitten.";
});
function resetUpload() {
  state.file = null;
  $("file").value = "";
  $("prep").hidden = true;
  $("progress").hidden = true;
  $("bar").style.width = "0";
  drop.hidden = false;
}
$("btn-cancel").addEventListener("click", resetUpload);
$("btn-upload-matte").addEventListener("click", async () => {
  const m = await pickMatte(state.uploadMatte || "none", previewUrl);
  if (m === null) return;
  state.uploadMatte = m;
  $("upload-matte-label").textContent = matteLabel(m);
});

$("prep").addEventListener("submit", (ev) => {
  ev.preventDefault();
  if (!state.file) return;
  const fd = new FormData();
  fd.append("file", state.file);
  fd.append("title", $("title").value);
  fd.append("mode", document.querySelector('input[name="mode"]:checked').value);
  fd.append("display", $("display-now").checked ? "true" : "false");
  fd.append("matte", state.uploadMatte || "none");
  const msg = $("upload-msg");
  const btn = $("btn-upload");
  btn.disabled = true;
  $("progress").hidden = false;
  msg.className = "msg";
  msg.textContent = "Wird hochgeladen …";

  const xhr = new XMLHttpRequest();
  xhr.open("POST", "api/images");
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    const p = Math.round((e.loaded / e.total) * 100);
    $("bar").style.width = p + "%";
    if (p === 100) msg.textContent = $("display-now").checked ? "Wird vorbereitet und an den Fernseher gesendet …" : "Wird vorbereitet …";
  };
  xhr.onload = async () => {
    btn.disabled = false;
    let body = null;
    try { body = JSON.parse(xhr.responseText); } catch { /* not json */ }
    if (xhr.status !== 201) {
      msg.className = "msg bad";
      msg.textContent = errorText(body, xhr.status);
      return;
    }
    resetUpload();
    if (body.display_error) toast(`Gespeichert, aber nicht angezeigt: ${body.display_error}`, true);
    else toast(body.displayed ? `„${body.title}“ wird angezeigt` : `„${body.title}“ gespeichert`);
    await refreshAll();
  };
  xhr.onerror = () => { btn.disabled = false; msg.className = "msg bad"; msg.textContent = "Verbindung unterbrochen. Bitte erneut versuchen."; };
  xhr.send(fd);
});

// ---------------- views ----------------
let inSettings = false;  // any view other than the gallery
let view = "main";
function showView(v) {
  view = view === v ? "main" : v;
  inSettings = view !== "main";
  for (const n of ["main", "todo", "settings"]) $("view-" + n).hidden = view !== n;
  $("settings-label").textContent = view === "settings" ? "Zur Galerie" : "Einstellungen";
  $("todo-label").textContent = view === "todo" ? "Zur Galerie" : "Todo-Liste";
  if (view === "settings") loadSettings();
  if (view === "todo") loadTodo();
  if (view === "main") refreshAll();
}
$("btn-settings").addEventListener("click", () => showView("settings"));
$("btn-todo").addEventListener("click", () => showView("todo"));

// ---------------- to-do ----------------
const todo = { data: null, poll: null };
const ICON_X = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
const TODO_STATUS = { ok: ["ok", "Bild aktuell"], rendering: ["warn", "Bild wird erzeugt …"],
  error: ["bad", "Bild nicht aktualisiert"], none: ["", "Noch kein Bild"] };

function todoMsg(text, bad = false) {
  const m = $("todo-msg");
  m.textContent = text || "";
  m.className = "msg" + (text ? (bad ? " bad" : " ok") : "");
  if (text && text !== "Wird übertragen …") toast(text, bad);
}
async function todoCall(path, opts, okText) {
  document.querySelector("#view-todo").classList.add("busy");
  todoMsg(opts && opts.method !== "GET" ? "Wird übertragen …" : "");
  try {
    const d = await api(path, opts);
    renderTodo(d);
    todoMsg(d.note || okText || "");
    return d;
  } catch (e) {
    todoMsg(e.message, true);
    return null;
  } finally {
    document.querySelector("#view-todo").classList.remove("busy");
  }
}
const jsonOpts = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const todoChange = (changes, okText) =>
  todoCall("api/todo", jsonOpts("PATCH", { changes, display: $("todo-display").checked }), okText);

async function loadTodo() {
  try { renderTodo(await api("api/todo")); } catch (e) { todoMsg(e.message, true); }
}

function renderTodo(d) {
  todo.data = d;
  const exists = d.exists;
  $("todo-title-h").textContent = exists ? d.title : "Noch keine Todo-Liste";
  const [cls, text] = TODO_STATUS[d.image_status] || ["", d.image_status];
  const st = $("todo-status");
  st.className = "status " + cls;
  st.lastElementChild.textContent = text + (d.image_error ? " – " + d.image_error : "");
  const mode = d.source === "image" ? "eigenes Bild, Haken setzt das Add-on" : d.render_mode === "ai" ? "KI malt alles" : "Hybrid";
  $("todo-meta").textContent = exists
    ? `${(d.categories || []).length ? d.open_items + " offen"
        : (d.image_boxes || []).filter((b) => b.done).length + " von " + (d.image_boxes || []).length + " abgehakt"} · ${mode}${d.style ? " · Stil: " + d.style : ""}${d.ai_configured ? "" : " · keine KI eingerichtet (openai_api_key)"}`
    : (d.ai_configured ? "Lege unten eine Liste an oder übernimm ein Bild." : "Lege unten eine Liste an. Für KI-Hintergründe und Bilder openai_api_key in der Konfiguration setzen.");
  for (const id of ["todo-show", "todo-restyle-btn", "todo-clear"]) $(id).disabled = !exists;
  $("todo-edit").hidden = !exists || (d.source === "image" && !(d.categories || []).length);
  if (!exists) $("todo-restyle").hidden = true;
  $("todo-new-wrap").open = !exists || $("todo-new-wrap").open;

  const img = $("todo-img");
  const hasImg = exists && d.image_updated_at;
  const ownPicture = exists && d.source === "image" && hasImg;
  img.hidden = !hasImg;
  $("todo-noimg").hidden = !!hasImg;
  $("todo-preview").hidden = ownPicture;
  $("todo-canvas").hidden = !ownPicture;
  $("todo-canvas-hint").hidden = !(ownPicture && (d.image_boxes || []).length);
  if (ownPicture) {
    $("todo-canvas-img").src = "api/todo/canvas?t=" + encodeURIComponent(d.image_updated_at);
    const spots = $("todo-hotspots");
    spots.replaceChildren();
    for (const bx of d.image_boxes || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "hotspot";
      Object.assign(btn.style, { left: bx.x * 100 + "%", top: bx.y * 100 + "%", width: bx.w * 100 + "%", height: bx.h * 100 + "%" });
      btn.title = (bx.text || `Kästchen ${bx.index + 1}`) + (bx.done ? " – erledigt" : "");
      btn.setAttribute("aria-label", btn.title);
      btn.onclick = () => todoCall(`api/todo/boxes/${bx.index}`,
        jsonOpts("POST", { done: !bx.done, display: $("todo-display").checked }),
        bx.done ? "Wieder offen." : "Abgehakt.");
      spots.append(btn);
    }
  } else if (hasImg) img.src = "api/todo/picture?t=" + encodeURIComponent(d.image_updated_at);
  const structuralOk = d.source !== "image" || d.ai_configured;
  $("todo-newcat").hidden = !structuralOk;

  const wrap = $("todo-cats");
  wrap.replaceChildren();
  for (const c of d.categories || []) {
    const box = document.createElement("div");
    box.className = "todo-cat";
    const head = document.createElement("div");
    head.className = "todo-cat-head";
    head.innerHTML = `<span></span><button class="icon-btn del" type="button" title="Kategorie entfernen">${ICON_X}</button>`;
    head.firstChild.textContent = c.name;
    head.lastChild.onclick = async () => {
      if (await confirmDialog(`Kategorie „${c.name}“ mit allen Einträgen entfernen?`, "Entfernen"))
        todoChange([{ action: "remove_category", category: c.name }], "Kategorie entfernt.");
    };
    box.append(head);
    for (const it of c.items) {
      const row = document.createElement("label");
      row.className = "todo-item" + (it.done ? " done" : "");
      row.innerHTML = `<input type="checkbox"><span></span><button class="icon-btn del" type="button" title="Eintrag entfernen">${ICON_X}</button>`;
      row.children[0].checked = it.done;
      row.children[1].textContent = it.text;
      row.children[0].onchange = (e) => todoChange(
        [{ action: e.target.checked ? "done" : "undone", category: c.name, item: it.text }],
        e.target.checked ? `„${it.text}“ erledigt.` : `„${it.text}“ wieder offen.`);
      row.children[2].onclick = (e) => {
        e.preventDefault();
        todoChange([{ action: "remove", category: c.name, item: it.text }], `„${it.text}“ entfernt.`);
      };
      box.append(row);
    }
    if (!structuralOk) { wrap.append(box); continue; }
    const add = document.createElement("form");
    add.className = "todo-add";
    add.innerHTML = '<input type="text" maxlength="120" placeholder="Eintrag hinzufügen …">';
    add.onsubmit = (e) => {
      e.preventDefault();
      const v = add.firstChild.value.trim();
      if (v) todoChange([{ action: "add", category: c.name, item: v }], `„${v}“ hinzugefügt.`);
    };
    box.append(add);
    wrap.append(box);
  }

  clearTimeout(todo.poll);
  if (d.image_status === "rendering" && view === "todo") todo.poll = setTimeout(loadTodo, 3000);
}

$("todo-newcat").addEventListener("submit", (e) => {
  e.preventDefault();
  const cat = $("todo-newcat-name").value.trim(), item = $("todo-newcat-item").value.trim();
  if (cat && item) todoChange([{ action: "add", category: cat, item }], `Kategorie „${cat}“ angelegt.`)
    .then((d) => { if (d) $("todo-newcat").reset(); });
});

function parseTodoText(text) {
  return text.split("\n").map((l) => l.trim()).filter(Boolean).map((line) => {
    const i = line.indexOf(":");
    const name = (i >= 0 ? line.slice(0, i) : "Aufgaben").trim() || "Aufgaben";
    const rest = i >= 0 ? line.slice(i + 1) : line;
    const items = rest.split(",").map((t) => t.trim()).filter(Boolean).map((t) => {
      const done = /^\*|\*$|^\[x\]/i.test(t);
      return { text: t.replace(/^\[x\]\s*|^\*\s*|\s*\*$/gi, "").trim(), done };
    }).filter((it) => it.text);
    return { name, items };
  });
}

$("todo-new").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (todo.data?.exists && !(await confirmDialog("Die bestehende Todo-Liste wird ersetzt. Fortfahren?", "Ersetzen"))) return;
  const body = {
    title: $("todo-new-title").value.trim() || null,
    categories: parseTodoText($("todo-new-text").value),
    style: $("todo-new-style").value.trim() || null,
    render_mode: document.querySelector("input[name=nmode]:checked").value,
    display: true,
  };
  const d = await todoCall("api/todo", jsonOpts("PUT", body), "Liste angelegt.");
  if (d) { $("todo-new").reset(); $("todo-new-wrap").open = false; }
});

$("todo-file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  if (todo.data?.exists && !(await confirmDialog("Die bestehende Todo-Liste wird durch das Bild ersetzt. Fortfahren?", "Ersetzen"))) return;
  const fd = new FormData();
  fd.append("file", f);
  fd.append("display", "true");
  const typed = $("todo-new-text").value.trim();
  if (typed) fd.append("categories", JSON.stringify(parseTodoText(typed)));
  if ($("todo-new-title").value.trim()) fd.append("title", $("todo-new-title").value.trim());
  todoMsg(typed || !todo.data?.ai_configured ? "Bild wird übernommen …" : "Die KI liest die Liste aus …");
  const d = await todoCall("api/todo/image", { method: "POST", body: fd }, "Bild übernommen.");
  if (d) $("todo-new-wrap").open = false;
});

$("todo-show").addEventListener("click", () => todoCall("api/todo/display", { method: "POST" }, "Wird auf dem Fernseher gezeigt."));
$("todo-restyle-btn").addEventListener("click", () => {
  const p = $("todo-restyle");
  p.hidden = !p.hidden;
  if (!p.hidden) {
    $("todo-restyle-style").value = todo.data?.style || "";
    const m = todo.data?.source === "image" ? "ai" : todo.data?.render_mode || "hybrid";
    document.querySelector(`input[name=rmode][value=${m}]`).checked = true;
  }
});
$("todo-restyle-go").addEventListener("click", async () => {
  const d = await todoCall("api/todo/restyle", jsonOpts("POST", {
    style: $("todo-restyle-style").value.trim(),
    render_mode: document.querySelector("input[name=rmode]:checked").value, display: true,
  }), "Neu gestaltet.");
  if (d) $("todo-restyle").hidden = true;
});
$("todo-clear").addEventListener("click", async () => {
  if (await confirmDialog("Todo-Liste samt Bild in der Galerie und auf dem Fernseher löschen?"))
    todoCall("api/todo", { method: "DELETE" }, "Liste gelöscht.");
});

function kv(el, rows) {
  el.replaceChildren();
  for (const [k, v] of rows) {
    const dt = document.createElement("dt"); dt.textContent = k;
    const dd = document.createElement("dd"); dd.textContent = v;
    el.append(dt, dd);
  }
}
async function loadSettings() {
  try {
    const s = await api("api/settings");
    state.settings = s;
    kv($("set-tv"), [
      ["IP-Adresse", s.tv_host || "nicht eingestellt"],
      ["Media Player", s.media_player_entity || "nicht eingestellt"],
      ["Kopplung", s.paired ? "gekoppelt (eigenes Token)" : "nicht gekoppelt"],
      ["Standard-Passepartout", matteLabel(s.matte)],
      ["Add-on-Version", s.version],
    ]);
    kv($("set-storage"), [
      ["Gespeicherte Bilder", String(s.image_count)],
      ["Belegter Speicher", fmtBytes(s.storage_bytes)],
      ["Maximale Upload-Größe", s.max_upload_mb + " MB"],
    ]);
    kv($("set-api"), [
      ["Status", s.api_enabled ? `aktiv auf Port ${s.api_port} (Container)` : "ausgeschaltet"],
      ["Öffentliche Adresse", s.public_url || "nicht eingestellt (Option public_url)"],
      ["MCP-Server", s.public_url ? `${s.public_url}/mcp` : "–"],
    ]);
    loadAssistants();
    const dev = $("set-devices");
    dev.replaceChildren();
    if (s.discovery_error) dev.textContent = "Abfrage fehlgeschlagen: " + s.discovery_error;
    else if (!s.devices.length) dev.textContent = "Keine Geräte der Samsung-Integration gefunden.";
    for (const d of s.devices) {
      const box = document.createElement("div");
      box.className = "device";
      const name = document.createElement("strong");
      name.textContent = d.name || "Unbenanntes Gerät";
      const ul = document.createElement("ul");
      for (const e of d.entities) {
        const li = document.createElement("li");
        const c = document.createElement("code"); c.textContent = e.entity_id;
        li.append(c, ` – ${e.state}`);
        if (e.entity_id === s.media_player_entity) li.append(" (ausgewählt)");
        ul.append(li);
      }
      box.append(name, ul);
      dev.append(box);
    }
  } catch (e) { toast(e.message, true); }
}

async function loadAssistants() {
  const box = $("set-assistants");
  try {
    const r = await api("api/settings/assistants");
    box.replaceChildren();
    if (!r.assistants.length) { box.textContent = "Noch kein Assistent verbunden."; return; }
    const ul = document.createElement("ul"); ul.className = "assistants";
    for (const a of r.assistants) {
      const li = document.createElement("li");
      li.textContent = `${a.client_name} – verbunden seit ${new Date(a.since * 1000).toLocaleString("de-DE")}`;
      ul.append(li);
    }
    box.append(ul);
  } catch (e) { box.textContent = e.message; }
}
$("btn-revoke").addEventListener("click", async () => {
  const ok = await confirmDialog("Alle verbundenen KI-Assistenten abmelden? Sie müssen sich danach neu anmelden.", "Abmelden");
  if (!ok) return;
  try { await api("api/settings/assistants/revoke", { method: "POST" }); toast("Alle Assistenten abgemeldet"); loadAssistants(); }
  catch (e) { toast(e.message, true); }
});

$("btn-pair").addEventListener("click", async (ev) => {
  const b = ev.currentTarget, msg = $("pair-msg");
  b.disabled = true;
  msg.className = "msg";
  msg.textContent = "Bitte jetzt die Abfrage auf dem Fernseher bestätigen …";
  try {
    const r = await api("api/settings/pair", { method: "POST" });
    msg.className = r.paired ? "msg ok" : "msg bad";
    msg.textContent = r.paired ? "Gekoppelt." : "Der Fernseher hat kein Token geliefert. Bitte erneut versuchen.";
    loadSettings(); loadStatus();
  } catch (e) { msg.className = "msg bad"; msg.textContent = e.message; }
  b.disabled = false;
});

$("btn-diag").addEventListener("click", async (ev) => {
  const b = ev.currentTarget, out = $("diag");
  b.disabled = true;
  out.hidden = false;
  out.textContent = "Teste …";
  const report = {};
  try { report.status = (await api("api/frame/status")).frame; } catch (e) { report.status = "Fehler: " + e.message; }
  try {
    const r = await api("api/frame/remote-images");
    report.bildliste = r.supported ? `${r.images.length} eigene Bilder auf dem Fernseher` : "nicht verfügbar: " + r.message;
  } catch (e) { report.bildliste = "Fehler: " + e.message; }
  out.textContent = JSON.stringify(report, null, 2);
  b.disabled = false;
});

$("btn-token").addEventListener("click", async () => {
  try { const r = await api("api/settings/api-token"); $("token").textContent = r.token; $("token-box").hidden = false; }
  catch (e) { toast(e.message, true); }
});
$("btn-rotate").addEventListener("click", async () => {
  const ok = await confirmDialog("Neues Token erzeugen? Das alte Token funktioniert danach nicht mehr, und alle verbundenen KI-Assistenten werden abgemeldet.", "Neues Token");
  if (!ok) return;
  try { const r = await api("api/settings/api-token/rotate", { method: "POST" }); $("token").textContent = r.token; $("token-box").hidden = false; toast("Neues Token erzeugt"); }
  catch (e) { toast(e.message, true); }
});
$("btn-copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("token").textContent); toast("Token kopiert"); }
  catch { toast("Kopieren nicht möglich, bitte manuell markieren.", true); }
});

// ---------------- schedules ----------------
const pad = (n) => String(n).padStart(2, "0");
const localInput = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
function nextMidnight() { const d = new Date(); d.setHours(24, 0, 0, 0); return d; }

async function loadSchedules() {
  let res;
  try { res = await api("api/schedules"); } catch { return; }
  state.schedules = res.schedules;
  const open = res.schedules.filter((p) => p.status === "pending");
  const recent = res.schedules.filter((p) => p.status !== "pending" && p.status !== "cancelled"
    && Date.now() - new Date(p.done_at || p.run_at).getTime() < 24 * 3600 * 1000);
  const list = $("planned-list");
  list.replaceChildren();
  $("planned").hidden = !open.length && !recent.length;
  const STATUS = { done: "Angezeigt", failed: "Fehlgeschlagen", missed: "Verpasst" };
  for (const p of [...open, ...recent]) {
    const li = document.createElement("li");
    const img = document.createElement("img");
    img.alt = ""; img.src = `api/images/${p.image_id}/thumbnail`;
    const text = document.createElement("div"); text.className = "pl-text";
    const when = document.createElement("span"); when.className = "pl-when";
    when.textContent = `${p.run_at_text} Uhr`;
    const sub = document.createElement("span"); sub.className = "pl-sub";
    if (p.status === "pending") {
      sub.textContent = `${p.title || "Bild"} · ${p.prepared ? "liegt bereit auf dem Fernseher" : "wird zur Zeit übertragen"}`;
      if (p.error) { sub.textContent += ` · ${p.error}`; sub.classList.add("warn"); }
    } else {
      sub.textContent = `${p.title || "Bild"} · ${STATUS[p.status] || p.status}${p.error ? " · " + p.error : ""}`;
      if (p.status !== "done") sub.classList.add("warn");
    }
    text.append(when, sub);
    li.append(img, text);
    if (p.status === "pending") {
      const cancel = document.createElement("button");
      cancel.className = "btn ghost small"; cancel.type = "button"; cancel.textContent = "Abbrechen";
      cancel.addEventListener("click", async () => {
        if (!(await confirmDialog(`Anzeige von „${p.title}“ am ${p.run_at_text} Uhr abbrechen?`, "Planung abbrechen", "Behalten"))) return;
        try { await api(`api/schedules/${p.id}`, { method: "DELETE" }); toast("Planung abgebrochen"); await refreshAll(); }
        catch (e) { toast(e.message, true); }
      });
      li.append(cancel);
    }
    list.append(li);
  }
}

async function planImage(img) {
  const d = $("plan-dialog");
  $("plan-title").textContent = `„${img.title}“`;
  $("plan-at").min = localInput(new Date(Date.now() + 60000));
  $("plan-at").value = localInput(nextMidnight());
  $("plan-midnight").onclick = () => { $("plan-at").value = localInput(nextMidnight()); };
  d.returnValue = "";
  const ok = await new Promise((resolve) => {
    d.addEventListener("close", () => resolve(d.returnValue === "ok"), { once: true });
    d.showModal();
  });
  if (!ok || !$("plan-at").value) return;
  toast("Wird geplant und auf den Fernseher übertragen …");
  try {
    const p = await api(`api/images/${img.id}/schedule`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ at: $("plan-at").value }),
    });
    toast(p.prepared ? `Geplant für ${p.run_at_text} Uhr – liegt bereit auf dem Fernseher`
                     : `Geplant für ${p.run_at_text} Uhr – ${p.error || "Übertragung zur Zeit"}`, !p.prepared);
    await refreshAll();
  } catch (e) { toast(e.message, true); }
}

// ---------------- boot ----------------
async function refreshAll() {
  await loadSchedules();
  await Promise.all([loadImages().catch((e) => toast(e.message, true)), loadStatus()]);
  if (state.tab === "tv") loadTv();
}
api("api/settings").then((s) => (state.settings = s)).catch(() => {});
refreshAll();
setInterval(() => { if (!document.hidden && !inSettings) { loadStatus(); loadSchedules(); } }, 30000);
