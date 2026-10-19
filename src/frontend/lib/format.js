// Small text helpers shared by the pages.

// "A. Cohan, S. Feldman, I. Beltagy, et al.": the first three authors, then "et al.".
export function shortAuthors(authors) {
  const first = authors.slice(0, 3).join(", ");
  return authors.length > 3 ? `${first}, et al.` : first;
}
