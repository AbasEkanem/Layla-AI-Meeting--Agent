// Replace with a call to your real endpoint (e.g. POST /api/chat) that searches the meeting transcript.
export async function askLayla(question: string): Promise<string> {
  await new Promise((r) => setTimeout(r, 700));
  return `Connect askLayla() in lib/layla.ts to your transcript search. You asked: “${question}”`;
}
