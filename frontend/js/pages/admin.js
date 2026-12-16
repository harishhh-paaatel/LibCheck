import { api } from "../api.js";
import { changes, words } from "../changes.js";
import { button, field, form, h, moment, notify, pageHead, pagedList, table, tag } from "../ui.js";

export function usersPage({ user: me }) {
  let filters = {};
  const list = pagedList(
    (page) => api.get("/users", { ...filters, page }),
    (users, reload) => {
      const role = (u) => {
        if (u.id === me.id) return u.role;
        const select = h("select", {
          "aria-label": `Role of ${u.name}`,
          value: u.role,
          onchange: async () => {
            try {
              await api.patch(`/users/${u.id}/role`, { role: select.value });
              notify(`${u.name} is now ${select.value}.`);
            } catch (error) {
              notify(error.message, "bad");
            }
            await reload();
          },
        }, ["member", "librarian", "admin"].map((r) => h("option", { value: r }, r)));
        return select;
      };
      const actions = (u) => u.id === me.id ? "(you)" :
        button(u.is_active ? "Disable" : "Enable", async () => {
          await api.patch(`/users/${u.id}/active`, { is_active: !u.is_active });
          await reload();
        }, { kind: u.is_active ? "danger" : "secondary" });
      return table([
        ["Name", (u) => u.name],
        ["Email", (u) => u.email],
        ["Role", role],
        ["Account", (u) => u.is_active ? tag("active", "good") : tag("disabled", "bad")],
        ["Actions", actions],
      ], users, "No users match.");
    });

  return [pageHead("Users", "Manage roles and access."),
    h("div", { class: "card" }, form([
      field("Name or email", "q", { type: "search", maxlength: 100 }),
      field("Role", "role", { options: [["", "Any"], ["member", "member"], ["librarian", "librarian"], ["admin", "admin"]] }),
    ], "Filter", async (v) => { filters = v; await list.first(); })),
    list];
}

export function auditPage() {
  let filters = {};
  const list = pagedList(
    (page) => api.get("/audit-logs", { ...filters, page }),
    (rows) => table([
      ["When", (r) => h("span", { class: "nowrap" }, moment(r.created_at))],
      ["Who", (r) => r.actor_id === null ? tag("System") : tag(`User #${r.actor_id}`, "info")],
      ["What happened", (r) => h("div", {},
        h("strong", {}, words(r.action)),
        h("small", {}, `${words(r.entity_type)} #${r.entity_id ?? "-"} · ${r.action}`))],
      ["Changes", (r) => changes(r.before, r.after)],
    ], rows, "No audit entries match."));

  return [pageHead("Audit log", "Every change in the library, newest first."),
    h("div", { class: "card" }, form([
      field("Action code (exact)", "action", { placeholder: "loan.issued" }),
      field("Record type", "entity_type", { placeholder: "loan" }),
    ], "Filter", async (v) => { filters = v; await list.first(); })),
    list];
}
