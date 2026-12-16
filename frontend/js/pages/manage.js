// Add books, authors and categories. Copies are managed on each book's page.
import { api } from "../api.js";
import { field, form, h, loader, notify, pageHead } from "../ui.js";

async function authorId(name) {
  const page = await api.get("/authors", { q: name, page_size: 100 });
  const found = page.items.find((a) => a.name.toLowerCase() === name.toLowerCase());
  return (found ?? (await api.post("/authors", { name }))).id;
}

export function managePage() {
  const view = loader(async () => {
    const categories = await api.get("/categories");
    const addCategory = form([field("New category", "name", { required: true, maxlength: 80 })],
      "Add category", async (v) => {
        await api.post("/categories", v);
        await view.reload();
        notify("Category added.");
      });
    if (!categories.length) {
      return [h("p", {}, "Add a category first."), h("div", { class: "card" }, addCategory)];
    }

    const addBook = form([
      field("Title", "title", { required: true, maxlength: 300 }),
      field("Authors (separate with commas)", "authors", { required: true }),
      field("ISBN (10 or 13 digits)", "isbn", { required: true }),
      field("Category", "category_id", { options: categories.map((c) => [c.id, c.name]) }),
      field("Published year", "published_year", { type: "number", min: 1000, max: 2100 }),
      field("Description", "description", { multiline: true, maxlength: 5000 }),
    ], "Add book", async (v) => {
      const names = [...new Set(v.authors.split(",").map((n) => n.trim()).filter(Boolean))];
      if (!names.length) throw new Error("Enter at least one author.");
      const ids = [];
      for (const name of names) ids.push(await authorId(name));
      const book = await api.post("/books", {
        title: v.title,
        isbn: v.isbn,
        category_id: Number(v.category_id),
        author_ids: [...new Set(ids)],
        published_year: v.published_year ? Number(v.published_year) : null,
        description: v.description || null,
      });
      location.hash = `#/books/${book.id}`; // its page is where copies are added
    }, { layout: "stack" });

    return [h("h2", {}, "Add a book"), h("div", { class: "card" }, addBook),
      h("h2", {}, "Categories"),
      h("div", { class: "card" }, h("p", {}, categories.map((c) => c.name).join(", ")), addCategory)];
  });
  return [pageHead("Manage books", "Add titles and categories. Copies are added on each book's page."), view];
}
