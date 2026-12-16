// Layout and hash routing. The server enforces every permission; hiding a link here is
// only for convenience.
import { api, token } from "./api.js";
import { auditPage, usersPage } from "./pages/admin.js";
import { analyticsPage } from "./pages/analytics.js";
import { loginPage, registerPage } from "./pages/auth.js";
import { bookPage, cataloguePage } from "./pages/catalogue.js";
import { deskPage } from "./pages/desk.js";
import { managePage } from "./pages/manage.js";
import { myFinesPage, myLoansPage, myReservationsPage } from "./pages/mine.js";
import { icon } from "./icons.js";
import { button, h, notify, state } from "./ui.js";

const ANY = ["member", "librarian", "admin"];
const STAFF = ["librarian", "admin"];
const ADMIN = ["admin"];
const MEMBER = ["member"]; // staff work from the desk instead

const ROUTES = [
  { path: /^login$/, page: loginPage },
  { path: /^register$/, page: registerPage },
  { path: /^books$/, page: cataloguePage, roles: ANY, nav: ["books", "Catalogue"] },
  { path: /^books\/(\d+)$/, page: bookPage, roles: ANY },
  { path: /^my-loans$/, page: myLoansPage, roles: MEMBER, nav: ["my-loans", "My loans"] },
  { path: /^my-fines$/, page: myFinesPage, roles: MEMBER, nav: ["my-fines", "My fines"] },
  { path: /^my-reservations$/, page: myReservationsPage, roles: MEMBER, nav: ["my-reservations", "My reservations"] },
  { path: /^desk$/, page: deskPage, roles: STAFF, nav: ["desk", "Desk"] },
  { path: /^manage$/, page: managePage, roles: STAFF, nav: ["manage", "Manage books"] },
  { path: /^analytics$/, page: analyticsPage, roles: STAFF, nav: ["analytics", "Analytics"] },
  { path: /^users$/, page: usersPage, roles: ADMIN, nav: ["users", "Users"] },
  { path: /^audit$/, page: auditPage, roles: ADMIN, nav: ["audit", "Audit log"] },
];

let user = null;
let shown = 0;

const session = {
  signedIn(found) {
    user = found;
    location.hash = "#/books";
  },
};

function signOut() {
  token.clear();
  user = null;
  location.hash = "#/login";
}

function drawNav(current) {
  const nav = document.getElementById("nav");
  document.body.classList.toggle("signed-out", !user);
  if (!user) return nav.replaceChildren();
  nav.replaceChildren(
    ...ROUTES.filter((r) => r.nav && r.roles.includes(user.role)).map((r) =>
      h("a", { href: `#/${r.nav[0]}`, "aria-current": r.nav[0] === current ? "page" : null },
        icon(r.nav[0]), r.nav[1])),
    h("div", { class: "who" },
      h("span", { class: "avatar", "aria-hidden": "true" }, user.name.charAt(0).toUpperCase()),
      h("span", {}, user.name, h("small", {}, user.role))),
    button("Log out", async () => signOut(), { kind: "logout" }));
}

async function render() {
  const mine = ++shown;
  const main = document.getElementById("main");
  const [path] = location.hash.replace(/^#\/?/, "").split("?");

  if (!user && token.get()) {
    main.replaceChildren(state("Loading…"));
    try {
      user = await api.get("/auth/me");
    } catch (error) {
      if (error.status !== 401) {
        main.replaceChildren(state(error.message, "error"), button("Try again", render));
        return;
      }
    }
    if (mine !== shown) return;
  }

  const route = ROUTES.find((r) => r.path.test(path));
  if (!user && (!route || route.roles)) return void location.replace("#/login");
  if (user && (!route || !route.roles)) return void location.replace("#/books");

  drawNav(path.split("/")[0]);
  if (route.roles && !route.roles.includes(user.role)) {
    main.replaceChildren(state("Your account cannot open this page.", "error"));
    return;
  }
  const params = route.path.exec(path).slice(1);
  main.replaceChildren(...[route.page({ user, session, params })].flat());
  main.focus();
}

window.addEventListener("hashchange", () => { notify(""); render(); });
window.addEventListener("libcheck:signed-out", () => {
  user = null;
  location.hash = "#/login";
  setTimeout(() => notify("Your session ended. Please log in again.", "bad"), 100);
});
render();
