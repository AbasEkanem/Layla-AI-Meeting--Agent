/**
 * Authenticated localhost proxy for the run status snapshot (server.py GET /status).
 *
 * The console POLLS this after a live standup parks at the capture interrupt: the
 * start SSE has ended and the background poller is driving the run headlessly, so
 * there is no stream to read — the UI reads the thread's phase/results here instead.
 *
 * Same security model as the other operator proxies: enforce the session with
 * getUser(), attach the internal secret, read the thread from the `layla_thread`
 * cookie (the browser never sends it, and never reaches FastAPI directly).
 */

import type { NextRequest } from "next/server";
import { getUser } from "@/lib/dal";

const THREAD_COOKIE = "layla_thread";
const BACKEND_URL = process.env.LAYLA_BACKEND_URL ?? "http://127.0.0.1:8000";

export async function GET(request: NextRequest) {
  const user = await getUser();
  if (!user) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }

  const secret = process.env.LAYLA_INTERNAL_SECRET;
  if (!secret) {
    return Response.json({ error: "status service not configured" }, { status: 503 });
  }

  const threadId = request.cookies.get(THREAD_COOKIE)?.value;
  if (!threadId) {
    return Response.json({ error: "no active run" }, { status: 409 });
  }

  try {
    const upstream = await fetch(
      `${BACKEND_URL}/status?thread_id=${encodeURIComponent(threadId)}`,
      { headers: { "x-internal-secret": secret }, cache: "no-store" },
    );
    const data = await upstream.json().catch(() => ({}));
    return Response.json(data, { status: upstream.ok ? 200 : upstream.status });
  } catch {
    return Response.json({ error: "Couldn't reach the run service." }, { status: 502 });
  }
}
