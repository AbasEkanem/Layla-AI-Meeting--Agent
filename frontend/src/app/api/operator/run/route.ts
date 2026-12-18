/**
 * Authenticated localhost proxy to the FastAPI serving layer (server.py).
 *
 * Forwards the operator's start request to the Python graph and pipes the graph's
 * own Server-Sent-Events back to the browser unchanged — the same `RunEvent` frames
 * Console.tsx parses. Two phases:
 *   - start:  mints a new thread and streams until the run PAUSES for approval
 *             (Dex/Vera have only composed — nothing has been sent);
 *   - resume: carries the operator's per-item decision ({approved: [ids]}) for the
 *             thread in the cookie; the backend sends ONLY those items.
 *
 * Security model — the FastAPI server has NO user auth of its own; it trusts an
 * internal shared-secret header and binds to localhost. This route is its only
 * caller: it enforces the operator session with getUser() and attaches the
 * secret, so the browser never reaches FastAPI directly.
 *
 * Thread — the backend keys a run on `thread_id`; we mint it here, stash it in an
 * HttpOnly cookie, and it is read back by the chat/status/leave/transcript proxies
 * to address the same run.
 */

import { randomUUID } from "node:crypto";
import type { NextRequest } from "next/server";
import { getUser } from "@/lib/dal";

const THREAD_COOKIE = "layla_thread";
const BACKEND_URL = process.env.LAYLA_BACKEND_URL ?? "http://127.0.0.1:8000";

const SSE_HEADERS: Record<string, string> = {
  "Content-Type": "text/event-stream; charset=utf-8",
  "Cache-Control": "no-cache, no-transform",
  Connection: "keep-alive",
};

/**
 * A one-frame SSE stream carrying a single `error` RunEvent the client renders.
 * Returned with 200 so Console.tsx reads the body (a non-2xx status makes it
 * show only a generic message instead of this specific one).
 */
function sseError(message: string): Response {
  const frame = `data: ${JSON.stringify({ type: "error", message })}\n\n`;
  return new Response(frame, { headers: SSE_HEADERS });
}

export async function POST(request: NextRequest) {
  // Defense in depth: the operator page is gated, but the API is too.
  const user = await getUser();
  if (!user) {
    return new Response("Unauthorized", { status: 401 });
  }

  const secret = process.env.LAYLA_INTERNAL_SECRET;
  if (!secret) {
    return sseError("Run service isn't configured (missing internal secret).");
  }

  const body = (await request.json().catch(() => ({}))) as {
    phase?: "start" | "resume";
    // A pasted Google Meet link. Present only on `start`; forwarded so the
    // backend joins a real meeting instead of seeding the demo fixture.
    meeting_url?: string;
    // Present only on `resume`: the item ids the operator approved.
    decision?: { approved?: unknown };
  };

  let threadId: string;
  let setCookie: string | null = null;
  let upstreamBody: string;
  if (body.phase === "resume") {
    // Resume the SAME run the operator is looking at (thread from the cookie).
    const existing = request.cookies.get(THREAD_COOKIE)?.value;
    if (!existing) {
      return sseError("No run is waiting for approval.");
    }
    const approved = body.decision?.approved;
    if (!Array.isArray(approved) || !approved.every((x) => typeof x === "string")) {
      return sseError("Invalid approval decision.");
    }
    threadId = existing;
    upstreamBody = JSON.stringify({
      phase: "resume",
      thread_id: threadId,
      decision: { approved },
    });
  } else {
    // Every run starts a new thread; mint its id and carry it in an HttpOnly cookie
    // so the chat/status/leave/transcript proxies can address the same run.
    threadId = randomUUID();
    const secure = process.env.NODE_ENV === "production" ? " Secure;" : "";
    setCookie = `${THREAD_COOKIE}=${threadId}; Path=/; HttpOnly; SameSite=Lax;${secure}`;
    upstreamBody = JSON.stringify({
      phase: "start",
      thread_id: threadId,
      // Forward the Meet link when given so the backend joins a real meeting.
      ...(body.meeting_url ? { meeting_url: String(body.meeting_url).trim() } : {}),
    });
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}/run`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        "x-internal-secret": secret,
      },
      body: upstreamBody,
      cache: "no-store", // never cache a streaming POST
    });
  } catch {
    return sseError("Couldn't reach the run service.");
  }

  if (!upstream.ok || !upstream.body) {
    const detail =
      upstream.status === 401 || upstream.status === 503
        ? "Run service rejected the request (auth or config)."
        : upstream.status === 409
          ? "This run is no longer waiting for approval."
          : `Run service error (${upstream.status}).`;
    return sseError(detail);
  }

  const headers = new Headers(SSE_HEADERS);
  if (setCookie) headers.append("Set-Cookie", setCookie);

  // Pipe the graph's SSE straight through — same frames the client already reads.
  return new Response(upstream.body, { headers });
}
