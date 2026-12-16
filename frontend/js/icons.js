// Small line icons for the menu, built as SVG elements (no HTML strings).
const PATHS = {
  books: "M4 19V5a2 2 0 0 1 2-2h13v15H6a2 2 0 0 0-2 2Zm0 0a2 2 0 0 0 2 2h13",
  "my-loans": "M6 3h12v18l-6-4-6 4z",
  "my-fines": "M3 7h18v10H3zM12 9.500a2.5 2.5 0 1 0 0 5 2.5 2.500 0 0 0 0-5",
  "my-reservations": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18m0 4v5l3 2",
  desk: "M4 10h16M6 10v10m12-10v10M3 6h18v4H3z",
  manage: "M12 5v14M5 12h14",
  analytics: "M4 20V11m6 9V4m6 16v-7m-13 7h18",
  users: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8m-7 10c0-4 3-6 7-6s7 2 7 6m0-17a4 4 0 0 1 0 7m3 10c0-3-1-5-3-6",
  audit: "M7 3h10l3 3v15H4V3zm1 7h8m-8 4h8m-8 4h5",
};

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", PATHS[name] ?? "");
  svg.append(path);
  return svg;
}
