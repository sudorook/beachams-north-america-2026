// Tooltip for chart marks: any element with data-tip, on hover or keyboard focus.
(function () {
  var tip = document.getElementById("tip");
  if (!tip) return;
  function show(el, x, y) {
    tip.textContent = el.getAttribute("data-tip");
    tip.hidden = false;
    var w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.max(8, Math.min(x + 12, window.innerWidth - w - 8)) + "px";
    tip.style.top = (y - h - 10 < 8 ? y + 16 : y - h - 10) + "px";
  }
  document.addEventListener("mousemove", function (ev) {
    var el = ev.target.closest && ev.target.closest("[data-tip]");
    if (el) show(el, ev.clientX, ev.clientY); else tip.hidden = true;
  });
  document.addEventListener("focusin", function (ev) {
    var el = ev.target.closest && ev.target.closest("[data-tip]");
    if (!el) return;
    var r = el.getBoundingClientRect();
    show(el, r.left + r.width / 2, r.top);
  });
  document.addEventListener("focusout", function () { tip.hidden = true; });
})();

// Species table: filter by name, group and outcome.
(function () {
  var table = document.getElementById("species");
  if (!table) return;
  var q = document.getElementById("q"), fg = document.getElementById("fg"),
      fr = document.getElementById("fr"), count = document.getElementById("count");
  var rows = Array.prototype.slice.call(table.tBodies[0].rows);
  var text = rows.map(function (r) {
    return (r.cells[0].textContent + " " + r.cells[1].textContent).toLowerCase();
  });
  function apply() {
    var needle = q.value.trim().toLowerCase(), shown = 0;
    rows.forEach(function (r, i) {
      var ok = (!needle || text[i].indexOf(needle) !== -1) &&
               (!fg.value || r.dataset.g === fg.value) &&
               (!fr.value || r.dataset.r === fr.value);
      r.hidden = !ok;
      if (ok) shown++;
    });
    count.textContent = shown + " of " + rows.length;
  }
  q.addEventListener("input", apply);
  fg.addEventListener("change", apply);
  fr.addEventListener("change", apply);
  apply();
})();
