// Small text helpers shared by the pages.

// "A. Cohan, S. Feldman, I. Beltagy, et al.": the first three authors, then "et al.".
export function shortAuthors(authors) {
  const first = authors.slice(0, 3).join(", ");
  return authors.length > 3 ? `${first}, et al.` : first;
}

// What an item is, in running text: "paper" or "announcement" (the API's kind).
export const noun = (item) => item?.kind ?? "paper";

// "Paper", "Announcement".
export const capitalized = (word) => word[0].toUpperCase() + word.slice(1);

// "$9.42": an amount in dollars (the Gemini credit), to the cent.
export const dollars = (amount) => `$${Number(amount ?? 0).toFixed(2)}`;
