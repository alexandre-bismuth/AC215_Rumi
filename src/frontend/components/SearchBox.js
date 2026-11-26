// The top bar's search: a plain form that opens /search?q=…, so it works before any script loads.
// On phones it becomes an icon link to the search page.
import Link from "next/link";
import { Icon } from "@/components/ui";

export default function SearchBox() {
  return (
    <>
      <form role="search" action="/search" className="hidden h-10 min-w-0 flex-1 items-center gap-2 rounded-md border border-edge bg-raised px-3 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-blue md:flex md:max-w-80">
        <Icon name="search" className="shrink-0 text-grey" />
        <label htmlFor="top-search" className="sr-only">Search papers, topics and authors</label>
        <input
          id="top-search"
          name="q"
          type="search"
          placeholder="Search papers, topics, authors"
          className="min-w-0 flex-1 bg-transparent text-body text-ink placeholder:text-grey focus:outline-none"
        />
      </form>
      <Link href="/search" aria-label="Search" className="grid size-10 place-items-center rounded-md text-grey hover:text-ink md:hidden">
        <Icon name="search" size={18} />
      </Link>
    </>
  );
}
