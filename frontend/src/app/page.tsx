import { redirect } from "next/navigation";
import { getUser } from "@/lib/dal";

// Sign-in is the front door — there is no marketing landing page. `/` only
// routes: a signed-in operator goes to the console, everyone else to sign-in.
export default async function Home() {
  const user = await getUser();
  redirect(user ? "/operator" : "/signin");
}
