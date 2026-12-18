/**
 * Authenticated localhost proxy for the past-runs list (server.py GET /runs).
 *
 * Powers the operator console's transcript history: the sidebar menu lists real
 * past runs (read from the LangGraph checkpointer) instead of a hardcoded fixture.
 *
 * Same security model as the other operator proxies: enforce the session with
 * getUser(), attach the internal secret, so the browser never reaches FastAPI
 * directly. No thread cookie needed — this lists ALL runs.
 */

import { getUser } from "@/lib/dal";

const BACKEND_URL = process.env.LAYLA_BACKEND_URL ?? "http://127.0.0.1:8000";

export async function GET() {
  const user = await getUser();
  if (!user) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }

  const secret = process.env.LAYLA_INTERNAL_SECRET;
  if (!secret) {
    return Response.json({ error: "transcript service not configured" }, { status: 503 });
  }

  try {
    const upstream = await fetch(`${BACKEND_URL}/runs`, {
      headers: { "x-internal-secret": secret },
      cache: "no-store",
    });
    const data = await upstream.json().catch(() => ({}));
    return Response.json(data, { status: upstream.ok ? 200 : upstream.status });
  } catch {
    return Response.json({ error: "Couldn't reach the run service." }, { status: 502 });
  }
}
