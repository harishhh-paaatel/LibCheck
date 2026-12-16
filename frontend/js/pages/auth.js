import { api, token } from "../api.js";
import { field, form, h } from "../ui.js";

const welcome = (title, subtitle, card, footer) => h("div", { class: "welcome" },
  h("section", { class: "hero" },
    h("div", { class: "logo" }, "LibCheck"),
    h("h2", {}, "Your library, beautifully organised."),
    h("p", {}, "Search the collection, reserve what you love and keep track of every loan.")),
  h("section", { class: "signin" }, h("h1", {}, title), h("p", { class: "muted" }, subtitle), card, footer));

async function signIn(email, password, session) {
  const result = await api.post("/auth/login", { email, password });
  token.set(result.access_token);
  session.signedIn(result.user);
}

export function loginPage({ session }) {
  return welcome("Welcome back", "Log in to your account.",
    form([
      field("Email", "email", { type: "email", required: true, autocomplete: "username" }),
      field("Password", "password", { type: "password", required: true, autocomplete: "current-password" }),
    ], "Log in", (v) => signIn(v.email, v.password, session), { layout: "stack" }),
    h("p", {}, "No account? ", h("a", { href: "#/register" }, "Register as a member")));
}

export function registerPage({ session }) {
  return welcome("Create your account", "Join the library as a member.",
    form([
      field("Name", "name", { required: true, maxlength: 100, autocomplete: "name" }),
      field("Email", "email", { type: "email", required: true, autocomplete: "email" }),
      field("Password (at least 8 characters)", "password",
        { type: "password", required: true, minlength: 8, autocomplete: "new-password" }),
    ], "Create account", async (v) => {
      await api.post("/auth/register", v);
      await signIn(v.email, v.password, session);
    }, { layout: "stack" }),
    h("p", {}, h("a", { href: "#/login" }, "I already have an account")));
}
