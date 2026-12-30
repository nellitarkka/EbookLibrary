// Kindred reader app: theme, covers with fallbacks, ratings, statuses, uploads.
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];

  // ---------------------------------------------------------------- theme: Dusk (dark) / Bloom (light)
  const themeBtn = $("[data-theme-toggle]");
  if (themeBtn) themeBtn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dusk" ? "bloom" : "dusk";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("kindred-theme", next); } catch (e) {}
  });

  // ---------------------------------------------------------------- toast
  let toastTimer;
  function toast(msg) {
    const t = $("[data-toast]");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), 2200);
  }

  async function post(url, body) {
    const r = await fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname); throw new Error("login"); }
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  }

  // ---------------------------------------------------------------- covers: try each source, else drawn cover
  function loadCover(img) {
    let srcs;
    try { srcs = JSON.parse(img.dataset.srcs || "[]"); } catch { srcs = []; }
    let i = 0;
    const next = () => {
      if (i >= srcs.length) { img.remove(); return; }
      img.src = srcs[i++];
    };
    img.addEventListener("load", () => {
      if (img.naturalWidth < 20) return next();      // 1x1 "no cover" placeholders
      img.classList.add("loaded");
    });
    img.addEventListener("error", next);
    next();
  }
  window.shelfLoadCover = loadCover;
  $$("img[data-srcs]").forEach(loadCover);

  // ---------------------------------------------------------------- reading status + rating
  const STATUS_LABEL = { want_to_read: "Want to read", reading: "Reading", read: "Read" };

  function applyEntry(workId, e) {
    $$(`[data-status-group][data-work="${workId}"] button`).forEach(b => {
      const on = b.dataset.status === e.status;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on);
    });
    $$(`[data-status-remove][data-work="${workId}"]`).forEach(b => (b.hidden = !e.status));
    $$(`[data-stars][data-work="${workId}"]`).forEach(s => paintStars(s, e.rating || 0, true));
    const fw = $("[data-finished-wrap]");
    if (fw && $(`[data-book][data-work="${workId}"]`)) {
      fw.hidden = e.status !== "read";
      const inp = $("[data-finished]", fw);
      if (inp && e.finished_on) inp.value = e.finished_on;
    }
    $$(`[data-card][data-work="${workId}"] [data-quick-status]`).forEach(b => {
      if (e.status) { b.disabled = true; b.textContent = "✓ " + STATUS_LABEL[e.status]; }
    });
  }

  async function saveEntry(workId, payload, msg) {
    try {
      const e = await post("/api/entry", Object.assign({ work_id: +workId }, payload));
      applyEntry(workId, e);
      updateRatedCount();
      if (msg) toast(msg);
      return e;
    } catch (err) { if (err.message !== "login") toast("Could not save, please try again"); }
  }

  function paintStars(el, n, commit) {
    if (commit) el.dataset.rating = n;
    $$("button", el).forEach(b => b.classList.toggle("on", +b.dataset.star <= n));
  }

  $$("[data-stars]").forEach(el => {
    el.addEventListener("mouseover", ev => {
      const b = ev.target.closest("[data-star]");
      if (b) $$("button", el).forEach(x => x.classList.toggle("hover", +x.dataset.star <= +b.dataset.star));
    });
    el.addEventListener("mouseleave", () => $$("button", el).forEach(x => x.classList.remove("hover")));
    el.addEventListener("click", ev => {
      const b = ev.target.closest("[data-star]");
      if (!b) return;
      const n = +b.dataset.star === +el.dataset.rating ? 0 : +b.dataset.star;   // click again to clear
      paintStars(el, n, true);
      saveEntry(el.dataset.work, n ? { rating: n } : { rating: 0 }, n ? `Rated ${n} star${n > 1 ? "s" : ""}` : "Rating cleared");
    });
  });

  document.addEventListener("click", ev => {
    const st = ev.target.closest("[data-status-group] [data-status]");
    if (st) {
      const g = st.closest("[data-status-group]");
      saveEntry(g.dataset.work, { status: st.dataset.status }, `Marked as ${STATUS_LABEL[st.dataset.status].toLowerCase()}`);
      return;
    }
    const rm = ev.target.closest("[data-status-remove]");
    if (rm) { saveEntry(rm.dataset.work, { status: "none" }, "Removed from your shelf"); return; }

    const q = ev.target.closest("[data-quick-status]");
    if (q) {
      q.disabled = true;
      saveEntry(q.dataset.work, { status: q.dataset.quickStatus },
                q.dataset.quickStatus === "read" ? "Marked as read, rate it on its page" : "Added to Want to read");
      return;
    }
    const bt = ev.target.closest("[data-booktok-toggle]");
    if (bt) {
      const on = bt.dataset.on === "1";
      fetch(`/api/lists/booktok/${bt.dataset.work}`, { method: on ? "DELETE" : "POST", credentials: "same-origin" })
        .then(r => { if (!r.ok) throw new Error(); return r.json(); })
        .then(() => {
          bt.dataset.on = on ? "0" : "1";
          bt.textContent = on ? "+ Add to BookTok list" : "Remove from BookTok list";
          toast(on ? "Removed from your BookTok list" : "Added to your BookTok list");
        }).catch(() => toast("Could not save, please try again"));
      return;
    }
    const bx = ev.target.closest("[data-booktok-remove]");
    if (bx) {
      const card = bx.closest("[data-card]");
      fetch(`/api/lists/booktok/${bx.dataset.booktokRemove}`, { method: "DELETE", credentials: "same-origin" })
        .then(r => { if (!r.ok) throw new Error(); card.classList.add("gone"); setTimeout(() => card.remove(), 260); toast("Removed from the BookTok list"); })
        .catch(() => toast("Could not save, please try again"));
      return;
    }
    const d = ev.target.closest("[data-dismiss]");
    if (d) {
      const card = d.closest("[data-card]");
      post(`/api/dismiss/${d.dataset.dismiss}`).then(() => {
        card.classList.add("gone");
        setTimeout(() => card.remove(), 260);
        toast("Got it, fewer books like this");
      }).catch(() => toast("Could not save, please try again"));
      return;
    }
    const del = ev.target.closest("[data-delete-copy]");
    if (del && confirm("Remove this file from your library? The book stays on your shelf if it has a status.")) {
      post(`/api/copy/${del.dataset.deleteCopy}/delete`).then(() => {
        del.closest("li").remove();
        toast("File removed");
      });
    }
  });

  $$("[data-finished]").forEach(inp => inp.addEventListener("change", () => {
    if (inp.value) saveEntry(inp.dataset.work, { finished_on: inp.value }, "Finish date saved");
  }));

  // onboarding counter on For You
  function updateRatedCount() {
    const c = $("[data-rated-count]");
    if (c) c.textContent = $$("[data-stars]").filter(s => +s.dataset.rating > 0).length;
  }

  // ---------------------------------------------------------------- description clamp
  const desc = $("[data-clamp]");
  const more = $("[data-clamp-toggle]");
  if (desc && more && desc.scrollHeight > 260) {
    desc.classList.add("clamped");
    more.hidden = false;
    more.addEventListener("click", () => {
      const open = desc.classList.toggle("clamped");
      more.textContent = open ? "Read more" : "Show less";
    });
  }

  // ---------------------------------------------------------------- upload dialog
  const dlg = $("#upload-dialog");
  const list = $("[data-upload-list]");
  const input = $("[data-file-input]");
  const zone = $("[data-dropzone]");
  let added = 0;
  $$("[data-open-upload]").forEach(b => b.addEventListener("click", () => dlg.showModal()));
  dlg.addEventListener("close", () => { if (added) location.reload(); });

  ["dragenter", "dragover"].forEach(t => zone.addEventListener(t, e => { e.preventDefault(); zone.classList.add("over"); }));
  ["dragleave", "drop"].forEach(t => zone.addEventListener(t, e => { e.preventDefault(); zone.classList.remove("over"); }));
  zone.addEventListener("drop", e => uploadAll([...e.dataTransfer.files]));
  input.addEventListener("change", () => { uploadAll([...input.files]); input.value = ""; });
  // drop anywhere on the page opens the dialog
  window.addEventListener("dragover", e => { if (e.dataTransfer?.types?.includes("Files")) e.preventDefault(); });
  window.addEventListener("drop", e => {
    if (!dlg.open && e.dataTransfer?.files?.length) { e.preventDefault(); dlg.showModal(); uploadAll([...e.dataTransfer.files]); }
  });

  async function uploadAll(files) {
    for (const f of files) {
      const li = document.createElement("li");
      li.innerHTML = `<span class="st">…</span><span><strong></strong><small>Reading the file…</small></span>`;
      $("strong", li).textContent = f.name;
      list.prepend(li);
      const fd = new FormData();
      fd.append("file", f);
      try {
        const r = await fetch("/api/upload", { method: "POST", body: fd, credentials: "same-origin" });
        const j = await r.json().catch(() => ({ ok: false, error: "Upload failed." }));
        if (j.ok) {
          added++;
          li.className = "ok";
          $(".st", li).textContent = "✓";
          $("strong", li).textContent = j.title;
          $("small", li).textContent = `${j.how} · ${f.name}`;
        } else {
          li.className = "err";
          $(".st", li).textContent = "!";
          $("small", li).textContent = j.error || "Upload failed.";
        }
      } catch {
        li.className = "err";
        $(".st", li).textContent = "!";
        $("small", li).textContent = "Upload failed, check your connection.";
      }
    }
    if (added) $("[data-upload-done]").hidden = false;
  }
})();
