// Small helpers shared by every view: building elements, icons, server calls, safe Markdown, motion.

export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) el.addEventListener(name.slice(2), value);
    else if (name === "class") el.className = value;
    else if (name === "data") Object.assign(el.dataset, value);
    else if (name === "style") Object.entries(value).forEach(([k, v]) => el.style.setProperty(k, v));
    else if (["value", "checked", "disabled", "open"].includes(name)) el[name] = value;
    else el.setAttribute(name, value === true ? "" : value);
  }
  // Text always goes in as text, never as HTML: papers and AI output are not trusted.
  el.append(...children.flat(3).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

const ICONS = {
  check: '<circle class="fill" cx="8" cy="8" r="7"/><path class="cut" d="m5 8.200 2.100 2.100L11 6.200"/>',
  clock: '<circle cx="8" cy="8" r="6.200"/><path d="M8 4.600V8l2.300 1.500"/>',
  alert: '<circle class="fill" cx="8" cy="8" r="7"/><path class="cut" d="M8 4.500v4.200M8 11.200v.1"/>',
  ring: '<circle cx="8" cy="8" r="6.200"/>',
  writing: '<circle cx="8" cy="8" r="6.200" stroke-dasharray="2.600 2.300"/>',
  skip: '<circle cx="8" cy="8" r="6.200"/><path d="M5.200 8h5.600"/>',
  calendar: '<path d="M2.500 4h11v9.500h-11zM2.500 7h11M5.500 2.500V5M10.500 2.500V5"/>',
  link: '<path d="M9.500 3h3.500v3.500M13 3 7.500 8.500M11.500 9.500V13H3V4.500h3.500"/>',
  flag: '<path d="M4 14V2.500h8L10 5.500l2 3H4"/>',
  auto: '<circle cx="8" cy="8" r="5.700"/><path class="solid" d="M8 2.300a5.700 5.700 0 0 1 0 11.400z"/>',
  light: '<circle cx="8" cy="8" r="2.800"/><path d="M8 1.500v1.300M8 13.200v1.300M1.500 8h1.300M13.200 8h1.300M3.400 3.400l.9.9M11.700 11.700l.9.9M3.400 12.600l.9-.9M11.700 4.300l.9-.9"/>',
  dark: '<path d="M13 9.600A5.600 5.600 0 0 1 6.400 3 5.600 5.600 0 1 0 13 9.600z"/>',
  file: '<path d="M4 2h5l3.500 3.500V14H4zM9 2v3.500h3.500"/>',
  close: '<path d="m4 4 8 8M12 4l-8 8"/>',
};

export function icon(name, tone = "") {
  const wrap = document.createElement("span");
  wrap.className = `icon ${tone}`;
  wrap.setAttribute("aria-hidden", "true");
  wrap.innerHTML = `<svg viewBox="0 0 16 16">${ICONS[name]}</svg>`; // fixed drawings above only
  return wrap;
}

export async function api(path, body, raw = false) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": raw ? "application/pdf" : "application/json" },
    body: raw ? body : JSON.stringify(body),
  };
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw Object.assign(new Error("The tutor is not running. Start it again and this page will reconnect."), { offline: true });
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(Array.isArray(detail) ? detail.map((d) => d.msg).join(". ") : detail || "Something went wrong.");
  }
  return data;
}

export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
export const hours = (n) => `${Number(n.toFixed(2))}h`;
export const percent = (n) => `${Math.round(n * 100)}%`;

const safeUrl = (url) => (/^https?:\/\//i.test(url) ? url : null);
export const outLink = (url, ...children) =>
  safeUrl(url) ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, ...children) : h("span", {}, ...children);

function inline(text) {
  const out = [];
  const pattern = /\*\*(.+?)\*\*|`([^`]+)`|\[((?:\\.|[^\]\\])+)\]\(<?([^)\s>]+)>?\)|\*([^*\s][^*]*)\*/g;
  const plain = (s) => s.replace(/\\([\\`*_{}[\]()#+\-.!|<>])/g, "$1");
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    out.push(plain(text.slice(last, m.index)));
    if (m[1]) out.push(h("strong", {}, inline(m[1])));
    else if (m[2]) out.push(h("code", {}, m[2]));
    else if (m[3]) out.push(outLink(m[4], plain(m[3])));
    else out.push(h("em", {}, inline(m[5])));
    last = m.index + m[0].length;
  }
  out.push(plain(text.slice(last)));
  return out;
}

export function markdown(source, { skipTitle = "" } = {}) {
  const root = h("div", { class: "prose" });
  let list = null;
  let para = [];
  const flush = () => {
    if (para.length) root.append(h("p", {}, inline(para.join(" "))));
    para = [];
  };
  const lines = source.split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^```/.test(line)) {
      flush(); list = null;
      const code = [];
      while (++i < lines.length && !/^```/.test(lines[i])) code.push(lines[i]);
      root.append(h("pre", {}, h("code", {}, code.join("\n"))));
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    const item = line.match(/^\s*(?:([-*+])|(\d+)[.)])\s+(.*)$/);
    const quote = line.match(/^>\s?(.*)$/);
    if (!line.trim()) { flush(); list = null; }
    else if (heading) {
      flush(); list = null;
      if (heading[2].trim().toLowerCase() === skipTitle.toLowerCase()) continue;
      root.append(h(`h${Math.min(6, Math.max(3, heading[1].length + 1))}`, {}, inline(heading[2])));
    } else if (item) {
      flush();
      const tag = item[1] ? "ul" : "ol";
      if (!list || list.localName !== tag) root.append((list = h(tag, item[2] ? { start: item[2] } : {})));
      list.append(h("li", {}, inline(item[3])));
    } else if (quote) { flush(); list = null; root.append(h("blockquote", {}, inline(quote[1]))); }
    else if (list && /^\s+/.test(line)) list.lastElementChild.append(" ", ...inline(line.trim()));
    else { list = null; para.push(line.trim()); }
  }
  flush();
  return root;
}

export const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// A critically damped spring, sampled into keyframes: settles without overshoot.
const SETTLE = (() => {
  const points = [];
  for (let i = 0; i <= 24; i++) {
    const x = (i / 24) * 9;
    points.push((1 - (1 + x) * Math.exp(-x)).toFixed(4));
  }
  points[24] = 1;
  return `linear(${points.join(",")})`;
})();

export function arrive(el, { x = 0, y = 0, duration = 460 } = {}) {
  if (!el) return;
  const from = calm() ? { opacity: 0 } : { opacity: 0, transform: `translate(${x}px, ${y}px)` };
  el.animate([from, { opacity: 1, transform: "none" }], { duration: calm() ? 160 : duration, easing: calm() ? "ease" : SETTLE });
}
