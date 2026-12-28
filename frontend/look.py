"""Shared styling and the Auto / Light / Dark switch."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

_SWITCH_HTML = """
<div class="track" role="radiogroup" aria-label="Appearance">
  <span class="thumb"></span>
  <button role="radio" data-mode="System">Auto</button>
  <button role="radio" data-mode="Light">Light</button>
  <button role="radio" data-mode="Dark">Dark</button>
</div>
"""

_SWITCH_CSS = """
:host { display: block; }
.track {
  position: relative; display: grid; grid-template-columns: repeat(3, 1fr); width: 13rem; margin-left: auto;
  padding: 3px; box-sizing: border-box; border-radius: 999px;
  background: color-mix(in srgb, var(--st-text-color) 9%, transparent);
}
button {
  position: relative; border: 0; background: none; padding: 0.4rem 0; border-radius: 999px; cursor: pointer;
  font: 500 0.8125rem var(--st-font); letter-spacing: 0.005em; color: var(--st-text-color); opacity: 0.75;
}
button[aria-checked="true"] { opacity: 1; font-weight: 600; }
button:focus-visible { outline: 3px solid var(--st-link-color); }
.thumb {
  position: absolute; inset: 3px auto 3px 3px; width: calc((100% - 6px) / 3); border-radius: 999px;
  background: light-dark(#fff, #55555c); box-shadow: 0 1px 4px rgb(0 0 0 / 18%);
  transform: translateX(calc(100% * var(--index, 0))); transition: transform 300ms cubic-bezier(0.22, 1, 0.36, 1);
}
@media (prefers-reduced-motion: reduce) { .thumb { transition: none; } }
"""

# Streamlit has no call for changing the theme, so this saves the choice where Streamlit's own menu
# saves it and reloads. The storage name belongs to the version pinned in requirements.txt.
_SWITCH_JS = """
export default function ({ parentElement }) {
  const key = `stActiveTheme-${window.location.pathname}-v2`;
  const group = parentElement.querySelector(".track");
  const buttons = [...group.querySelectorAll("button")];
  const show = (mode) => buttons.forEach((b, i) => {
    const on = b.dataset.mode === mode;
    b.setAttribute("aria-checked", on);
    b.tabIndex = on ? 0 : -1;
    if (on) group.style.setProperty("--index", i);
  });
  let saved = "System";
  try { saved = JSON.parse(localStorage.getItem(key)) || "System"; } catch {}
  show(buttons.some((b) => b.dataset.mode === saved) ? saved : "System");
  const choose = (mode) => {
    if (mode === saved) return;
    saved = mode;
    show(mode);
    localStorage.setItem(key, JSON.stringify(mode));
    setTimeout(() => window.location.reload(), 180);
  };
  buttons.forEach((b, i) => {
    b.onclick = () => choose(b.dataset.mode);
    b.onkeydown = (e) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (step) choose(buttons[(i + step + 3) % 3].dataset.mode);
    };
  });
}
"""

_switch = st.components.v2.component("appearance_switch", html=_SWITCH_HTML, css=_SWITCH_CSS, js=_SWITCH_JS)


def apply() -> None:
    st.html(Path(__file__).with_name("style.css"))


def appearance_switch() -> None:
    _switch(key="appearance")
