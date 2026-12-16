import { api } from "../api.js";
import { day, h, loader, money, table } from "../ui.js";

function bar(value, max) {
  const fill = h("div", { class: "bar", "aria-hidden": "true" });
  fill.style.width = `${max ? (value / max) * 160 : 0}px`;
  return h("div", {}, String(value), fill);
}

const stat = (label, value) => h("div", { class: "card" }, label, h("strong", {}, value));

export function analyticsPage() {
  return [h("h1", {}, "Analytics"), loader(async () => {
    const [status, fines, top, weeks, categories] = await Promise.all(
      ["loan-status", "fines", "top-books", "loans-per-week", "category-usage"]
        .map((path) => api.get(`/analytics/${path}`)));
    const most = (rows) => Math.max(0, ...rows.map((r) => r.loan_count));
    return [
      h("div", { class: "stats" },
        stat("Current loans", status.current), stat("Overdue loans", status.overdue),
        stat("Returned loans", status.returned), stat("Fines charged", money(fines.charged_paise)),
        stat("Fines paid", money(fines.paid_paise)), stat("Fines waived", money(fines.waived_paise)),
        stat("Still owed", money(fines.owed_paise))),
      h("h2", {}, "Most borrowed books"),
      table([["Title", (r) => h("a", { href: `#/books/${r.book_id}` }, r.title)],
        ["Loans", (r) => bar(r.loan_count, most(top))]], top, "No loans yet."),
      h("h2", {}, "Loans per week"),
      table([["Week starting", (r) => day(r.week_start)],
        ["Loans", (r) => bar(r.loan_count, most(weeks))]], weeks),
      h("h2", {}, "Use by category"),
      table([["Category", (r) => r.name], ["Titles", (r) => r.book_count],
        ["Loans", (r) => bar(r.loan_count, most(categories))]], categories, "No categories yet."),
    ];
  })];
}
