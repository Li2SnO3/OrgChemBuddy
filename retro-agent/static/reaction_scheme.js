/* Shared reaction-scheme renderer for the main route page.
 * Uses the same .rxn-scheme markup/CSS contract as lab_manual.py's report.
 * Loaded with defer so it can replace the older simple routeFlow after the inline script. */
(function () {
  'use strict';

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c];
    });
  }

  function speciesBlock(smiles, name) {
    var raw = String(smiles || '').trim();
    var parts = raw.split('.').map(function (p) { return p.trim(); }).filter(Boolean);
    var safeName = esc(name || '');
    if (!raw || !parts.length) {
      return '<div class="rxn-mol"><div class="rxn-missing">结构不可绘制</div>'
        + (safeName ? '<div class="rxn-name">' + safeName + '</div>' : '') + '</div>';
    }
    var imgs = parts.map(function (p) {
      return '<div class="rxn-fragment"><img src="/api/structure?smiles='
        + encodeURIComponent(p) + '" alt="' + (safeName || '结构式') + '" loading="lazy"></div>';
    }).join('<span class="rxn-plus">+</span>');
    return '<div class="rxn-mol"><div class="rxn-parts">' + imgs + '</div>'
      + (safeName ? '<div class="rxn-name">' + safeName + '</div>' : '')
      + '<div class="rxn-smiles">' + esc(raw) + '</div></div>';
  }

  function schemeStep(s, i) {
    var idx = (s && s.index != null) ? s.index : (i + 1);
    var cond = String((s && (s.conditions || s.reaction_condition || '')) || '').trim();
    var type = String((s && s.reaction_type) || '').trim();
    var from = speciesBlock(s && s.from_smiles, s && s.from);
    var to = speciesBlock(s && s.to_smiles, s && s.to);
    var condHtml = cond
      ? '<div class="rxn-cond">' + esc(cond) + '</div>'
      : '<div class="rxn-cond rxn-cond-empty">条件未给出</div>';
    var typeHtml = type ? '<div class="rxn-type">' + esc(type) + '</div>' : '';
    return '<div class="rxn-scheme" data-step="' + esc(idx) + '">'
      + from
      + '<div class="rxn-arrow"><div class="rxn-step-tag">第 ' + esc(idx) + ' 步</div>'
      + condHtml
      + '<div class="rxn-line"></div>' + typeHtml + '</div>'
      + to + '</div>';
  }

  window.routeFlow = function (steps) {
    steps = Array.isArray(steps) ? steps : [];
    if (!steps.length) return '';
    return '<div class="route-panel"><div class="route-title-row"><div class="route-title">🧭 路线图 · 每步反应式</div>'
      + '<span class="route-sub">结构 + 条件 + 产物</span></div>'
      + '<div class="route-schemes">' + steps.map(schemeStep).join('') + '</div></div>';
  };

  // If restoreLastMatch() already rendered before this defer script ran, re-render the route panel.
  function upgradeExisting() {
    var steps = window.__lastSteps;
    if (!Array.isArray(steps) || !steps.length) return;
    var panels = document.querySelectorAll('.route-panel');
    for (var i = 0; i < panels.length; i++) {
      panels[i].outerHTML = window.routeFlow(steps);
    }
  }
  upgradeExisting();
  window.addEventListener('DOMContentLoaded', upgradeExisting);
})();
