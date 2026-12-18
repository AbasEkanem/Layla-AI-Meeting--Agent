import { verifySession } from "@/lib/dal";
import OperatorClient from "./OperatorClient";

/**
 * Server entry for /operator: resolves the signed-in Google account from the
 * session and hands the (non-sensitive) profile fields to the client workspace.
 */
export default async function OperatorPage() {
  const { user } = await verifySession();
  return (
    <OperatorClient
      user={{ name: user.name, email: user.email, picture: user.picture }}
    />
  );
}
