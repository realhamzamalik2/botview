(() => {
  const bubble = document.createElement("div");
  bubble.className = "bubble"; bubble.id = "bubble"; bubble.setAttribute("role", "tooltip"); bubble.hidden = true;
  document.body.append(bubble);
  let owner = null, pinned = false;
  const hide = () => { bubble.hidden = true; owner?.removeAttribute("aria-describedby"); owner = null; pinned = false; };
  const show = (button) => {
    if (owner !== button) hide();
    owner = button;
    (button.closest("dialog") || document.body).append(bubble);
    bubble.textContent = button.dataset.tip; bubble.hidden = false;
    button.setAttribute("aria-describedby", "bubble");
    const b = button.getBoundingClientRect(), w = bubble.offsetWidth, h = bubble.offsetHeight;
    const below = b.bottom + 8 + h < innerHeight;
    bubble.style.left = Math.max(12, Math.min(innerWidth - w - 12, b.left + b.width / 2 - w / 2)) + "px";
    bubble.style.top = (below ? b.bottom + 8 : Math.max(8, b.top - h - 8)) + "px";
  };
  const tipOf = (event) => event.target.closest?.(".tip");
  document.addEventListener("pointerover", (e) => { const t = tipOf(e); if (t && e.pointerType === "mouse" && !pinned) show(t); });
  document.addEventListener("pointerout", (e) => { if (tipOf(e) && !pinned) hide(); });
  document.addEventListener("focusin", (e) => { const t = tipOf(e); if (t && t.matches(":focus-visible")) show(t); });
  document.addEventListener("focusout", (e) => { if (tipOf(e)) hide(); });
  document.addEventListener("click", (e) => {
    const t = tipOf(e);
    if (!t) return hide();
    e.preventDefault();
    if (pinned && owner === t) return hide();
    show(t); pinned = true;
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !bubble.hidden) { e.preventDefault(); hide(); }
  });
  addEventListener("scroll", hide, true); addEventListener("resize", hide);
})();
