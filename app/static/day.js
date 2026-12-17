// Day view selection: tap one block to edit it, tap a second to select the range between.
(() => {
  const grid = document.getElementById("day-grid");
  const sheet = document.getElementById("sheet");
  if (!grid || !sheet) return;

  const blocks = [...grid.querySelectorAll(".slot:not([disabled])")];
  const $ = (id) => document.getElementById(id);
  let anchor = null; // index of first tap
  let range = null; // [from, to] once selected

  function render() {
    blocks.forEach((b, i) => {
      const inRange = range ? i >= range[0] && i <= range[1] : i === anchor;
      b.classList.toggle("selected", inRange);
    });
    const sel = range ?? (anchor !== null ? [anchor, anchor] : null);
    if (!sel) {
      sheet.hidden = true;
      return;
    }
    const chosen = blocks.slice(sel[0], sel[1] + 1);
    const first = chosen[0];
    const last = chosen[chosen.length - 1];
    const logged = chosen.filter((b) => b.dataset.logged === "1");

    $("sheet-first").value = first.dataset.slot;
    $("sheet-last").value = last.dataset.slot;
    $("sheet-title").textContent = `${first.dataset.label}–${last.dataset.endLabel}`;

    const n = chosen.length;
    let sub = `${n} slot${n === 1 ? "" : "s"}`;
    if (logged.length && n > 1) sub += ` · ${logged.length} already logged will be replaced`;
    if (anchor !== null && !range) sub += " · tap another block to select a range";
    $("sheet-sub").textContent = sub;

    // Pre-fill the note and highlight the category when every selected slot agrees.
    const same = (key) => chosen.every((b) => b.dataset[key] === first.dataset[key]);
    $("sheet-note").value = same("note") ? first.dataset.note : "";
    const cat = same("category") ? first.dataset.category : "";
    sheet.querySelectorAll(".cat-btn").forEach((btn) => {
      btn.classList.toggle("selected", btn.value === cat);
    });
    $("sheet-clear").hidden = logged.length === 0;
    sheet.hidden = false;
    // Keep the selection visible above the sheet.
    const room = window.innerHeight - sheet.offsetHeight;
    const rect = last.getBoundingClientRect();
    if (rect.bottom > room - 8 || rect.top < 60) {
      window.scrollBy({ top: rect.bottom - room + 16, behavior: "smooth" });
    }
  }

  blocks.forEach((b, i) => {
    b.addEventListener("click", () => {
      if (range || anchor === null) {
        anchor = i;
        range = null;
      } else if (anchor === i) {
        anchor = null; // tapping the same block again deselects
      } else {
        range = [Math.min(anchor, i), Math.max(anchor, i)];
      }
      render();
    });
  });

  $("sheet-cancel").addEventListener("click", () => {
    anchor = null;
    range = null;
    render();
  });
})();
