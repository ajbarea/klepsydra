// A small DOM for unit tests of the side drawers (src/fleet-sidepanel.test.js,
// src/fleet-drawer.test.js): elements that hold children, attributes, classes,
// focus and a dialog's three states, and nothing that lays out or paints.

export class El extends EventTarget {
  constructor(tag) {
    super();
    Object.assign(this, { tag, kids: [], attrs: {}, dataset: {}, hidden: false, parent: null, id: "", open: false, modal: false });
    this.props = new Map();
    this.style = { setProperty: (k, v) => this.props.set(k, v) };
    const held = new Set();
    this.classList = {
      add: (...c) => c.forEach((x) => held.add(x)),
      remove: (...c) => c.forEach((x) => held.delete(x)),
      contains: (c) => held.has(c),
      toggle: (c, on = !held.has(c)) => (on ? held.add(c) : held.delete(c), on),
    };
    Object.defineProperty(this, "className", { get: () => [...held].join(" "), set: (v) => (held.clear(), v.split(" ").filter(Boolean).forEach((c) => held.add(c))) });
  }
  get isConnected() { return true; }
  get parentElement() { return this.parent; }
  get textContent() { return this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }
  set textContent(v) { this.kids = [String(v)]; }
  get rows() { return this.kids.flatMap((k) => (k.tag === "tr" ? [k] : (k.rows ?? []))); }
  get cells() { return this.kids; }
  get tHead() { return this.kids.find((k) => k.tag === "thead"); }
  get tBodies() { return this.kids.filter((k) => k.tag === "tbody"); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = v; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  append(...kids) {
    for (const k of kids) {
      if (k instanceof El) {
        if (k.parent) k.parent.kids = k.parent.kids.filter((x) => x !== k);
        k.parent = this;
      }
      this.kids.push(k);
    }
  }
  replaceChildren(...kids) { this.kids = []; this.append(...kids); }
  contains(n) { for (let x = n; x; x = x.parent) if (x === this) return true; return false; }
  closest() { return null; }
  /** `#id`, `.class`, a tag, or `:modal`. */
  matches(sel) {
    if (sel === ":modal") return this.modal;
    if (sel[0] === "#") return this.id === sel.slice(1);
    return sel[0] === "." ? this.classList.contains(sel.slice(1)) : this.tag === sel;
  }
  querySelector(sel) {
    for (const k of this.kids) {
      if (!(k instanceof El)) continue;
      const f = k.matches(sel) ? k : k.querySelector(sel);
      if (f) return f;
    }
    return null;
  }
  querySelectorAll() { return []; }
  find(id) { return this.querySelector(`#${id}`); }
  focus() { document.activeElement = this; }
  blur() { document.activeElement = document.body; }
  show() { this.open = true; }
  showModal() { this.open = this.modal = true; }
  close() { this.open = this.modal = false; }
  /** Dispatch a `type` event with `fields`; the event, to ask whether it was prevented. */
  send(type, fields = {}) {
    const e = Object.assign(new Event(type, { cancelable: true, bubbles: true }), fields);
    this.dispatchEvent(e);
    return e;
  }
}

/**
 * Put a page `width` wide in the globals, its localStorage holding `kept`.
 * `resize(w)` changes the width as a window does; `key(fields)` is a key press on the page.
 */
export function page({ width = 1920, kept = {} } = {}) {
  const queries = [];
  const onPage = new EventTarget();
  const matches = (q) => innerWidth >= Number(q.match(/min-width: (\d+)px/)?.[1] ?? Infinity) || innerWidth <= Number(q.match(/max-width: (\d+)px/)?.[1] ?? -1);
  const body = new El("body");
  Object.assign(globalThis, {
    HTMLElement: El,
    document: {
      createElement: (t) => new El(t),
      createElementNS: (_, t) => new El(t),
      createTextNode: (t) => t,
      body,
      documentElement: Object.defineProperty(new El("html"), "clientWidth", { get: () => innerWidth }),
      activeElement: body,
      addEventListener() {},
      querySelector: () => null,
      getElementById: (id) => body.find(id),
    },
    matchMedia: (q) => {
      const media = { q, was: matches(q), get matches() { return matches(q); }, heard: [], addEventListener: (_, fn) => media.heard.push(fn) };
      queries.push(media);
      return media;
    },
    ResizeObserver: class {
      observe() {}
    },
    innerWidth: width,
    addEventListener: onPage.addEventListener.bind(onPage),
    removeEventListener: onPage.removeEventListener.bind(onPage),
    requestAnimationFrame: () => 1,
    cancelAnimationFrame() {},
    localStorage: { getItem: (k) => kept[k] ?? null, setItem: (k, v) => (kept[k] = String(v)) },
    location: { protocol: "http:", search: "", hash: "", hostname: "localhost", pathname: "/src/wall.html" },
  });
  globalThis.window = globalThis;
  return {
    body,
    kept,
    resize(w) {
      globalThis.innerWidth = w;
      onPage.dispatchEvent(new Event("resize"));
      for (const m of queries) if (m.matches !== m.was) (m.was = m.matches, m.heard.forEach((fn) => fn()));
    },
    key(fields) {
      const e = Object.assign(new Event("keydown", { cancelable: true }), { ctrlKey: false, altKey: false, metaKey: false, ...fields });
      onPage.dispatchEvent(e);
      return e;
    },
  };
}
