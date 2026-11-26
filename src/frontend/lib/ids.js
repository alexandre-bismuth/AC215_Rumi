// A paper's id, checked before it goes into an API path. Ids come from the URL (/items/<id>) and
// from the browser (server actions' arguments), so anyone can send any text: "../profile" would
// reach another API route with the user's sign-in. Only an arXiv id passes, e.g. arxiv:2506.05176.
const ITEM_ID = /^arxiv:\d{4}\.\d{4,5}(v\d+)?$/;

// The id in `value` ("arxiv:2506.05176", or "arxiv%3A2506.05176" as a URL writes it), or null.
export function checkItemId(value) {
  try {
    const id = decodeURIComponent(value);
    return ITEM_ID.test(id) ? id : null;
  } catch {
    return null; // a broken encoding, such as "%E0%A4%A"
  }
}
