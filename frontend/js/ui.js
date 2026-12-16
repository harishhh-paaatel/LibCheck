// Shared DOM, table, form and pager helpers. Text is always added as text nodes
// (never innerHTML), so data from the server can never run as script.

export function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (key === "value") node.value = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  // A <select> can only take its value once its options exist.
  if (tag === "select" && attrs?.value !== undefined) node.value = attrs.value;
  return node;
}

export function notify(message, kind = "good") {
  const box = document.getElementById("notice");
  box.className = kind;
  box.textContent = message;
  if (message) box.scrollIntoView({ block: "nearest" });
}

// Run a button's or form's action once, showing any error.
export async function act(control, work, success) {
  const buttons = control.tagName === "FORM" ? [...control.querySelectorAll("button")] : [control];
  buttons.forEach((b) => (b.disabled = true));
  notify("");
  try {
    await work();
    if (success) notify(success);
  } catch (error) {
    notify(error.message, "bad");
  } finally {
    buttons.forEach((b) => (b.disabled = false));
  }
}

export function button(label, onClick, { kind = "", confirm } = {}) {
  return h("button", {
    type: "button",
    class: kind,
    onclick: (event) => {
      if (confirm && !window.confirm(confirm)) return;
      act(event.currentTarget, onClick);
    },
  }, label);
}

export function field(label, name, attrs = {}) {
  const { options, multiline, value, ...rest } = attrs;
  let input;
  if (options) {
    input = h("select", { name, value, ...rest },
      options.map(([option, text]) => h("option", { value: option }, text)));
  } else if (multiline) {
    input = h("textarea", { name, rows: 3, ...rest }, value ?? "");
  } else {
    input = h("input", { name, value, ...rest });
  }
  return h("label", {}, label, input);
}

// onSubmit gets the form values as an object.
export function form(fields, submitLabel, onSubmit, { layout = "row" } = {}) {
  return h("form", {
    class: layout,
    onsubmit: (event) => {
      event.preventDefault();
      const node = event.currentTarget;
      const values = Object.fromEntries(new FormData(node));
      act(node, () => onSubmit(values, node));
    },
  }, fields, h("button", { type: "submit" }, submitLabel));
}

export const pageHead = (title, subtitle) =>
  h("div", { class: "page-head" }, h("h1", {}, title), subtitle && h("p", {}, subtitle));

export const state = (text, kind = "") => h("p", { class: `state ${kind}` }, text);

export function table(columns, rows, emptyText = "Nothing here yet.") {
  if (!rows.length) return state(emptyText);
  return h("div", { class: "table-wrap" },
    h("table", {},
      h("thead", {}, h("tr", {}, columns.map(([title]) => h("th", { scope: "col" }, title)))),
      h("tbody", {}, rows.map((row) =>
        h("tr", {}, columns.map(([, cell]) => h("td", {}, cell(row))))))));
}

// A block that loads itself: shows "Loading", then the content, or an error with Retry.
export function loader(load) {
  const box = h("div", {});
  let latest = 0;
  box.reload = async () => {
    const mine = ++latest;
    box.setAttribute("aria-busy", "true");
    if (!box.hasChildNodes()) box.append(state("Loading…"));
    try {
      const content = await load();
      if (mine === latest) box.replaceChildren(...[content].flat().filter(Boolean));
    } catch (error) {
      if (mine === latest) {
        box.replaceChildren(state(error.message, "error"), button("Try again", box.reload));
      }
    }
    if (mine === latest) box.removeAttribute("aria-busy");
  };
  box.reload();
  return box;
}

// Paginated list: fetchPage(page) returns {items,total,page_size}; render(items, reload, data).
export function pagedList(fetchPage, render) {
  let page = 1;
  const box = loader(async () => {
    let data = await fetchPage(page);
    const pages = Math.max(1, Math.ceil(data.total / data.page_size));
    if (page > pages) { // the last row of the last page went away
      page = pages;
      data = await fetchPage(page);
    }
    const go = (step) => () => { page += step; return box.reload(); };
    const previous = button("Previous", go(-1), { kind: "secondary" });
    const next = button("Next", go(1), { kind: "secondary" });
    previous.disabled = page <= 1;
    next.disabled = page >= pages;
    return [
      render(data.items, box.reload, data),
      pages > 1 && h("div", { class: "pager" }, previous, `Page ${page} of ${pages}`, next),
    ];
  });
  box.first = () => { page = 1; return box.reload(); };
  return box;
}

export const money = (paise) =>
  `Rs ${Math.floor(paise / 100)}.${String(paise % 100).padStart(2, "0")}`;

// "12.50" -> 1250, without floating point. Returns null if it is not an amount.
export function toPaise(text) {
  const match = /^(\d{1,5})(?:\.(\d{1,2}))?$/.exec(text.trim());
  return match ? Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0")) : null;
}

export const day = (iso) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }) : "—";
export const moment = (iso) =>
  iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—";

export const tag = (text, kind = "") => h("span", { class: `tag ${kind}` }, text);
