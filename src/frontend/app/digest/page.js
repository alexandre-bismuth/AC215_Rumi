// URL: /digest, the old address of the day's papers: they are now the front page, at /.
import { redirect } from "next/navigation";

export default function DigestPage() {
  redirect("/");
}
