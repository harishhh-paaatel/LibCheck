// The librarian's desk: issue, return, take fine payments.
import { api } from "../api.js";
import { fineList, loanList, reservationList } from "../lists.js";
import { button, day, field, form, h, notify, pageHead, state, table } from "../ui.js";

export function deskPage({ user }) {
  let member = null;
  let barcodeFilter = "";
  const chosen = h("p", {}, "No member chosen yet.");
  const matches = h("div", {});
  const fines = fineList(() => ({ status: "open" }), { staff: true, admin: user.role === "admin" });
  const holds = reservationList(() => ({ status: "active" }),
    { staff: true, onChange: () => loans.first() });
  const loans = loanList(() => ({ status: "active", barcode: barcodeFilter }),
    { staff: true, onChange: () => { fines.reload(); holds.reload(); } });

  const choose = (found) => {
    member = found;
    chosen.textContent = `Member: ${found.name} (${found.email})`;
    matches.replaceChildren();
  };

  const findMember = form(
    [field("Find member by name or email", "q", { required: true, minlength: 2, maxlength: 100 })],
    "Find", async ({ q }) => {
      const page = await api.get("/members", { q });
      matches.replaceChildren(table([
        ["Name", (m) => m.name],
        ["Email", (m) => m.email],
        ["", (m) => button("Choose", async () => choose(m), { kind: "secondary" })],
      ], page.items, "No member matches."));
    });

  const issue = form(
    [field("Copy barcode to issue", "barcode", { required: true, minlength: 3, maxlength: 40 })],
    "Issue loan", async ({ barcode }, node) => {
      if (!member) throw new Error("Choose a member first.");
      const loan = await api.post("/loans", { user_id: member.id, barcode: barcode.trim() });
      node.reset();
      await loans.first();
      await holds.reload();
      notify(`Issued "${loan.book.title}" to ${member.name}. Due ${day(loan.due_at)}.`);
    });

  const copyInfo = h("div", {});
  const lookup = form(
    [field("Look up a copy by barcode", "barcode", { required: true, minlength: 3, maxlength: 40 })],
    "Look up", async ({ barcode }) => {
      const copy = await api.get(`/copies/by-barcode/${encodeURIComponent(barcode.trim())}`);
      copyInfo.replaceChildren(state(`${copy.barcode}: "${copy.book.title}" is ${copy.status.replace("_", " ")}.`));
      barcodeFilter = copy.status === "on_loan" ? copy.barcode : "";
      await loans.first();
    });

  const showAll = button("Show all active loans", async () => {
    barcodeFilter = "";
    copyInfo.replaceChildren();
    await loans.first();
  }, { kind: "secondary" });

  return [
    pageHead("Librarian desk", "Confirm reservations, issue, return and collect fines."),
    h("h2", {}, "Reservations to confirm"),
    h("p", { class: "muted" }, "Confirm when the member collects the book. Uncollected books are released after 24 hours."),
    holds,
    h("div", { class: "split" },
      h("section", { class: "card" }, h("h2", {}, "Issue a book"), findMember, matches, chosen, issue),
      h("section", { class: "card" }, h("h2", {}, "Find a returned book"), lookup, copyInfo, showAll)),
    h("h2", {}, "Active loans"), loans,
    h("h2", {}, "Unpaid fines"), fines,
  ];
}
