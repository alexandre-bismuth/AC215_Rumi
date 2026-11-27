// "Account", above a page that belongs to the account page.
import Link from "next/link";

export default function BackLink({ href = "/account", children = "Account" }) {
  return (
    <Link href={href} className="self-start text-body text-grey underline-offset-4 hover:text-ink hover:underline">
      {children}
    </Link>
  );
}
