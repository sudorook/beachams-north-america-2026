// Small screens: the menu button shows and hides the navigation links.
(function () {
  document.documentElement.classList.add("js");
  var button = document.querySelector(".menu"), nav = document.getElementById("nav");
  if (!button || !nav) return;
  function set(open) {
    nav.classList.toggle("open", open);
    button.setAttribute("aria-expanded", open ? "true" : "false");
  }
  button.addEventListener("click", function () { set(!nav.classList.contains("open")); });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") set(false); });
})();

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
               (!fr.value || (fr.value === "changed" ? r.dataset.c === "1" :
                 r.dataset.r.split("|").indexOf(fr.value) !== -1));
      r.hidden = !ok;
      if (ok) shown++;
    });
    count.textContent = shown + " of " + rows.length;
  }
  // Links from the summary page arrive as species.html?r=<outcome>&g=<group>.
  var params = new URLSearchParams(window.location.search);
  [[fr, "r"], [fg, "g"]].forEach(function (pair) {
    var want = params.get(pair[1]);
    if (want && Array.prototype.some.call(pair[0].options, function (o) { return o.value === want || o.text === want; })) {
      pair[0].value = want;
    }
  });
  q.addEventListener("input", apply);
  fg.addEventListener("change", apply);
  fr.addEventListener("change", apply);
  apply();
})();
