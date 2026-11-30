// Tabs at the top of the page: show one view at a time.
//
// Follows the WAI-ARIA tabs pattern: click or Enter/Space selects a tab,
// arrow keys and Home/End move between tabs. The selected tab is kept in the
// URL hash (#stack, #test) so a reload or shared link opens the same view.
// Hidden panels keep their content and state; nothing is re-created.
"use strict";

(() => {
  const tabs = [...document.querySelectorAll('[role="tab"]')];
  if (tabs.length === 0) return;

  function select(tab, { focus = false, updateHash = true } = {}) {
    for (const other of tabs) {
      const selected = other === tab;
      other.setAttribute("aria-selected", String(selected));
      other.tabIndex = selected ? 0 : -1;
      document.getElementById(other.getAttribute("aria-controls")).hidden = !selected;
    }
    // Lets a view (e.g. a Plotly plot) resize itself once it is visible.
    document.getElementById(tab.getAttribute("aria-controls"))
      .dispatchEvent(new CustomEvent("tab:shown"));
    if (focus) tab.focus();
    if (updateHash && location.hash !== `#${tab.dataset.hash}`) {
      history.replaceState(null, "", `#${tab.dataset.hash}`);
    }
  }

  function tabFromHash() {
    const name = location.hash.slice(1);
    return tabs.find((t) => t.dataset.hash === name) ?? tabs[0];
  }

  for (const tab of tabs) {
    tab.addEventListener("click", () => select(tab));
    tab.addEventListener("keydown", (event) => {
      const index = tabs.indexOf(tab);
      const target = {
        ArrowRight: tabs[(index + 1) % tabs.length],
        ArrowLeft: tabs[(index - 1 + tabs.length) % tabs.length],
        Home: tabs[0],
        End: tabs[tabs.length - 1],
      }[event.key];
      if (target) {
        event.preventDefault();
        select(target, { focus: true });
      }
    });
  }

  window.addEventListener("hashchange", () => select(tabFromHash(), { updateHash: false }));
  select(tabFromHash(), { updateHash: false });
})();
