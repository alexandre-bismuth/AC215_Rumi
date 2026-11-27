// Small text helpers shared by the pages.

// "A. Cohan, S. Feldman, I. Beltagy, et al.": the first three authors, then "et al.".
export function shortAuthors(authors) {
  const first = authors.slice(0, 3).join(", ");
  return authors.length > 3 ? `${first}, et al.` : first;
}

// "$9.42": an amount in dollars (the Gemini credit), to the cent.
export const dollars = (amount) => `$${Number(amount ?? 0).toFixed(2)}`;
