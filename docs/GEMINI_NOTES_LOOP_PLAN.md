# Implementation Plan: Two-Loop Gemini Notes Trigger & Deterministic Workflow

## 1. Goal & Architectural Model

Shift Layla.AI so **Google Meet Gemini Notes ("Take notes for me")** is the primary trigger and authoritative transcript/document source for post-meeting actions (Jira, Gmail/Forms, Slack), organized as **two decoupled loops**:

1. **Loop 1 — Event-Triggering Loop (Infrastructure Poller)**
   - Runs as a background task inside the FastAPI lifespan (`server.py`), polling ended Google Calendar meetings and Google Drive/Docs using Layla's existing OAuth scopes (`calendar.readonly`, `drive`, `documents` in `subagent_config/_shared/google_auth.py`).
   - Detects when a meeting has ended **and** Gemini has finished preparing the meeting note & transcript (attachment/Drive presence + content/stability check).
   - Extracts the Gemini **Transcript** tab (falling back to the **Notes** tab when transcription is not separate), shapes `LaylaState`, deduplicates via LangGraph's `BaseStore`, and triggers Loop 2.
   - Optionally coordinates with `orchestration/capture_poller.py` when an Attendee.dev bot was dispatched to a live meeting: Attendee tracks meeting end and participant presence, while Loop 1 / capture resolution still prioritizes the finished Gemini Notes Doc & transcript.

2. **Loop 2 — Core Agent Loop (`LangGraph` `StateGraph` + standalone `deepagents`)**
   - Unchanged deterministic topology in `orchestration/graph.py`:
     `load_context -> capture -> ivy -> resolve -> milo -> dispatch -> (dex || vera) -> close`
   - Because `transcript.text` is already populated, `capture()` fast-paths directly to `ivy`.
   - **Ivy** receives Gemini's `existing_doc_url` and transcript, **skips creating a duplicate Google Doc**, and extracts `action_items` (`owner_claim`, `priority_signal`, `deadline_claim`, `source_segment_ids`).
   - **Step 2b (`resolve`)** maps untrusted `owner_claim` values strictly against the Calendar `roster`.
   - **Milo**, **Dex**, and **Vera** run unchanged against the verified owners and Gemini's `doc_url`.

---

## 2. Design Decisions (Locked)

| Decision | Choice | Rationale |
|---|---|---|
| Event detection | Calendar + Drive/Docs polling loop | Reuses existing `calendar.readonly`, `drive`, `documents` OAuth scopes; zero GCP Pub/Sub or public webhook setup. |
| Capture mode | Dual-mode (Gemini Notes primary; Attendee.dev kept for live presence & non-Meet/ad-hoc fallback) | Preserves `POST /run` (`meeting_url`) while making Gemini Notes the authoritative source of truth. |
| Ivy behavior | Reuse Gemini Notes Doc directly (extract action items only, no second Doc) — **with NO Drive/Docs tools, and `doc_url` set by code** (see §0) | Avoids duplicate meeting Docs while keeping `IvyResult` and all downstream contracts intact. |
| Trigger scope | Auto-trigger ended Calendar meetings with finalized Gemini Notes — **only when `GOOGLE_NOTES_AUTO_TRIGGER=true` (default `false`) and the event matches an allowlist**; every run still pauses at the operator approval step (see §0) | Autonomous capture/ticketing, but nothing is emailed or posted without per-item approval. |

---

## 0. Review amendments (2026-12-18) — these override anything below

The pipeline now has a **code-enforced operator approval step** before anything
leaves the building: Dex/Vera only compose, `prepare_outbox` re-reads every draft and
blocks unconfirmed destinations, `approval` interrupts for a per-item decision, and
`deliver` sends only approved items (see `orchestration/outbox.py`). This plan must
keep that guarantee and adds these fixes:

1. **Auto-trigger never sends.** Auto-triggered runs stop at the `approval` interrupt
   like every other run. Gate the poller behind `GOOGLE_NOTES_AUTO_TRIGGER` (default
   **false**) plus an event allowlist (e.g. a `#layla` tag in the event description or
   an allowed-calendars list). The console currently follows ONE thread (cookie), so
   auto-triggered runs need a "Pending approvals" view built on `GET /runs`
   (`phase == "awaiting_approval"`) before this ships.
2. **Ivy doc-reuse mode holds no Drive/Docs tools.** In Branch B Ivy only extracts
   action items from the (untrusted) transcript — compile a tool-less Ivy variant, so an
   injected transcript can never share/delete/edit someone else's doc. `apply_ivy`
   sets `doc_url = existing_doc_url` **in code**; never ask the model to echo it.
3. **Exact doc matching only.** Use the Gemini doc attached to the calendar event. The
   Drive fallback may accept a doc only on an exact event match (event id / exact title
   + time window with a single candidate); otherwise skip and log. Never "best guess" —
   the wrong notes would mean tickets and emails about the wrong meeting.
4. **Dedup by checkpoint, not by a flag.** Derive `thread_id` deterministically from
   `meeting_id`, then ask the checkpointer: thread finished → skip; thread exists but
   unfinished → leave it (it is parked at approval or will be resumed); no thread →
   start. `PROCESSED_MEETINGS_NS` becomes a cache of that answer, not the source of truth.
5. **Never widen sharing on a Gemini doc.** We don't own it. Report its sharing level
   (`inspect_doc_sharing`); the approval panel already warns when recipients may not
   be able to open the link.
6. **Fallback wording.** The bot-tracked fallback is the **Attendee** transcript
   (`fetch_transcript`), not Deepgram. Gemini Notes need a Workspace edition that
   includes "Take notes for me" — treat "never appears" as a quiet skip.
7. OAuth scopes already cover this (`calendar.readonly`, `drive`, `documents`) — no new consent.

---

## 3. Component-by-Component Changes

### Phase 1 — Calendar Ended-Meeting Query & Google Notes Extractor

#### 3.1 `capture/_calendar.py`
Add helper functions (keeping `poll_upcoming_meetings` intact):
- `poll_ended_meetings(calendars: list[str] | None = None, lookback_minutes: int | None = None) -> list[dict]`
  - Queries `service.events().list(calendarId=..., timeMin=now - lookback, timeMax=now, singleEvents=True, orderBy="startTime")`.
  - Filters out `status == "cancelled"`, all-day events lacking `dateTime`, events without a joinable Google Meet `conference_uri`, and events whose `end.dateTime` is still in the future (or within a short post-end buffer).
- `build_ended_meeting_metadata(event: dict, *, present_names: set[str] | None = None) -> dict`
  - Builds `MeetingMetadata` (`meeting_id = f"{cal_event_id}#{instance_start}"`, `calendar_event_id`, `title`, `date`, `started_at`, `ended_at`, `duration_minutes`, `organiser_email`, `conference_uri`, `attendees`).
  - When `present_names` is absent (no Attendee bot joined), marks invitees with `present: False` (or `None`-safe) without dropping real Calendar emails from `roster`.

#### 3.2 `capture/_google_notes.py` (new module)
Implement pure extraction + Google API lookup functions using `get_service("docs")` and `get_service("drive")` with `retry_media`:
- `find_gemini_notes_doc(event: dict) -> dict | None`
  1. **Primary lookup (Calendar attachments):** Inspect `event.get("attachments", [])` for items with `mimeType == "application/vnd.google-apps.document"` (extract `fileId` and `fileUrl`, preferring titles containing `"Notes by Gemini"` or `"Meeting notes"` / matching the event summary).
  2. **Fallback lookup (Drive):** If `attachments` is empty (or `conferenceData` didn't attach yet), query Drive `files().list(...)` for non-trashed `application/vnd.google-apps.document` files in the `"Meet Recordings"` folder (or matching event title) created/modified between `event.start - 15m` and `now`.
  3. Returns `{"file_id": str, "doc_url": str, "title": str, "modified_time": str, "sharing": DocSharing}` or `None`.
- `read_google_notes_tabs(doc_id: str) -> dict`
  - Calls `docs.documents().get(documentId=doc_id, includeTabsContent=True).execute()`.
  - Recursively walks `doc.get("tabs", [])` (with fallback to top-level `doc.get("body", {})` if `tabs` is empty).
  - Extracts plain text per tab by walking `paragraph.elements[].textRun.content` and `table` cells.
  - Identifies:
    - `transcript_tab_text`: tab whose title matches `"Transcript"` (case-insensitive), if non-empty.
    - `notes_tab_text`: tab whose title matches `"Notes"` / `"Meeting notes"` / first non-transcript tab.
- `parse_gemini_transcript(tabs_data: dict) -> dict`
  - Returns a `Transcript` dict matching `orchestration/state.py`:
    - `source`: `"google_notes"`
    - `confidence`: `1.0`
    - When `transcript_tab_text` is present: parses speaker-labeled utterances (e.g. timestamp + speaker header / `"Speaker Name: utterance"` blocks typical of Meet transcripts) into `segments` (`segment_id="seg-001"`, `speaker_label`, `text`) and builds normalized `text`.
    - When only `notes_tab_text` is present: splits meaningful sections/paragraphs into `segments` (`segment_id="seg-001"`, `speaker_label="Gemini Notes"`, `text`) so Ivy's `source_segment_ids` and `chat_tools.search_transcript` remain grounded and chunkable.
- `inspect_doc_sharing(file_id: str) -> DocSharing`
  - Reads Drive `permissions().list(fileId=file_id, fields="permissions(type,role)")` (best-effort; defaults to `"restricted"` if the operator is not an owner/editor with permission-read rights) to map to `"anyone_with_link" | "domain" | "restricted"`.

#### 3.3 `capture/__init__.py`
Export the new public helpers (`poll_ended_meetings`, `build_ended_meeting_metadata`, `find_gemini_notes_doc`, `read_google_notes_tabs`, `parse_gemini_transcript`, `inspect_doc_sharing`).

---

### Phase 2 — State, Contracts & Ivy Doc-Reuse Mode

#### 3.4 `orchestration/state.py`
- Update `Transcript.source`:
  ```python
  source: Literal["deepgram", "google_notes"]
  ```
- Add optional fields to `LaylaState` (keeping backwards compatibility):
  ```python
  existing_doc_url: str
  existing_doc_id: str
  ```

#### 3.5 `orchestration/payloads.py`
- Update `build_ivy_payload(state: State) -> dict`:
  - Keep `transcript` and `meeting_metadata` required and `_IVY_FORBIDDEN` strict (`roster`, `owner_resolved`, `owner_claim`, `ticket_summary`, `recipients`, `channels`, `project_key`).
  - If `state.get("existing_doc_url")` (or `state.get("doc_url")` when `transcript.get("source") == "google_notes"`) is present, include:
    - `"existing_doc_url": str(...)`
    - `"doc_sharing": state.get("doc_sharing", "restricted")`

#### 3.6 `orchestration/nodes.py`
- Update `apply_ivy(d: dict) -> dict` (or wrap via state fallback):
  - If `existing_doc_url` was present on state and Ivy returns a matching `doc_url`, store it cleanly in `doc_url` and `doc_sharing`.
  - Keep the hard error if `doc_url` is empty when no `existing_doc_url` existed.
- Update `capture(state, config)` resume path:
  - Allow the resume payload from `capture_poller.py` to optionally carry `{"transcript": ..., "doc_url": ..., "doc_sharing": ..., "present_names": ...}` (or plain `Transcript` dict for backwards compatibility) so a bot-tracked live meeting that switches to Gemini Notes can also pass `existing_doc_url` and reconciled `present` flags into `LaylaState` before routing to `ivy`.

#### 3.7 `subagent_config/ivy/prompt.md`
Update the mandatory rules at the top of `subagent_config/ivy/prompt.md`:
- **Branch A (`existing_doc_url` NOT in input):** Keep current behavior unchanged—call `create_google_doc` with `[DRAFT]` title and 6-section template, and return its `doc_url`.
- **Branch B (`existing_doc_url` IS in input):**
  1. **Do NOT call `create_google_doc`** (Gemini already generated the meeting notes Doc).
  2. Extract all action items (`item_id`, verb-first `task`, verbatim `owner_claim`, verbatim `priority_signal`, `deadline_claim`, `source_segment_ids`) from the provided transcript.
  3. Return `doc_url = existing_doc_url` and `doc_sharing` from the input in `IvyResult`.

---

### Phase 3 — Event-Triggering Poller & Attendee Coordination

#### 3.8 `orchestration/google_notes_poller.py` (new module)
Follows the exact structure of `orchestration/capture_poller.py` (`poll_once` + `run_poller` with `BaseStore` persistence):

- **Store namespaces:**
  - `PROCESSED_MEETINGS_NS = ("processed_meetings",)` — keyed by `meeting_id` (`{calendar_event_id}#{instance_start}`), storing `{"thread_id", "doc_id", "doc_url", "source", "processed_at"}`.
  - `STABILITY_TRACKER_NS = ("google_notes_pending",)` — keyed by `meeting_id`, storing `{"doc_id", "last_modified_time", "first_seen_at", "stable_ticks"}` to verify Gemini finished writing before triggering.
- **Readiness & stability algorithm (`poll_once(graph, store)`):**
  1. Fetch ended Calendar meetings via `poll_ended_meetings(lookback_minutes=...)`.
  2. For each meeting:
     - Compute `meeting_id = f"{cal_event_id}#{instance_start}"`.
     - Skip if `await store.aget(PROCESSED_MEETINGS_NS, meeting_id)` already exists.
     - Skip if `meeting_id` is currently active in `PENDING_CAPTURES_NS` (or matched by `meeting_url`), so the live-bot flow handles it without racing.
     - Call `find_gemini_notes_doc(event)`. If `None`, continue (Gemini may still be generating it).
     - Read tabs via `read_google_notes_tabs(doc["file_id"])`. If both `transcript_tab_text` and `notes_tab_text` are empty, continue.
     - **Stability check:** Compare `doc["modified_time"]` against `STABILITY_TRACKER_NS`. Only mark ready once `modified_time` has remained unchanged for at least `GOOGLE_NOTES_SETTLE_SECONDS` (e.g., `60s` or 2 consecutive ticks).
     - Build `transcript = parse_gemini_transcript(tabs_data)` and `doc_sharing = inspect_doc_sharing(doc["file_id"])`.
     - Build `meeting_metadata = build_ended_meeting_metadata(event)`, `roster = build_roster(meeting_metadata)`, `recipients = {"to": _recipients_from_attendees(...), "bcc": []}`, `channels = _standup_channels()`.
     - Generate deterministic `thread_id` (e.g. `f"gnotes-{hash_of_meeting_id}"`).
     - Mark `PROCESSED_MEETINGS_NS` (or mark `in_flight` -> `done`) before/around `await graph.ainvoke(initial_state, config={"configurable": {"thread_id": thread_id, "user_id": "operator"}})` and clean up `STABILITY_TRACKER_NS`.
- **Concurrency safety:** Guard `graph.ainvoke(...)` with an `asyncio.Semaphore` (e.g. max 2 concurrent pipeline runs) and isolate per-meeting exceptions so one bad meeting never stops the loop.

#### 3.9 `orchestration/capture_poller.py` (dual-mode handoff for bot-tracked meetings)
When a user manually starts a meeting with `POST /run` + `meeting_url` (Attendee bot dispatched):
- Once the Attendee bot reaches `_ENDED_STATES` or `_TRANSCRIPTION_COMPLETE`:
  - Check if the thread's `meeting_metadata.calendar_event_id` is set and has a Meet `conference_uri`.
  - If `GEMINI_NOTES_PREFERRED=true` (default `true`):
    - Check `find_gemini_notes_doc(event)` up to `GEMINI_NOTES_GRACE_SECONDS` (e.g., `300s` past bot end).
    - If Gemini Notes are ready & settled: resume `capture` with Gemini's `transcript`, `doc_url`, `doc_sharing`, and the Attendee bot's reconciled `participants` (for `present` flags), then record `meeting_id` in `PROCESSED_MEETINGS_NS` so the background Google Notes poller doesn't re-run it.
    - If the grace period expires (e.g. ad-hoc meeting without Gemini Notes enabled) or there is no `calendar_event_id`: fall back seamlessly to Attendee's `fetch_transcript(bot_id)` as today.

---

### Phase 4 — FastAPI Lifespan & Configuration Wiring

#### 3.10 `server.py`
- In `make_app() -> lifespan`:
  - Start `run_google_notes_poller(app.state.graph, store, interval_s=...)` when `GOOGLE_NOTES_AUTO_TRIGGER` is enabled (default `true`), and cancel/await it cleanly in `finally` alongside `poller_task`.
- In `POST /run`:
  - Keep `seed_state()` and `standup_state(meeting_url)` working as before.
  - Ensure `GET /runs`, `GET /status`, `GET /transcript`, and `POST /chat` require **no API changes**, because auto-triggered runs write standard `LaylaState` checkpoints to `app.state.checkpointer` with `user_id="operator"`.

#### 3.11 Environment Variables (`.env` / `README.md`)
Document new optional configuration keys with safe defaults:
- `GOOGLE_NOTES_AUTO_TRIGGER` (`false`) — enable/disable the background Gemini Notes event loop (see §0.1).
- `GOOGLE_NOTES_POLL_INTERVAL_S` (`60`) — polling cadence for ended meetings & Drive/Docs checks.
- `GOOGLE_NOTES_LOOKBACK_MINUTES` (`180`) — how far back to inspect ended Calendar events.
- `GOOGLE_NOTES_SETTLE_SECONDS` (`60`) — required `modifiedTime` quiet period before considering Gemini done.
- `GEMINI_NOTES_PREFERRED` (`true`) & `GEMINI_NOTES_GRACE_SECONDS` (`300`) — wait window for Gemini Notes on bot-tracked runs before falling back to the Attendee transcript.
- Existing `LAYLA_STANDUP_CHANNELS` and `JIRA_DEFAULT_PROJECT` continue to govern Slack targets and Jira routing for auto-triggered runs.

---

## 4. Edge Cases & Mitigations

1. **Duplicate execution across restarts or dual-mode:**
   - Mitigated by persisting `PROCESSED_MEETINGS_NS` in Postgres (`AsyncPostgresStore` in prod) before dispatching `dex`/`vera`/`milo`, and cross-checking `PENDING_CAPTURES_NS`.
2. **Gemini still writing the Doc when first seen:**
   - Mitigated by `STABILITY_TRACKER_NS` (`modifiedTime` settle check + non-empty body check).
3. **Transcript tab absent ("Take notes for me" enabled without separate transcription):**
   - `parse_gemini_transcript` gracefully falls back to the Notes tab and generates paragraph segments (`seg-001`, …) so Ivy's `source_segment_ids` constraint and `chat_tools.search_transcript` never break.
4. **Google Notes Doc owned by another organizer (read-only permissions):**
   - `inspect_doc_sharing` degrades to `"restricted"` on permission-read failure; Dex/Vera still include the `doc_url` without crashing.
5. **Untrusted content / prompt injection inside Gemini Transcript or Notes:**
   - Unchanged protection: `owner_claim` is stripped before Milo (`build_milo_payload`), `transcript` never crosses past Ivy, and `memory_manager.py` enforces the MEM-01 injection guard on all memory writes.

---

## 5. Verification & Test Plan

1. **New unit tests in `tests/test_google_notes.py`:**
   - `read_google_notes_tabs` & `parse_gemini_transcript` with:
     - Multi-tab Doc (`Notes` + `Transcript` tabs with speaker labels & timestamps) → verifies `Transcript` tab takes priority and `source == "google_notes"`.
     - Notes-only Doc (no `Transcript` tab) → verifies fallback segmentation.
     - Empty Doc → returns empty text so the poller holds.
   - `find_gemini_notes_doc`: Calendar attachment hit vs. Drive `"Meet Recordings"` fallback vs. not-ready `None`.
   - `poll_ended_meetings`: excludes upcoming, cancelled, and non-Meet events.
   - `google_notes_poller.poll_once`:
     - Holds on first tick until `modifiedTime` settles.
     - Triggers graph once and skips on subsequent ticks (`PROCESSED_MEETINGS_NS`).
     - Skips meetings currently in `PENDING_CAPTURES_NS`.
2. **Orchestration & payload contract tests (`tests/test_orchestration.py` / `tests/test_graph.py`):**
   - `build_ivy_payload` includes `existing_doc_url` when set while still asserting `_IVY_FORBIDDEN`.
   - Fake-agent end-to-end graph run seeded with `source="google_notes"` and `existing_doc_url`: verifies `capture -> ivy -> resolve -> milo -> dispatch -> dex || vera -> close` completes and preserves `doc_url`.
3. **Poller & server tests (`tests/test_capture_poller.py` / `tests/test_server.py`):**
   - Bot-tracked run prefers Gemini Notes when available within grace period, and falls back to Attendee transcript on grace expiry.
   - `GET /runs` and `GET /transcript` return auto-triggered Gemini Notes threads.
4. **Regression run:**
   - Run full `pytest` suite after implementation to verify all existing tests stay green.
