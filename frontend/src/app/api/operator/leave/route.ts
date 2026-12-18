/**
 * Authenticated localhost proxy for the manual "End call" (server.py POST /bot/leave).
 *
 * Mirrors the run/chat proxies' security model: enforces the operator session with
 * getUser() and attaches the internal shared secret so the browser never reaches
 * FastAPI directly. Reads the `layla_thread` cookie (minted by the run proxy on
 * start) to tell the backend WHICH thread's capture bot to pull out of the meeting.
 * Returns JSON (not SSE); the console keeps polling /status to see the run advance.
 */

import type { NextRequest } from "next/server";
import { getUser } from "@/lib/dal";

const THREAD_COOKIE = "layla_thread";
const BACKEND_URL = process.env.LAYLA_BACKEND_URL ?? "http://127.0.0.1:8000";

export async function POST(request: NextRequest) {
  const user = await getUser();
  if (!user) {
    return Response.json({ ok: false, error: "unauthorized" }, { status: 401 });
  }

  const secret = process.env.LAYLA_INTERNAL_SECRET;
  if (!secret) {
    return Response.json(
      { ok: false, error: "End-call service isn't configured (missing internal secret)." },
      { status: 503 },
    );
  }

  const threadId = request.cookies.get(THREAD_COOKIE)?.value;
  if (!threadId) {
    return Response.json({ ok: false, error: "no active run" }, { status: 409 });
  }

  try {
    const upstream = await fetch(`${BACKEND_URL}/bot/leave`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-internal-secret": secret },
      body: JSON.stringify({ thread_id: threadId }),
      cache: "no-store",
    });
    const data = await upstream.json().catch(() => ({}));
    return Response.json(data, { status: upstream.ok ? 200 : upstream.status });
  } catch {
    return Response.json({ ok: false, error: "Couldn't reach the run service." }, { status: 502 });
  }
}
