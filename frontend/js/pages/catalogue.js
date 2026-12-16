import { api } from "../api.js";
import { button, field, form, h, loader, notify, pagedList, state, table, tag } from "../ui.js";

export function cataloguePage() {
  let filters = {};
  const list = pagedList(
    (page) => api.get("/books", { ...filters, page }),
    (books, _reload, data) => h("div", {},
      data.search_mode === "fuzzy" && books.length > 0 &&
        state("No exact match. Showing similar titles and authors."),
      table([
        ["Title", (b) => h("a", { href: `#/books/${b.id}` }, b.title)],
        ["Authors", (b) => b.authors.map((a) => a.name).join(", ")],
        ["Category", (b) => b.category.name],
        ["Availability", (b) => tag(`${b.available_copies} of ${b.total_copies} available`,
          b.available_copies ? "good" : "bad")],
      ], books, filters.q ? "No books match your search." : "No books found.")));

  const filterBar = loader(async () => {
    const categories = await api.get("/categories");
    return form([
      field("Search title, author, ISBN or category", "q", { type: "search", maxlength: 100 }),
      field("Category", "category_id", { options: [["", "All"], ...categories.map((c) => [c.id, c.name])] }),
      field("Availability", "available", { options: [["", "Any"], ["true", "Available now"], ["false", "All out"]] }),
    ], "Search", async (values) => { filters = values; await list.first(); });
  });
  return [h("h1", {}, "Catalogue"), h("div", { class: "card" }, filterBar), list];
}

export function bookPage({ params, user }) {
  const id = Number(params[0]);
  const view = loader(async () => {
    const book = await api.get(`/books/${id}`);
    const details = h("div", { class: "card" },
      h("p", {}, `By ${book.authors.map((a) => a.name).join(", ")}`),
      h("p", {}, `${book.category.name} · ISBN ${book.isbn}${book.published_year ? ` · ${book.published_year}` : ""}`),
      book.description && h("p", {}, book.description),
      h("p", {}, tag(`${book.available_copies} of ${book.total_copies} available`,
        book.available_copies ? "good" : "bad")),
      book.available_copies
        ? h("p", {}, "Borrow it at the library desk.")
        : button("Reserve this book", async () => {
            const reservation = await api.post("/reservations", { book_id: id });
            notify(`Reserved. You are number ${reservation.queue_position ?? 1} in line.`);
          }));
    const parts = [h("h1", {}, book.title), details];
    if (user.role !== "member") parts.push(await staffSection(book, () => view.reload()));
    return parts;
  });
  return [h("p", {}, h("a", { href: "#/books" }, "← Catalogue")), view];
}

async function staffSection(book, reload) {
  const [copies, categories] = await Promise.all([
    api.get(`/books/${book.id}/copies`),
    api.get("/categories"),
  ]);
  const setStatus = (copy, status) => async () => {
    await api.patch(`/copies/${copy.id}`, { status });
    await reload();
  };
  const copyActions = (c) => {
    if (c.status === "available") {
      return button("Withdraw", setStatus(c, "withdrawn"),
        { kind: "danger", confirm: `Withdraw copy ${c.barcode}?` });
    }
    if (c.status === "withdrawn") return button("Restore", setStatus(c, "available"), { kind: "secondary" });
    return "";
  };
  const addCopy = form(
    [field("New copy barcode", "barcode", { required: true, minlength: 3, maxlength: 40 })],
    "Add copy", async (v) => {
      await api.post(`/books/${book.id}/copies`, v);
      await reload();
      notify("Copy added.");
    });
  const edit = form([
    field("Title", "title", { required: true, maxlength: 300, value: book.title }),
    field("ISBN", "isbn", { required: true, value: book.isbn }),
    field("Published year", "published_year", { type: "number", min: 1000, max: 2100, value: book.published_year ?? "" }),
    field("Category", "category_id", { value: book.category.id, options: categories.map((c) => [c.id, c.name]) }),
    field("Description", "description", { multiline: true, maxlength: 5000, value: book.description ?? "" }),
  ], "Save changes", async (v) => {
    await api.patch(`/books/${book.id}`, {
      title: v.title,
      isbn: v.isbn,
      description: v.description || null,
      published_year: v.published_year ? Number(v.published_year) : null,
      category_id: Number(v.category_id),
    });
    await reload();
    notify("Book saved.");
  }, { layout: "stack" });
  const remove = button("Delete book", async () => {
    await api.delete(`/books/${book.id}`);
    location.hash = "#/books";
  }, { kind: "danger", confirm: `Delete "${book.title}"? Only books with no history can be deleted.` });

  return h("div", {},
    h("h2", {}, "Copies"),
    table([
      ["Barcode", (c) => c.barcode],
      ["Status", (c) => tag(c.status.replace("_", " "), c.status === "available" ? "good" : "")],
      ["Actions", copyActions],
    ], copies, "No copies yet."),
    h("div", { class: "card" }, addCopy),
    h("h2", {}, "Edit book"),
    h("div", { class: "card" }, edit, h("p", {}, remove)));
}
