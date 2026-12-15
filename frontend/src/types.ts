export interface Thread {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export type ToolState = "running" | "done";

export interface ToolEvent {
  name: string;
  status: ToolState;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tools?: ToolEvent[];
  streaming?: boolean;
  awaitingApproval?: boolean;
  error?: string;
}

export interface PendingInterrupt {
  prompt: string;
}

export interface ThreadDetail {
  thread: Thread;
  messages: { role: "user" | "assistant"; content: string; tools?: string[] }[];
  pending_interrupt: PendingInterrupt | null;
}

export type StreamEvent =
  | { event: "thread"; data: Thread }
  | { event: "tool"; data: ToolEvent }
  | { event: "token"; data: { text: string } }
  | { event: "interrupt"; data: PendingInterrupt }
  | { event: "error"; data: { message: string } }
  | { event: "done"; data: Record<string, never> };
