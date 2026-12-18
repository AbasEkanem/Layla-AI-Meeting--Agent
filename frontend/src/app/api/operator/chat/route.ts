/**
 * Authenticated localhost proxy for "chat with the meeting" (server.py POST /chat).
 *
 * Mirrors the run proxy (api/operator/run/route.ts) but only READS the thread —
 * it never mints one. It forwards the operator's question (+ prior turns) to the
 * Python graph's grounded-chat endpoint and pipes the token SSE back unchanged
 * (the same `ChatEvent` frames MeetingChat.tsx parses).
 *
 * Security model — the FastAPI server has NO user auth of its own; it trusts an
 * internal shared-secret header and binds to localhost. This route is its only
 * caller: it enforces the operator session with getUser() and attaches the
 * secret, so the browser never reaches FastAPI directly.
 *
 * Thread — the `layla_thread` cookie is minted by the run proxy on a run's start.
 * Chat only reads it: with a thread the backend grounds on that thread's live
 * transcript, without one it falls back to the seed fixture. No Set-Cookie here.
 */

import type { NextRequest } from "next/server";
import { getUser } from "@/lib/dal";
import type { ChatMessage } from "@/lib/types";

const THREAD_COOKIE = "layla_thread";
const BACKEND_URL = process.env.LAYLA_BACKEND_URL ?? "http://127.0.0.1:8000";

const SSE_HEADERS: Record<string, string> = {
  "Content-Type": "text/event-stream; charset=utf-8",
  "Cache-Control": "no-cache, no-transform",
  Connection: "keep-alive",
};

/**
 * A one-frame SSE stream carrying a single `error` ChatEvent the client renders.
 * Returned with 200 so MeetingChat reads the body (a non-2xx status makes it show
 * only a generic message instead of this specific one).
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
    return sseError("Chat service isn't configured (missing internal secret).");
  }

  const body = (await request.json().catch(() => ({}))) as {
    message?: string;
    history?: ChatMessage[];
  };
  const message = (body.message ?? "").trim();
  if (!message) {
    return sseError("Ask a question about the meeting to get started.");
  }

  // thread_id is optional: read the run cookie if present, else ground on the
  // seed fixture. Never minted here.
  const threadId = request.cookies.get(THREAD_COOKIE)?.value ?? null;

  const upstreamBody = JSON.stringify({
    thread_id: threadId,
    message,
    history: Array.isArray(body.history) ? body.history : [],
  });

  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}/chat`, {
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
    return sseError("Couldn't reach the chat service.");
  }

  if (!upstream.ok || !upstream.body) {
    const detail =
      upstream.status === 401 || upstream.status === 503
        ? "Chat service rejected the request (auth or config)."
        : `Chat service error (${upstream.status}).`;
    return sseError(detail);
  }

  // Pipe the model's token SSE straight through — same frames the client reads.
  return new Response(upstream.body, { headers: new Headers(SSE_HEADERS) });
}
