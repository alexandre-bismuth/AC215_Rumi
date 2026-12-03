// An item's id, checked before it goes into an API path. Ids come from the URL (/items/<id>) and
// from the browser (server actions' arguments), so anyone can send any text: "../profile" would
// reach another API route with the user's sign-in. Only "<source>:<slug>" passes, the slug made of
// letters, digits, ".", "_" and "-", not starting with ".": arxiv:2506.05176, openai:new-models.
// At most 100 characters, as the API's votes take.
const ITEM_ID = /^[a-z]+:[\w-][\w.-]*$/;

// The id in `value` ("arxiv:2506.05176", or "arxiv%3A2506.05176" as a URL writes it), or null.
export function checkItemId(value) {
  try {
    const id = decodeURIComponent(value);
    return id.length <= 100 && ITEM_ID.test(id) ? id : null;
  } catch {
    return null; // a broken encoding, such as "%E0%A4%A"
  }
}

// An item's page in Rumi: /items/arxiv:2506.05176. The id is encoded, but its colon kept, so the
// address reads as before.
export function itemHref(id) {
  return `/items/${encodeURIComponent(id).replace("%3A", ":")}`;
}

// Any other id that goes into an API path, such as a source's number or a topic's slug: one plain
// path segment. Never "." or "..", which encodeURIComponent keeps and fetch reads as "this folder"
// or "the one above". The id as a string, or null.
const PATH_ID = /^[A-Za-z0-9][\w.-]*$/;

export function checkPathId(value) {
  const id = String(value ?? "");
  return PATH_ID.test(id) ? id : null;
}
