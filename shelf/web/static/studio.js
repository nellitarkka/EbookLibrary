// Shelf Studio: renders a user's bookcase from its layout JSON and, in edit mode,
// lets them arrange books and decorations with drag and drop.
(() => {
  const dataEl = document.getElementById("studio-data");
  if (!dataEl) return;
  const S = JSON.parse(dataEl.textContent);
  const DECOR = window.SHELF_DECOR;
  const root = document.getElementById("studio");
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let layout = S.case.layout;
  let caseName = S.case.name;
  let editing = !!S.edit;
  let selected = null;              // {shelf, index, sub?}
  const history = [], future = [];

  const SWATCHES = ["#7b2d26", "#b5532f", "#d9893c", "#d9ad3c", "#7fa35a", "#2f6f5e", "#5b8db8", "#33658a",
                    "#2f3e5c", "#6a4fa3", "#9b7ad1", "#d96f92", "#e2b7b0", "#f3ead6", "#8a8178", "#2b2622"];
  const WALLS = ["#efe6d6", "#f4efe6", "#e8d9c4", "#dfe8e1", "#d9e4ef", "#efdcdc", "#e9e1f0", "#f3e6c4",
                 "#c9d6c3", "#a9b8c9", "#3d4a5c", "#4a3b35"];
  const BACK_COLORS = ["#3b2416", "#5a3a26", "#2c2a33", "#28403a", "#2f3e5c", "#6b2f2a", "#f1e7d6", "#e4d3c2",
                       "#cfdccf", "#d7e1ec", "#ead4d4", "#1f1c1a"];
  const LABEL = {
    oak: "Oak", walnut: "Walnut", cherry: "Cherry", ebony: "Ebony", maple: "Maple", white: "White paint",
    sage: "Sage paint", blush: "Blush paint", navy: "Navy paint", mustard: "Mustard paint",
    wood: "Wood", plain: "Plain", stripes: "Stripes", dots: "Dots", damask: "Damask", stars: "Stars", brick: "Brick",
    classic: "Classic", modern: "Modern", arched: "Arched", none: "None", warm: "Warm LED", fairy: "Fairy lights",
    floral: "Floral", check: "Check", panels: "Panels", dark: "Dark wood", tiles: "Tiles", rug: "Rug", carpet: "Carpet",
    spine: "Spine", cover: "Cover out", lean: "Leaning",
  };

  // ---------------------------------------------------------------- helpers
  const hash = s => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) | 0; return Math.abs(h); };
  const pagesOf = w => (S.books[w] && S.books[w].p) || 320;
  const spineH = w => 168 + Math.round(Math.min(pagesOf(w), 800) / 800 * 44);
  const spineW = w => 26 + Math.round(Math.min(pagesOf(w), 900) / 900 * 22);
  const clone = o => JSON.parse(JSON.stringify(o));
  const itemAt = sel => sel && layout.shelves[sel.shelf] && layout.shelves[sel.shelf].items[sel.index];

  function coverStyle(b) {
    return b && b.src && b.src.length ? `url('${b.src[0].replace(/'/g, "%27")}')` : "none";
  }

  function decorSvg(id, size, flip, color, extraClass = "") {
    const d = DECOR[id];
    const w = S.options.decor[id], scale = S.options.sizes[size || "m"];
    const h = d.h + (d.hang || 0);
    return `<svg class="decor-svg ${extraClass}" viewBox="0 0 ${w} ${h}" width="${Math.round(w * scale)}" height="${Math.round(h * scale)}"
                 style="--tint:${color || d.tint};${flip ? "transform:scaleX(-1);" : ""}${d.hang ? `margin-bottom:-${Math.round(d.hang * scale)}px;` : ""}"
                 aria-hidden="true">${d.svg}</svg>`;
  }

  // ---------------------------------------------------------------- rendering
  function renderBook(it, si, ii) {
    const b = S.books[it.w];
    if (!b) return "";
    const style = `--h:${spineH(it.w)}px;--w:${spineW(it.w)}px;--c:${it.c || b.fc};--img:${it.c ? "none" : coverStyle(b)}`;
    const pop = `<span class="spine-pop" aria-hidden="true"><span class="cover cover-sm" style="--fb:${b.fc}"><span class="cover-fallback"><span class="cf-title">${esc(b.t)}</span></span><img alt="" data-srcs='${esc(JSON.stringify(b.src))}'></span>
                 <span class="pop-title">${esc(b.t)}</span>${b.r ? `<span class="pop-stars">${"★".repeat(b.r)}</span>` : b.st ? `<span class="pop-status">${esc({ want_to_read: "Want to read", reading: "Reading", read: "Read" }[b.st])}</span>` : ""}</span>`;
    const attrs = `class="it book m-${it.m}${b.st === "reading" ? " is-reading" : ""}" data-shelf="${si}" data-index="${ii}" href="/book/${it.w}"`;
    if (it.m === "cover") {
      return `<a ${attrs} aria-label="${esc(b.t)}"><span class="cover faceout" style="--fb:${b.fc};height:${Math.round(spineH(it.w) * .92)}px">
        <span class="cover-fallback"><span class="cf-title">${esc(b.t)}</span><span class="cf-author">${esc(b.a)}</span></span>
        <img alt="" data-srcs='${esc(JSON.stringify(b.src))}'></span></a>`;
    }
    return `<a ${attrs} aria-label="${esc(b.t)}${b.a ? " by " + esc(b.a) : ""}"><span class="spine" style="${style}">
      <span class="spine-title">${esc(b.t)}</span>${b.a ? `<span class="spine-author">${esc(b.a.split(" ").slice(-1)[0])}</span>` : ""}${pop}</span></a>`;
  }

  function renderStack(it, si, ii) {
    const flats = it.ws.filter(w => S.books[w]).map((w, k) => {
      const b = S.books[w];
      const len = 118 + hash(w) % 30, th = 13 + Math.round(Math.min(pagesOf(w), 800) / 800 * 12);
      const off = (hash(w + "x") % 14) - 7;
      return `<a class="flat" href="/book/${w}" data-sub="${k}" style="width:${len}px;height:${th}px;--c:${b.fc};--img:${coverStyle(b)};margin-left:${off}px" title="${esc(b.t)}"><span>${esc(b.t)}</span></a>`;
    }).reverse().join("");
    const top = it.top ? `<span class="stack-top">${decorSvg(it.top.d, it.top.s, it.top.f, it.top.c)}</span>` : "";
    return `<div class="it stack" data-shelf="${si}" data-index="${ii}">${top}${flats}</div>`;
  }

  function renderItem(it, si, ii) {
    if (it.t === "book") return renderBook(it, si, ii);
    if (it.t === "stack") return renderStack(it, si, ii);
    if (it.t === "decor" && DECOR[it.d]) {
      return `<div class="it decor${DECOR[it.d].glow ? " glows" : ""}${DECOR[it.d].hang ? " hangs" : ""}" data-shelf="${si}" data-index="${ii}" title="${esc(DECOR[it.d].name)}">${decorSvg(it.d, it.s, it.f, it.c)}</div>`;
    }
    if (it.t === "gap") return `<div class="it gap" data-shelf="${si}" data-index="${ii}" style="width:${it.n}px"></div>`;
    return "";
  }

  function fairyLights(w) {
    const n = Math.max(6, Math.floor(w / 46));
    let d = "", bulbs = "";
    for (let i = 0; i <= n; i++) {
      const x = (w / n) * i, y = i % 2 ? 16 : 6;
      d += (i ? " Q " + ((w / n) * (i - .5)) + " " + (i % 2 ? 2 : 20) + " " : "M ") + x + " " + y;
      bulbs += `<circle cx="${x}" cy="${y + 4}" r="3.2" class="bulb b${i % 4}"/>`;
    }
    return `<svg class="fairy" viewBox="0 0 ${w} 26" preserveAspectRatio="none" aria-hidden="true"><path d="${d}" stroke="#3a2a1e" stroke-width="1" fill="none"/>${bulbs}</svg>`;
  }

  function render() {
    const st = layout.style;
    const width = S.options.widths[st.width];
    const shelves = layout.shelves.map((sh, si) => `
      <div class="shelf" data-shelf="${si}">
        ${st.lights === "fairy" ? fairyLights(width - 52) : ""}
        <div class="shelf-items">${sh.items.map((it, ii) => renderItem(it, si, ii)).join("")}
          ${editing && !sh.items.length ? `<span class="shelf-hint">Drag books or decorations here</span>` : ""}</div>
        <div class="plank"></div>
      </div>`).join("");
    root.innerHTML = `
      <div class="room wp-${st.wallpaper} floor-${st.floor}${editing ? " editing" : ""}" style="--wall:${st.wall}">
        <div class="room-inner">
          <div class="case wood-${st.wood} top-${st.top} back-${st.back} lights-${st.lights}" style="--case-w:${width}px;--back:${st.backColor}">
            <div class="case-top"></div>
            <div class="case-body">${shelves}</div>
            <div class="case-base"><span></span><span></span></div>
          </div>
        </div>
        <div class="floor"></div>
      </div>`;
    $$("img[data-srcs]", root).forEach(window.shelfLoadCover);
    fitRoom();
    markOverfull();
    if (editing) markSelected();
  }

  function fitRoom() {
    const inner = $(".room-inner", root), kase = $(".case", root);
    if (!inner || !kase) return;
    kase.style.zoom = "";
    const avail = root.clientWidth - 24 - 28, w = kase.offsetWidth;   // 28: classic top overhang
    const scale = Math.min(1, avail / w);
    kase.style.zoom = scale < 1 ? String(Math.floor(scale * 1000) / 1000) : "";
  }
  window.addEventListener("resize", fitRoom);

  function markOverfull() {
    $$(".shelf-items", root).forEach(el => el.classList.toggle("overfull", el.scrollWidth > el.clientWidth + 2));
  }

  // ---------------------------------------------------------------- state changes
  function commit(mutator, opts = {}) {
    history.push(JSON.stringify(layout));
    if (history.length > 60) history.shift();
    future.length = 0;
    mutator(layout);
    render();
    if (!opts.keepPanel) renderPanel();
    scheduleSave();
  }
  function undo() {
    if (!history.length) return;
    future.push(JSON.stringify(layout));
    layout = JSON.parse(history.pop());
    selected = null; render(); renderPanel(); scheduleSave();
  }
  function redo() {
    if (!future.length) return;
    history.push(JSON.stringify(layout));
    layout = JSON.parse(future.pop());
    selected = null; render(); renderPanel(); scheduleSave();
  }

  let saveTimer, saving = false, pending = false;
  function scheduleSave() {
    setStatus("Saving…");
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 600);
  }
  async function save() {
    if (saving) { pending = true; return; }
    saving = true;
    try {
      const r = await fetch(`/api/bookcases/${S.case.id}`, {
        method: "PUT", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ layout, name: caseName }),
      });
      if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search); return; }
      if (!r.ok) throw new Error(r.status);
      setStatus("Saved");
      // books placed here are no longer "placed" in another bookcase
      for (const w of placedHere()) S.placed[w] = S.case.id;
    } catch { setStatus("Not saved, retrying…"); setTimeout(scheduleSave, 3000); }
    finally { saving = false; if (pending) { pending = false; save(); } }
  }
  function setStatus(t) { const el = $("[data-save-status]"); if (el) el.textContent = t; }

  function placedHere() {
    const out = [];
    for (const sh of layout.shelves) for (const it of sh.items) {
      if (it.t === "book") out.push(String(it.w));
      if (it.t === "stack") out.push(...it.ws.map(String));
    }
    return out;
  }

  function removeAt(L, sel) { return L.shelves[sel.shelf].items.splice(sel.index, 1)[0]; }

  function firstShelfWithRoom(extra) {
    const els = $$(".shelf-items", root);
    for (let i = 0; i < els.length; i++) {
      const used = [...els[i].children].reduce((a, c) => a + c.offsetWidth + 3, 0);
      if (used + extra < els[i].clientWidth) return i;
    }
    return layout.shelves.length - 1;
  }

  // ---------------------------------------------------------------- drag and drop
  let drag = null;
  const marker = document.createElement("div");
  marker.className = "drop-marker";

  function startDrag(ev, payload, sourceEl) {
    if (ev.button !== undefined && ev.button !== 0) return;
    drag = { payload, sourceEl, x0: ev.clientX, y0: ev.clientY, active: false, ghost: null, target: null };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp, { once: true });
  }

  function onMove(ev) {
    if (!drag) return;
    if (!drag.active) {
      if (Math.hypot(ev.clientX - drag.x0, ev.clientY - drag.y0) < 5) return;
      drag.active = true;
      const g = drag.sourceEl.cloneNode(true);
      g.classList.add("drag-ghost");
      g.style.width = drag.sourceEl.offsetWidth + "px";
      document.body.appendChild(g);
      drag.ghost = g;
      drag.sourceEl.classList.add("dragging");
      document.body.classList.add("is-dragging");
    }
    ev.preventDefault();
    drag.ghost.style.transform = `translate(${ev.clientX - 20}px, ${ev.clientY - drag.ghost.offsetHeight + 10}px)`;
    drag.target = findTarget(ev.clientX, ev.clientY);
    showTarget(drag.target);
  }

  function findTarget(x, y) {
    const el = document.elementFromPoint(x, y);
    if (!el) return null;
    if (el.closest(".studio-panel")) return drag.payload.from ? { remove: true } : null;
    const stackEl = el.closest(".it.stack");
    const p = drag.payload;
    if (stackEl && stackEl !== drag.sourceEl && (p.item.t === "book" || (p.item.t === "decor"))) {
      return { stack: { shelf: +stackEl.dataset.shelf, index: +stackEl.dataset.index } };
    }
    const shelfEl = el.closest(".shelf");
    if (!shelfEl) return null;
    const items = $(".shelf-items", shelfEl);
    const kids = [...items.querySelectorAll(":scope > .it")].filter(k => k !== drag.sourceEl);
    let index = kids.length, mx = null;
    for (let k = 0; k < kids.length; k++) {
      const r = kids[k].getBoundingClientRect();
      if (x < r.left + r.width / 2) { index = +kids[k].dataset.index; mx = r.left - 2; break; }
    }
    if (mx === null) {
      const last = kids[kids.length - 1];
      mx = last ? last.getBoundingClientRect().right + 1 : items.getBoundingClientRect().left + 4;
      index = layout.shelves[+shelfEl.dataset.shelf].items.length;
    }
    return { shelf: +shelfEl.dataset.shelf, index, mx, items };
  }

  function showTarget(t) {
    $$(".drop-stack").forEach(e => e.classList.remove("drop-stack"));
    $(".studio-panel")?.classList.toggle("drop-remove", !!(t && t.remove));
    if (t && t.stack) {
      $(`.it.stack[data-shelf="${t.stack.shelf}"][data-index="${t.stack.index}"]`, root)?.classList.add("drop-stack");
      marker.remove();
      return;
    }
    if (!t || t.shelf === undefined) { marker.remove(); return; }
    const r = t.items.getBoundingClientRect();
    marker.style.left = t.mx + "px";
    marker.style.top = r.top + window.scrollY + "px";
    marker.style.height = r.height + "px";
    if (!marker.isConnected) document.body.appendChild(marker);
  }

  function onUp() {
    window.removeEventListener("pointermove", onMove);
    const d = drag; drag = null;
    marker.remove();
    $$(".drop-stack").forEach(e => e.classList.remove("drop-stack"));
    $(".studio-panel")?.classList.remove("drop-remove");
    document.body.classList.remove("is-dragging");
    if (!d) return;
    if (d.ghost) d.ghost.remove();
    d.sourceEl.classList.remove("dragging");
    if (!d.active) {                                    // a click
      if (d.payload.from) select(d.payload.from);
      else if (d.payload.click) d.payload.click();
      return;
    }
    const t = d.target, p = d.payload;
    if (!t) return;
    commit(L => {
      let item = clone(p.item);
      if (p.from) {
        // keep indices right when moving within the same shelf
        removeAt(L, p.from);
        if (t.shelf === p.from.shelf && t.index > p.from.index) t.index--;
        if (t.stack && t.stack.shelf === p.from.shelf && t.stack.index > p.from.index) t.stack.index--;
      } else if (item.t === "book") {
        // a book coming from the tray may sit in another bookcase: it moves here
        delete S.placed[item.w];
      }
      if (t.remove) { selected = null; return; }
      if (t.stack) {
        const st = L.shelves[t.stack.shelf].items[t.stack.index];
        if (item.t === "book") st.ws.push(item.w);
        else st.top = { t: "decor", d: item.d, s: item.s, f: item.f, c: item.c };
        selected = { shelf: t.stack.shelf, index: t.stack.index };
        return;
      }
      L.shelves[t.shelf].items.splice(t.index, 0, item);
      selected = { shelf: t.shelf, index: t.index };
    });
  }

  root.addEventListener("pointerdown", ev => {
    if (!editing) return;
    const el = ev.target.closest(".it");
    if (!el) { if (ev.target.closest(".shelf")) { selected = null; markSelected(); renderPanel(); } return; }
    ev.preventDefault();
    const from = { shelf: +el.dataset.shelf, index: +el.dataset.index };
    startDrag(ev, { from, item: itemAt(from) }, el);
  });
  root.addEventListener("click", ev => { if (editing && ev.target.closest("a")) ev.preventDefault(); });
  root.addEventListener("dragstart", ev => { if (editing) ev.preventDefault(); });

  function select(sel) { selected = sel; markSelected(); renderPanel(); }
  function markSelected() {
    $$(".it.selected", root).forEach(e => e.classList.remove("selected"));
    if (selected) $(`.it[data-shelf="${selected.shelf}"][data-index="${selected.index}"]`, root)?.classList.add("selected");
  }

  // ---------------------------------------------------------------- side panel
  let tab = "case";
  const panel = document.createElement("aside");
  panel.className = "studio-panel";
  panel.setAttribute("aria-label", "Shelf Studio");

  function swatches(list, current, attr, extra = "") {
    return `<div class="swatches">${extra}${list.map(c =>
      `<button type="button" class="sw${c === current ? " on" : ""}" style="--sw:${c}" data-${attr}="${c}" aria-label="${c}"></button>`).join("")}</div>`;
  }
  function choices(key, list, current) {
    return `<div class="choice-row">${list.map(v =>
      `<button type="button" class="choice${v === current ? " on" : ""}" data-style="${key}" data-value="${v}">${esc(LABEL[v] || v)}</button>`).join("")}</div>`;
  }

  function inspector() {
    const it = itemAt(selected);
    if (!it) return "";
    const head = t => `<div class="insp-head"><strong>${t}</strong><button type="button" class="btn-icon" data-act="deselect" aria-label="Close">×</button></div>`;
    if (it.t === "book") {
      const b = S.books[it.w] || {};
      return `<section class="inspector">${head(esc(b.t || "Book"))}
        <label class="lbl">Show as</label>${["spine", "cover", "lean"].map(m =>
          `<button type="button" class="choice${it.m === m ? " on" : ""}" data-act="mode" data-value="${m}">${LABEL[m]}</button>`).join("")}
        <button type="button" class="choice" data-act="flat">Lay flat</button>
        <label class="lbl">Spine colour</label>
        ${swatches(SWATCHES, it.c, "spinecolor", `<button type="button" class="sw auto${it.c ? "" : " on"}" data-spinecolor="" title="Use the cover art">Cover</button>`)}
        <div class="insp-actions"><a class="btn btn-ghost btn-sm" href="/book/${it.w}">Open book</a>
          <button type="button" class="btn-link danger" data-act="remove">Take off shelf</button></div></section>`;
    }
    if (it.t === "stack") {
      return `<section class="inspector">${head("Book stack")}
        <ul class="stack-list">${it.ws.map((w, k) => `<li><span>${esc((S.books[w] || {}).t || "Book")}</span>
          <button type="button" class="btn-link" data-act="unstack-one" data-value="${k}">Stand up</button></li>`).join("")}</ul>
        <p class="hint">Drop more books, or a decoration to put on top, onto the stack.</p>
        ${it.top ? `<button type="button" class="btn-link" data-act="remove-top">Remove ${esc(DECOR[it.top.d].name.toLowerCase())} from top</button>` : ""}
        <div class="insp-actions"><button type="button" class="btn btn-ghost btn-sm" data-act="unstack">Stand all books up</button>
          <button type="button" class="btn-link danger" data-act="remove">Take off shelf</button></div></section>`;
    }
    if (it.t === "decor") {
      const d = DECOR[it.d];
      return `<section class="inspector">${head(esc(d.name))}
        <label class="lbl">Size</label>${["s", "m", "l"].map(s =>
          `<button type="button" class="choice${it.s === s ? " on" : ""}" data-act="size" data-value="${s}">${{ s: "Small", m: "Medium", l: "Large" }[s]}</button>`).join("")}
        <button type="button" class="choice${it.f ? " on" : ""}" data-act="flip">Flip</button>
        <label class="lbl">Colour</label>
        ${swatches(SWATCHES, it.c, "decorcolor", `<button type="button" class="sw auto${it.c ? "" : " on"}" style="--sw:${d.tint}" data-decorcolor="" title="Original colour"></button>`)}
        <div class="insp-actions"><button type="button" class="btn btn-ghost btn-sm" data-act="duplicate">Duplicate</button>
          <button type="button" class="btn-link danger" data-act="remove">Remove</button></div></section>`;
    }
    if (it.t === "gap") {
      return `<section class="inspector">${head("Empty space")}
        <label class="lbl">Width <span data-gapval>${it.n}px</span></label>
        <input type="range" min="8" max="400" value="${it.n}" data-act="gap">
        <div class="insp-actions"><button type="button" class="btn-link danger" data-act="remove">Remove</button></div></section>`;
    }
    return "";
  }

  function tabCase() {
    const st = layout.style;
    return `
      <label class="lbl" for="case-name">Name</label>
      <input id="case-name" class="text-in" value="${esc(caseName)}" maxlength="60" data-name>
      <label class="lbl">Finish</label>
      <div class="woods">${S.options.woods.map(w =>
        `<button type="button" class="wood-sw wood-${w}${st.wood === w ? " on" : ""}" data-style="wood" data-value="${w}" title="${LABEL[w]}"><span></span><em>${LABEL[w]}</em></button>`).join("")}</div>
      <label class="lbl">Top</label>${choices("top", S.options.tops, st.top)}
      <label class="lbl">Shelves</label>
      <div class="stepper"><button type="button" data-act="shelf-minus" aria-label="Fewer shelves">−</button>
        <span>${layout.shelves.length}</span><button type="button" data-act="shelf-plus" aria-label="More shelves">+</button></div>
      <label class="lbl">Width</label>${choices("width", Object.keys(S.options.widths), st.width)}
      <label class="lbl">Back panel</label>${choices("back", S.options.backs, st.back)}
      ${st.back !== "wood" ? swatches(BACK_COLORS, st.backColor, "backcolor") : ""}
      <label class="lbl">Lights</label>${choices("lights", S.options.lights, st.lights)}
      <label class="toggle"><input type="checkbox" data-autoadd ${st.autoAdd ? "checked" : ""}> Put new books on this bookcase automatically</label>
      <label class="lbl">Tidy up</label>
      <div class="choice-row">${[["title", "Title"], ["author", "Author"], ["rating", "My rating"], ["height", "Height"], ["year", "Year"]].map(([k, l]) =>
        `<button type="button" class="choice" data-sort="${k}">Sort by ${l.toLowerCase()}</button>`).join("")}</div>
      <button type="button" class="choice" data-act="add-gap">+ Add empty space</button>
      <div class="panel-foot">
        <button type="button" class="btn btn-ghost btn-sm" data-act="new-case">+ New bookcase</button>
        ${S.cases.length > 1 ? `<button type="button" class="btn-link danger" data-act="delete-case">Delete this bookcase</button>` : ""}
      </div>`;
  }

  function tabBooks() {
    const here = new Set(placedHere());
    const q = (panel.dataset.q || "").toLowerCase();
    const all = Object.entries(S.books).filter(([w]) => !here.has(w))
      .filter(([, b]) => !q || b.t.toLowerCase().includes(q) || (b.a || "").toLowerCase().includes(q));
    const elsewhere = id => S.placed[id] && S.placed[id] !== S.case.id ? (S.cases.find(c => c.id === S.placed[id]) || {}).name : null;
    all.sort((a, b) => (!!elsewhere(a[0]) - !!elsewhere(b[0])) || a[1].t.localeCompare(b[1].t));
    return `
      <input class="text-in" type="search" placeholder="Find a book" value="${esc(panel.dataset.q || "")}" data-bookq>
      <p class="hint">Drag a book onto a shelf, or click to add it.</p>
      ${all.length ? `<button type="button" class="choice" data-act="place-all">Place all ${all.filter(([w]) => !elsewhere(w)).length} unplaced books</button>` : ""}
      <div class="tray">${all.map(([w, b]) => {
        const other = elsewhere(w);
        return `<div class="tray-book" data-w="${w}" title="${esc(b.t)}">
          <span class="cover cover-sm" style="--fb:${b.fc}"><span class="cover-fallback"><span class="cf-title">${esc(b.t)}</span></span><img alt="" data-srcs='${esc(JSON.stringify(b.src))}'></span>
          <span class="tb-text"><strong>${esc(b.t)}</strong><small>${esc(b.a)}${other ? ` · on “${esc(other)}”` : ""}</small></span></div>`;
      }).join("") || `<p class="hint">Every book in your library is on this bookcase. Add more from <a href="/discover">Discover</a> or upload ebooks.</p>`}</div>`;
  }

  function tabDecor() {
    return `<p class="hint">Drag onto a shelf, or onto a book stack to put it on top. Click to add.</p>
      <div class="decor-grid">${Object.entries(DECOR).map(([id, d]) =>
        `<div class="decor-pick" data-d="${id}" title="${esc(d.name)}"><span class="dp-art">${decorSvg(id, "s", false, null)}</span><small>${esc(d.name)}</small></div>`).join("")}</div>`;
  }

  function tabRoom() {
    const st = layout.style;
    return `<label class="lbl">Wall colour</label>${swatches(WALLS, st.wall, "wall")}
      <label class="lbl">Wallpaper</label>${choices("wallpaper", S.options.wallpapers, st.wallpaper)}
      <label class="lbl">Floor</label>${choices("floor", S.options.floors, st.floor)}`;
  }

  function renderPanel() {
    if (!editing) { panel.remove(); return; }
    const body = { case: tabCase, books: tabBooks, decor: tabDecor, room: tabRoom }[tab]();
    panel.innerHTML = `
      <div class="panel-head">
        <div><strong>Shelf Studio</strong><small data-save-status>All changes saved</small></div>
        <div class="panel-tools">
          <button type="button" class="btn-icon" data-act="undo" title="Undo (Ctrl+Z)" ${history.length ? "" : "disabled"}>↶</button>
          <button type="button" class="btn-icon" data-act="redo" title="Redo (Ctrl+Y)" ${future.length ? "" : "disabled"}>↷</button>
          <button type="button" class="btn btn-primary btn-sm" data-act="done">Done</button>
        </div>
      </div>
      ${inspector()}
      <nav class="panel-tabs">${[["case", "Bookcase"], ["books", "Books"], ["decor", "Decor"], ["room", "Room"]].map(([k, l]) =>
        `<button type="button" class="${tab === k ? "on" : ""}" data-tab="${k}">${l}</button>`).join("")}</nav>
      <div class="panel-body">${body}</div>
      <div class="panel-drop">Drop here to take it off the shelf</div>`;
    if (!panel.isConnected) document.body.appendChild(panel);
    $$("img[data-srcs]", panel).forEach(window.shelfLoadCover);
  }

  panel.addEventListener("pointerdown", ev => {
    const tb = ev.target.closest(".tray-book");
    const dp = ev.target.closest(".decor-pick");
    if (tb) {
      ev.preventDefault();
      const w = +tb.dataset.w;
      startDrag(ev, { item: { t: "book", w, m: "spine", c: null }, click: () => addBook(w) }, tb);
    } else if (dp) {
      ev.preventDefault();
      const d = dp.dataset.d;
      startDrag(ev, { item: { t: "decor", d, s: "m", f: false, c: null }, click: () => addDecor(d) }, dp);
    }
  });

  function addBook(w) {
    delete S.placed[w];
    const si = firstShelfWithRoom(spineW(w) + 3);
    commit(L => { L.shelves[si].items.push({ t: "book", w, m: "spine", c: null }); });
  }
  function addDecor(d) {
    const si = firstShelfWithRoom(S.options.decor[d] + 6);
    commit(L => { L.shelves[si].items.push({ t: "decor", d, s: "m", f: false, c: null }); selected = { shelf: si, index: L.shelves[si].items.length - 1 }; });
  }

  const SORTS = {
    title: w => (S.books[w] || {}).t || "",
    author: w => { const a = (S.books[w] || {}).a || ""; return a.split(" ").slice(-1)[0] + a; },
    rating: w => -((S.books[w] || {}).r || 0),
    height: w => -pagesOf(w),
    year: w => (S.books[w] || {}).yr || 9999,
  };

  panel.addEventListener("click", async ev => {
    const b = ev.target.closest("button");
    if (!b) return;
    const act = b.dataset.act;
    if (b.dataset.tab) { tab = b.dataset.tab; renderPanel(); return; }
    if (b.dataset.style) { const k = b.dataset.style, v = b.dataset.value; commit(L => { L.style[k] = v; }); return; }
    if (b.dataset.backcolor) { commit(L => { L.style.backColor = b.dataset.backcolor; }); return; }
    if (b.dataset.wall) { commit(L => { L.style.wall = b.dataset.wall; }); return; }
    if (b.dataset.spinecolor !== undefined) { commit(L => { L.shelves[selected.shelf].items[selected.index].c = b.dataset.spinecolor || null; }); return; }
    if (b.dataset.decorcolor !== undefined) { commit(L => { L.shelves[selected.shelf].items[selected.index].c = b.dataset.decorcolor || null; }); return; }
    if (b.dataset.sort) {
      const key = SORTS[b.dataset.sort];
      commit(L => {
        for (const sh of L.shelves) {
          const slots = sh.items.map((it, i) => it.t === "book" ? i : -1).filter(i => i >= 0);
          const books = slots.map(i => sh.items[i]).sort((x, y) => { const a = key(x.w), c = key(y.w); return a < c ? -1 : a > c ? 1 : 0; });
          slots.forEach((i, k) => { sh.items[i] = books[k]; });
        }
      });
      return;
    }
    const it = itemAt(selected);
    switch (act) {
      case "done": location.href = `/?case=${S.case.id}`; break;
      case "undo": undo(); break;
      case "redo": redo(); break;
      case "deselect": selected = null; markSelected(); renderPanel(); break;
      case "mode": commit(() => { it.m = b.dataset.value; }); break;
      case "flat": commit(L => { L.shelves[selected.shelf].items[selected.index] = { t: "stack", ws: [it.w], top: null }; }); break;
      case "size": commit(() => { it.s = b.dataset.value; }); break;
      case "flip": commit(() => { it.f = !it.f; }); break;
      case "duplicate": commit(L => { L.shelves[selected.shelf].items.splice(selected.index + 1, 0, clone(it)); }); break;
      case "remove": commit(L => { removeAt(L, selected); selected = null; }); break;
      case "remove-top": commit(() => { it.top = null; }); break;
      case "unstack": commit(L => {
        L.shelves[selected.shelf].items.splice(selected.index, 1, ...it.ws.map(w => ({ t: "book", w, m: "spine", c: null })),
          ...(it.top ? [it.top] : []));
        selected = null;
      }); break;
      case "unstack-one": commit(L => {
        const [w] = it.ws.splice(+b.dataset.value, 1);
        L.shelves[selected.shelf].items.splice(selected.index + 1, 0, { t: "book", w, m: "spine", c: null });
        if (!it.ws.length) { L.shelves[selected.shelf].items.splice(selected.index, 1, ...(it.top ? [it.top] : [])); selected = null; }
      }); break;
      case "shelf-plus": if (layout.shelves.length < 8) commit(L => { L.shelves.push({ items: [] }); }); break;
      case "shelf-minus": if (layout.shelves.length > 1) commit(L => {
        const last = L.shelves.pop();       // keep its contents: move them to the shelf above
        L.shelves[L.shelves.length - 1].items.push(...last.items);
        selected = null;
      }); break;
      case "add-gap": commit(L => { const si = firstShelfWithRoom(40); L.shelves[si].items.push({ t: "gap", n: 40 }); selected = { shelf: si, index: L.shelves[si].items.length - 1 }; }); break;
      case "place-all": {
        const here = new Set(placedHere());
        const todo = Object.keys(S.books).filter(w => !here.has(w) && !(S.placed[w] && S.placed[w] !== S.case.id)).map(Number);
        commit(L => {
          for (const w of todo) {
            render();          // measure with the books added so far
            const si = firstShelfWithRoom(spineW(w) + 3);
            L.shelves[si].items.push({ t: "book", w, m: "spine", c: null });
          }
        });
        break;
      }
      case "new-case": {
        const name = prompt("Name your new bookcase", "New bookcase");
        if (name === null) break;
        const r = await fetch("/api/bookcases", { method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, copy_from: S.case.id }) });
        if (r.ok) { const j = await r.json(); location.href = `/?case=${j.id}&edit=1`; }
        break;
      }
      case "delete-case":
        if (!confirm(`Delete “${caseName}”? Its books stay in your library and go back to the Books tray.`)) break;
        if ((await fetch(`/api/bookcases/${S.case.id}`, { method: "DELETE", credentials: "same-origin" })).ok) location.href = "/";
        break;
    }
  });

  panel.addEventListener("input", ev => {
    const t = ev.target;
    if (t.matches("[data-name]")) {
      caseName = t.value;
      const tabEl = $(`.case-tabs a[data-case="${S.case.id}"]`);
      if (tabEl) tabEl.textContent = caseName || "Bookcase";
      scheduleSave();
    } else if (t.matches("[data-bookq]")) {
      panel.dataset.q = t.value;
      const pos = t.selectionStart;
      renderPanel();
      const n = $("[data-bookq]", panel); n.focus(); n.setSelectionRange(pos, pos);
    } else if (t.matches('[data-act="gap"]')) {
      const it = itemAt(selected);
      it.n = +t.value;
      $("[data-gapval]", panel).textContent = t.value + "px";
      render(); scheduleSave();
    }
  });
  panel.addEventListener("change", ev => {
    if (ev.target.matches("[data-autoadd]")) commit(L => { L.style.autoAdd = ev.target.checked; });
    if (ev.target.matches('[data-act="gap"]')) { history.push(JSON.stringify(layout)); renderPanel(); }
  });

  document.addEventListener("keydown", ev => {
    if (!editing || ev.target.matches("input, textarea")) return;
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z") { ev.preventDefault(); ev.shiftKey ? redo() : undo(); }
    else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "y") { ev.preventDefault(); redo(); }
    else if ((ev.key === "Delete" || ev.key === "Backspace") && itemAt(selected)) { ev.preventDefault(); commit(L => { removeAt(L, selected); selected = null; }); }
    else if (ev.key === "Escape") { selected = null; markSelected(); renderPanel(); }
  });

  // ---------------------------------------------------------------- mode switch
  function setEditing(on) {
    editing = on;
    document.body.classList.toggle("studio-open", on);
    const url = new URL(location.href);
    on ? url.searchParams.set("edit", "1") : url.searchParams.delete("edit");
    window.history.replaceState(null, "", url);
    selected = null;
    render(); renderPanel();
  }
  $$("[data-studio-edit]").forEach(b => b.addEventListener("click", () => setEditing(true)));
  window.addEventListener("beforeunload", ev => { if (saving || $("[data-save-status]")?.textContent === "Saving…") { save(); ev.preventDefault(); } });

  render();
  if (editing) setEditing(true);
})();
