"use server";

import { redirect } from "next/navigation";
import { deleteSession } from "@/lib/session";

/** Clear the session cookie and return to the landing page. */
export async function logout() {
  await deleteSession();
  redirect("/");
}
