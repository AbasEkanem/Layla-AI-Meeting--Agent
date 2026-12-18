/**
 * Authenticated localhost proxy for ONE run's transcript (server.py GET /transcript).
 *
 * The transcript panel fetches a specific run's diarized transcript by thread id —
 * explicit, so past runs are viewable regardless of the current `layla_thread`
 * cookie. The live run is addressed by passing the cookie's thread id from the client.
 *
 * Same security model as the other operator proxies: enforce the session with
 * getUser() and attach the internal secret.
 */

import type { NextRequest } from "next/server";
import { getUser } from "@/lib/dal";

const BACKEND_URL = process.env.LAYLA_BACKEND_URL ?? "http://127.0.0.1:8000";

export async function GET(request: NextRequest) {
  const user = await getUser();
  if (!user) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }

  const secret = process.env.LAYLA_INTERNAL_SECRET;
  if (!secret) {
    return Response.json({ error: "transcript service not configured" }, { status: 503 });
  }

  const threadId = request.nextUrl.searchParams.get("thread_id");
  if (!threadId) {
    return Response.json({ error: "thread_id required" }, { status: 400 });
  }

  try {
    const upstream = await fetch(
      `${BACKEND_URL}/transcript?thread_id=${encodeURIComponent(threadId)}`,
      { headers: { "x-internal-secret": secret }, cache: "no-store" },
    );
    const data = await upstream.json().catch(() => ({}));
    return Response.json(data, { status: upstream.ok ? 200 : upstream.status });
  } catch {
    return Response.json({ error: "Couldn't reach the run service." }, { status: 502 });
  }
}
