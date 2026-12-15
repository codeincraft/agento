import type { StreamEvent, Thread, ThreadDetail } from "./types";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.status === 204 ? (undefined as T) : res.json();
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    return typeof body.detail === "string" ? body.detail : res.statusText;
  } catch {
    return res.statusText || `Request failed (${res.status})`;
  }
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  listThreads: () => request<Thread[]>("/api/threads"),

  getThread: (id: string) => request<ThreadDetail>(`/api/threads/${id}/messages`),

  renameThread: (id: string, title: string) =>
    request<Thread>(`/api/threads/${id}`, json("PATCH", { title })),

  deleteThread: (id: string) => request<void>(`/api/threads/${id}`, { method: "DELETE" }),

  randomName: () => request<{ title: string }>("/api/random-name"),

  uploadPdf: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ filename: string }>("/api/upload", { method: "POST", body: form });
  },

  chat: (
    body: { message: string; thread_id?: string; title?: string },
    onEvent: (e: StreamEvent) => void,
  ) => streamSSE("/api/chat", body, onEvent),

  resume: (threadId: string, decision: "yes" | "no", onEvent: (e: StreamEvent) => void) =>
    streamSSE(`/api/threads/${threadId}/resume`, { decision }, onEvent),
};

/** POST a JSON body and read the Server-Sent Events reply. */
async function streamSSE(url: string, body: unknown, onEvent: (e: StreamEvent) => void) {
  const res = await fetch(url, json("POST", body));
  if (!res.ok || !res.body) throw new Error(await errorMessage(res));

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";

  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;

    let boundary: number;
    while ((boundary = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);

      let event = "message";
      const data: string[] = [];
      for (const line of raw.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) onEvent({ event, data: JSON.parse(data.join("\n")) } as StreamEvent);
    }
  }
}
