// <sims-icon name="kebab-name" size="19" stroke="1.8"> — renders lucide icons (same set as apps/frontend/src/components/icon.tsx)
(function () {
  if (customElements.get("sims-icon")) return;
  var ALIAS = {
    "bar-chart-3": ["ChartColumn", "BarChart3", "ChartColumnBig"],
    "line-chart": ["ChartLine", "LineChart"],
    "pie-chart": ["ChartPie", "PieChart"],
    "more-horizontal": ["Ellipsis", "MoreHorizontal"],
    "check-circle-2": ["CircleCheck", "CheckCircle2"],
    "alert-triangle": ["TriangleAlert", "AlertTriangle"],
    "grip-vertical": ["GripVertical"],
  };
  var loading = null;
  function load() {
    if (window.lucide && window.lucide.icons) return Promise.resolve();
    if (loading) return loading;
    loading = new Promise(function (res, rej) {
      var s = document.createElement("script");
      s.src = "https://unpkg.com/lucide@0.460.0/dist/umd/lucide.min.js";
      s.onload = res;
      s.onerror = rej;
      document.head.appendChild(s);
    });
    return loading;
  }
  function pascal(n) {
    return n.split("-").map(function (p) { return p.charAt(0).toUpperCase() + p.slice(1); }).join("");
  }
  function render(el) {
    var name = el.getAttribute("name") || "";
    var size = el.getAttribute("size") || "19";
    var sw = el.getAttribute("stroke") || "1.8";
    var icons = (window.lucide && window.lucide.icons) || {};
    var cands = [pascal(name)].concat(ALIAS[name] || []);
    var node = null;
    for (var i = 0; i < cands.length; i++) if (icons[cands[i]]) { node = icons[cands[i]]; break; }
    if (!node) { el.innerHTML = ""; return; }
    var kids = node[0] === "svg" ? node[2] : node;
    var inner = kids.map(function (k) {
      var a = Object.keys(k[1] || {}).map(function (key) { return key + '="' + k[1][key] + '"'; }).join(" ");
      return "<" + k[0] + " " + a + "/>";
    }).join("");
    el.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" width="' + size + '" height="' + size +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' + sw +
      '" stroke-linecap="round" stroke-linejoin="round" style="display:block">' + inner + "</svg>";
  }
  class SimsIcon extends HTMLElement {
    static get observedAttributes() { return ["name", "size", "stroke"]; }
    connectedCallback() {
      this.style.display = "inline-flex";
      this.style.flexShrink = "0";
      var self = this;
      if (window.lucide && window.lucide.icons) render(this);
      else load().then(function () { render(self); });
    }
    attributeChangedCallback() {
      if (this.isConnected && window.lucide && window.lucide.icons) render(this);
    }
  }
  customElements.define("sims-icon", SimsIcon);
})();
