// Loan, fine and reservation tables, shared by the "My ..." pages and the librarian desk.
import { api } from "./api.js";
import { button, day, field, form, h, money, moment, notify, pagedList, table, tag, toPaise } from "./ui.js";

function loanState(loan) {
  if (loan.returned_at) return tag(`returned ${day(loan.returned_at)}`);
  if (loan.is_overdue) return tag(`overdue, fine so far ${money(loan.expected_fine_paise)}`, "bad");
  return tag("on loan", "good");
}

export function loanList(params, { staff = false, onChange } = {}) {
  return pagedList(
    (page) => api.get("/loans", { ...params(), page }),
    (loans, reload) => {
      const done = async () => { await reload(); onChange?.(); };
      const actions = (l) => {
        if (l.returned_at) return l.fine_paise ? `Fine ${money(l.fine_paise)}` : "";
        return h("div", { class: "actions" },
          staff && button("Return", async () => {
            const result = await api.post(`/loans/${l.id}/return`);
            await done();
            notify(result.fine_paise
              ? `Returned. Late fine: ${money(result.fine_paise)}.`
              : "Returned. No fine.");
          }),
          button(`Renew (${l.renewals_count} used)`, async () => {
            const result = await api.post(`/loans/${l.id}/renew`);
            await done();
            notify(`Renewed. Now due ${day(result.due_at)}.`);
          }, { kind: "secondary" }));
      };
      const columns = [
        ["Book", (l) => h("a", { href: `#/books/${l.book.id}` }, l.book.title)],
        ["Copy", (l) => h("span", { class: "nowrap" }, l.barcode)],
        ["Borrowed", (l) => h("span", { class: "nowrap" }, day(l.borrowed_at))],
        ["Due", (l) => h("span", { class: "nowrap" }, day(l.due_at))],
        ["Status", loanState],
        ["Actions", actions],
      ];
      if (staff) columns.splice(1, 0, ["Member", (l) => l.user.name]);
      return table(columns, loans, "No loans to show.");
    });
}

export function fineList(params, { staff = false, admin = false } = {}) {
  return pagedList(
    (page) => api.get("/fines", { ...params(), page }),
    (fines, reload) => {
      const columns = [
        ["Added", (f) => day(f.created_at)],
        ["Fine", (f) => money(f.amount_paise)],
        ["Paid", (f) => money(f.paid_paise)],
        ["Waived", (f) => money(f.waived_paise)],
        ["Owed", (f) => f.owed_paise ? tag(money(f.owed_paise), "bad") : tag("settled", "good")],
      ];
      if (staff) {
        const actions = (f) => {
          if (f.owed_paise === 0) return "";
          const pay = form(
            [field("Amount (Rs)", "amount", { required: true, inputmode: "decimal", size: 8,
              value: money(f.owed_paise).slice(3) })],
            "Record payment", async (values) => {
              const paise = toPaise(values.amount);
              if (!paise) throw new Error("Enter an amount such as 25 or 25.50");
              await api.post(`/fines/${f.id}/payments`, { amount_paise: paise });
              await reload();
              notify("Payment recorded.");
            });
          const waive = admin && button("Waive rest", async () => {
            await api.post(`/fines/${f.id}/waive`);
            await reload();
            notify("Remaining fine waived.");
          }, { kind: "danger", confirm: `Waive ${money(f.owed_paise)} for ${f.user.name}?` });
          return h("div", { class: "actions" }, pay, waive);
        };
        columns.unshift(["Member", (f) => f.user.name]);
        columns.push(["Actions", actions]);
      }
      return table(columns, fines, "No fines.");
    });
}

export function reservationList(params, { staff = false, onChange } = {}) {
  return pagedList(
    (page) => api.get("/reservations", { ...params(), page }),
    (reservations, reload) => {
      const status = (r) => {
        if (r.status === "ready") {
          return r.hold_expired
            ? tag("hold expired", "bad")
            : tag(`collect by ${moment(r.hold_expires_at)}`, "good");
        }
        if (r.status === "queued") return tag(`queued, number ${r.queue_position} in line`);
        return tag(r.status);
      };
      const done = async (message) => {
        await reload();
        onChange?.();
        notify(message);
      };
      const actions = (r) => ["queued", "ready"].includes(r.status) && h("div", { class: "actions" },
        // The member is at the desk: confirming issues the held copy to them.
        staff && r.status === "ready" && !r.hold_expired && button("Confirm & issue", async () => {
          const loan = await api.post("/loans", { user_id: r.user.id, barcode: r.held_copy_barcode });
          await done(`Issued "${loan.book.title}" to ${r.user.name}. Due ${day(loan.due_at)}.`);
        }),
        button("Cancel", async () => {
          await api.delete(`/reservations/${r.id}`);
          await done("Reservation cancelled.");
        }, { kind: "danger", confirm: `Cancel the reservation for "${r.book.title}"?` }));
      const columns = [
        ["Book", (r) => h("a", { href: `#/books/${r.book.id}` }, r.book.title)],
        ["Requested", (r) => day(r.created_at)],
        ["Status", status],
        ["Actions", actions],
      ];
      if (staff) {
        columns.splice(1, 1, // "Member" and "Held copy" replace "Requested"
          ["Member", (r) => r.user.name], ["Held copy", (r) => r.held_copy_barcode ?? "—"]);
      }
      return table(columns, reservations, "No reservations to show.");
    });
}
