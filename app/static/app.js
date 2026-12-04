(function () {
  "use strict";
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  // --- NIP -> dane firmy (Biała lista MF przez /api/nip) ---
  $$("[data-nip-lookup]").forEach((btn) => {
    const form = btn.closest("[data-nip-form]") || btn.closest("form");
    const input = $("[data-nip]", form);
    const msg = $("[data-nip-msg]", form);
    async function run() {
      const nip = (input.value || "").replace(/\D/g, "");
      if (nip.length !== 10) { msg.textContent = "NIP musi mieć 10 cyfr."; return; }
      btn.disabled = true; msg.textContent = "Szukam…";
      try {
        const r = await fetch("/api/nip/" + nip);
        const d = await r.json();
        if (!d.ok) { msg.textContent = d.error || "Nie znaleziono."; return; }
        $$("[data-nip-fill]", form).forEach((el) => {
          const v = d[el.dataset.nipFill];
          if (v) el.value = v;
        });
        input.value = nip;
        msg.textContent = "Uzupełniono: " + d.name + (d.status_vat ? " (VAT: " + d.status_vat + ")" : "");
      } catch (e) {
        msg.textContent = "Nie udało się pobrać danych. Wpisz je ręcznie.";
      } finally { btn.disabled = false; }
    }
    btn.addEventListener("click", run);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); run(); } });
  });

  // --- numer seryjny -> dane urządzenia z bazy ---
  const sn = $("[data-serial-lookup]");
  if (sn) {
    const msg = $("[data-serial-msg]");
    let last = "";
    sn.addEventListener("change", async () => {
      const v = sn.value.trim();
      if (!v || v === last) return;
      last = v;
      try {
        const d = await (await fetch("/api/maszyna?sn=" + encodeURIComponent(v))).json();
        if (!d.found) { msg.textContent = "Nie mamy tego urządzenia w bazie – uzupełnij dane ręcznie."; return; }
        $$("[data-machine-fill]").forEach((el) => { const x = d[el.dataset.machineFill]; if (x) el.value = x; });
        msg.innerHTML = "";
        msg.append("Znaleziono: " + [d.internal_no, d.manufacturer, d.model].filter(Boolean).join(" ") + ". ");
        const a = document.createElement("a");
        a.href = "/m/" + d.token; a.textContent = "Przejdź do strony urządzenia";
        msg.append(a);
      } catch (e) { /* bez podpowiedzi */ }
    });
  }

  // --- zapamiętanie danych kontaktowych na urządzeniu (dla niezalogowanych) ---
  const KEY = "serwis.contact";
  $$("[data-remember-contact]").forEach((form) => {
    const box = $("[data-remember]", form);
    if (!box) return;
    const fields = ["contact_name", "phone", "email"];
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) || "null");
      if (saved) fields.forEach((f) => { const el = form.elements[f]; if (el && !el.value && saved[f]) el.value = saved[f]; });
    } catch (e) { /* ignoruj */ }
    form.addEventListener("submit", () => {
      try {
        if (box.checked) {
          const d = {}; fields.forEach((f) => { d[f] = (form.elements[f] || {}).value || ""; });
          localStorage.setItem(KEY, JSON.stringify(d));
        } else localStorage.removeItem(KEY);
      } catch (e) { /* ignoruj */ }
    });
  });

  // --- pokaż/ukryj ---
  $$("[data-toggle]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    const t = $(a.dataset.toggle);
    if (t) t.hidden = !t.hidden;
  }));

  // --- zaznaczanie maszyn do druku naklejek ---
  const all = $("[data-check-all]");
  const rows = $$("[data-row-check]");
  const label = $("[data-sel-label]");
  if (label) {
    const initial = label.textContent;
    const upd = () => {
      const n = rows.filter((r) => r.checked).length;
      label.textContent = n ? "zaznaczone (" + n + ")" : initial;
    };
    rows.forEach((r) => r.addEventListener("change", upd));
    if (all) all.addEventListener("change", () => { rows.forEach((r) => { r.checked = all.checked; }); upd(); });
  }

  // nie wysyłaj formularza dwa razy
  $$("form").forEach((f) => f.addEventListener("submit", () => {
    const b = $("button:not([type=button])", f);
    if (b && f.method.toLowerCase() === "post") setTimeout(() => { b.disabled = true; }, 0);
  }));
})();
