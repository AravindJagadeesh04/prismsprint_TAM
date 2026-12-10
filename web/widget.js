/* Prism TAM Sizer plugin: drop this tag on any page.
   <script src="https://YOUR-HOST/widget.js" data-sector="janitorial_us" data-segment="business" data-height="760"></script> */
(function () {
  var s = document.currentScript, base = s.src.replace(/\/widget\.js.*$/, "");
  var q = new URLSearchParams({ embed: "1" });
  ["sector", "segment", "year", "currency"].forEach(function (k) { if (s.dataset[k]) q.set(k, s.dataset[k]); });
  var f = document.createElement("iframe");
  f.src = base + "/?" + q; f.title = "Prism TAM Sizer"; f.loading = "lazy";
  f.style.cssText = "width:100%;border:1px solid #e3e3e8;border-radius:10px;height:" + (s.dataset.height || 760) + "px";
  s.parentNode.insertBefore(f, s);
})();
