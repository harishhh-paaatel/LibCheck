import { api } from "../api.js";
import { day, h, loader, money, pageHead, state, table } from "../ui.js";

function bar(value, max) {
  const fill = h("div", { class: "bar", "aria-hidden": "true" });
  fill.style.width = `${max ? (value / max) * 160 : 0}px`;
  return h("div", {}, String(value), fill);
}

const stat = (label, value, kind = "") =>
  h("div", { class: `card stat ${kind}` }, h("span", {}, label), h("strong", {}, value));

function columns(weeks, max) {
  return h("div", { class: "card columns" }, weeks.map((w) => {
    const fill = h("div", { class: "column" });
    fill.style.height = `${max ? (w.loan_count / max) * 130 : 0}px`;
    const label = new Date(w.week_start).toLocaleDateString(undefined, { day: "numeric", month: "short" });
    return h("div", { title: `Week of ${day(w.week_start)}: ${w.loan_count} loans` },
      h("b", {}, String(w.loan_count)), fill, h("small", {}, label));
  }));
}

export function analyticsPage() {
  return [pageHead("Analytics", "How the library is being used."), loader(async () => {
    const [status, fines, top, weeks, categories] = await Promise.all(
      ["loan-status", "fines", "top-books", "loans-per-week", "category-usage"]
        .map((path) => api.get(`/analytics/${path}`)));
    const most = (rows) => Math.max(0, ...rows.map((r) => r.loan_count));
    return [
      h("div", { class: "stats" },
        stat("Current loans", status.current), stat("Overdue loans", status.overdue, status.overdue ? "warn" : ""),
        stat("Returned loans", status.returned), stat("Fines charged", money(fines.charged_paise)),
        stat("Fines paid", money(fines.paid_paise)), stat("Fines waived", money(fines.waived_paise)),
        stat("Still owed", money(fines.owed_paise), fines.owed_paise ? "warn" : "")),
      h("h2", {}, "Most borrowed books"),
      table([["Title", (r) => h("a", { href: `#/books/${r.book_id}` }, r.title)],
        ["Loans", (r) => bar(r.loan_count, most(top))]], top, "No loans yet."),
      h("h2", {}, "Loans per week"),
      weeks.length ? columns(weeks, most(weeks)) : state("No loans yet."),
      h("h2", {}, "Use by category"),
      table([["Category", (r) => r.name], ["Titles", (r) => r.book_count],
        ["Loans", (r) => bar(r.loan_count, most(categories))]], categories, "No categories yet."),
    ];
  })];
}
