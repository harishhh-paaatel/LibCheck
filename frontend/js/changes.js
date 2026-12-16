// Turns an audit entry's "before" and "after" records into readable lines.
import { h, moment, money } from "./ui.js";

const HIDDEN = new Set(["id", "token_version"]);
const DATE = /^\d{4}-\d\d-\d\dT/;

export const words = (name) => {
  const text = name.replace(/_paise$/, "").replace(/_id$/, "").replace(/[._]/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

function show(key, value) {
  if (value === null || value === undefined || value === "") return "none";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") {
    if (key.endsWith("_paise")) return money(value);
    return key.endsWith("_id") ? `#${value}` : String(value);
  }
  if (Array.isArray(value)) return value.map((item) => show(key, item)).join(", ") || "none";
  if (typeof value === "object") {
    return Object.entries(value).map(([k, v]) => `${words(k)}: ${show(k, v)}`).join(", ");
  }
  return DATE.test(value) ? moment(value) : value;
}

export function changes(before, after) {
  const keys = [...new Set([...Object.keys(before ?? {}), ...Object.keys(after ?? {})])]
    .filter((key) => !HIDDEN.has(key));
  const both = before && after;
  const lines = keys
    // For an edit show only what changed; for a new record skip the empty fields.
    .filter((key) => both
      ? JSON.stringify(before[key]) !== JSON.stringify(after[key])
      : (after ?? before)[key] !== null)
    .map((key) => h("li", {},
      h("span", { class: "key" }, words(key)),
      both
        ? [h("span", { class: "old" }, show(key, before[key])), h("span", { class: "arrow" }, "→"),
            h("span", { class: "new" }, show(key, after[key]))]
        : h("span", { class: "new" }, show(key, (after ?? before)[key]))));
  return lines.length ? h("ul", { class: "changes" }, lines) : "No details";
}
