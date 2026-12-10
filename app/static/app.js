// OrderBridge — small helpers, no framework.
(function () {
  "use strict";
  const I18N = window.I18N || {};
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";

  function toast(text) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = text;
    el.classList.add("show");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("show"), 1600);
  }

  // ---- copy buttons (works on http://localhost and plain http on a LAN)
  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (e) { /* fall back */ }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    ta.remove();
    return ok;
  }

  document.addEventListener("click", async (ev) => {
    const btn = ev.target.closest(".copybtn");
    if (!btn) return;
    ev.preventDefault();
    ev.stopPropagation();
    let text = btn.dataset.copyText;
    if (btn.dataset.copyTarget) {
      const el = document.getElementById(btn.dataset.copyTarget);
      text = el ? (el.value !== undefined ? el.value : el.textContent) : "";
    }
    if (await copyText(text || "")) {
      btn.classList.add("done");
      setTimeout(() => btn.classList.remove("done"), 1200);
      toast(I18N.copied || "Copied");
    }
  });

  // ---- clickable table rows
  document.addEventListener("click", (ev) => {
    const row = ev.target.closest("tr.row-link");
    if (!row || ev.target.closest("a, button, input, form")) return;
    window.location = row.dataset.href;
  });

  // ---- confirm before destructive forms
  document.addEventListener("submit", (ev) => {
    if (ev.target.matches("form[data-confirm]") && !window.confirm(I18N.confirmDelete || "Are you sure?")) {
      ev.preventDefault();
    }
  });

  // ---- upload with drag & drop
  const form = document.getElementById("upload-form");
  const input = document.getElementById("file-input");
  const zone = document.getElementById("dropzone");
  const status = document.getElementById("upload-status");

  async function upload(files) {
    if (!files || !files.length) return;
    const data = new FormData();
    data.append("csrf_token", csrf);
    for (const f of files) data.append("files", f);
    status.hidden = false;
    status.innerHTML = '<span><span class="spinner"></span>' + (I18N.uploading || "Uploading…") + "</span>";
    try {
      const resp = await fetch("/orders/upload", {
        method: "POST",
        body: data,
        headers: { "Accept": "application/json", "X-CSRF-Token": csrf },
      });
      if (!resp.ok) throw new Error(resp.status);
      const result = await resp.json();
      if (result.errors && result.errors.length) {
        status.innerHTML = result.errors.map((e) => '<span class="err">' + escapeHtml(e.filename) + ": " + escapeHtml(e.error_text || e.error) + "</span>").join("");
        setTimeout(() => window.location.reload(), 2500);
      } else {
        window.location.reload();
      }
    } catch (e) {
      status.innerHTML = '<span class="err">' + (I18N.uploadFailed || "Upload failed") + "</span>";
    }
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  if (form && input && zone) {
    input.addEventListener("change", () => upload(input.files));
    ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.add("drag"); }));
    ["dragleave", "drop"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.remove("drag"); }));
    zone.addEventListener("drop", (e) => upload(e.dataTransfer.files));
    // Allow dropping anywhere on the page
    document.addEventListener("dragover", (e) => e.preventDefault());
    document.addEventListener("drop", (e) => { if (!zone.contains(e.target)) { e.preventDefault(); upload(e.dataTransfer.files); } });
  }

  // ---- poll while orders are processing
  const ids = window.PROCESSING_IDS || [];
  if (ids.length) {
    const timer = setInterval(async () => {
      try {
        const resp = await fetch("/api/orders/status?ids=" + ids.join(","), { headers: { Accept: "application/json" } });
        const data = await resp.json();
        if (Object.values(data).some((s) => s !== "processing")) { clearInterval(timer); window.location.reload(); }
      } catch (e) { clearInterval(timer); }
    }, 1500);
  }
  const box = document.querySelector("[data-poll-order]");
  if (box) {
    const id = box.dataset.pollOrder;
    const timer = setInterval(async () => {
      try {
        const resp = await fetch("/orders/" + id + "/status", { headers: { Accept: "application/json" } });
        const data = await resp.json();
        if (data.status !== "processing") { clearInterval(timer); window.location.reload(); }
      } catch (e) { clearInterval(timer); }
    }, 1500);
  }
})();
