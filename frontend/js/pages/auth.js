import { api, token } from "../api.js";
import { field, form, h } from "../ui.js";

async function signIn(email, password, session) {
  const result = await api.post("/auth/login", { email, password });
  token.set(result.access_token);
  session.signedIn(result.user);
}

export function loginPage({ session }) {
  return [
    h("h1", {}, "Log in"),
    h("div", { class: "card" }, form([
      field("Email", "email", { type: "email", required: true, autocomplete: "username" }),
      field("Password", "password", { type: "password", required: true, autocomplete: "current-password" }),
    ], "Log in", (v) => signIn(v.email, v.password, session), { layout: "stack" })),
    h("p", {}, "No account? ", h("a", { href: "#/register" }, "Register as a member")),
  ];
}

export function registerPage({ session }) {
  return [
    h("h1", {}, "Register"),
    h("div", { class: "card" }, form([
      field("Name", "name", { required: true, maxlength: 100, autocomplete: "name" }),
      field("Email", "email", { type: "email", required: true, autocomplete: "email" }),
      field("Password (at least 8 characters)", "password",
        { type: "password", required: true, minlength: 8, autocomplete: "new-password" }),
    ], "Create account", async (v) => {
      await api.post("/auth/register", v);
      await signIn(v.email, v.password, session);
    }, { layout: "stack" })),
    h("p", {}, h("a", { href: "#/login" }, "I already have an account")),
  ];
}
