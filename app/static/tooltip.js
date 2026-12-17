// One shared tooltip for every element with a data-tip attribute (hover and keyboard focus).
(() => {
  const tip = document.getElementById("tooltip");
  if (!tip) return;
  let active = null;

  function show(el, x, y) {
    // Text only: tips contain category names and notes typed by the user.
    tip.textContent = el.dataset.tip;
    tip.hidden = false;
    const pad = 12;
    const w = tip.offsetWidth;
    const h = tip.offsetHeight;
    let left = x + pad;
    let top = y - h - pad;
    if (left + w > window.innerWidth - 8) left = x - w - pad;
    if (left < 8) left = 8;
    if (top < 8) top = y + pad;
    tip.style.left = `${left + window.scrollX}px`;
    tip.style.top = `${top + window.scrollY}px`;
  }

  function hide() {
    tip.hidden = true;
    if (active) active.classList.remove("hover");
    active = null;
  }

  document.addEventListener("pointermove", (e) => {
    const el = e.target.closest?.("[data-tip]");
    if (!el) return hide();
    if (el !== active) {
      if (active) active.classList.remove("hover");
      active = el;
      el.classList.add("hover");
    }
    show(el, e.clientX, e.clientY);
  });
  document.addEventListener("focusin", (e) => {
    const el = e.target.closest?.("[data-tip]");
    if (!el) return;
    const r = el.getBoundingClientRect();
    active = el;
    el.classList.add("hover");
    show(el, r.left + r.width / 2, r.top);
  });
  document.addEventListener("focusout", hide);
  document.addEventListener("scroll", hide, { passive: true });
})();
