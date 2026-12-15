import { useCallback, useEffect, useRef, useState } from "react";
import {
  CloudSun,
  Calculator,
  Check,
  Dices,
  FileSearch,
  LineChart,
  PanelLeft,
  Pencil,
  ShoppingCart,
  X,
} from "lucide-react";
import { api } from "./api";
import { Sidebar } from "./components/Sidebar";
import { Message } from "./components/Message";
import { ApprovalCard } from "./components/ApprovalCard";
import { Composer, type Attachment } from "./components/Composer";
import type { ChatMessage, PendingInterrupt, StreamEvent, Thread } from "./types";

const SUGGESTIONS = [
  { icon: CloudSun, text: "What's the weather like in London right now?" },
  { icon: LineChart, text: "What is the current stock price of AAPL?" },
  { icon: ShoppingCart, text: "Buy 5 shares of TSLA for me." },
  { icon: Calculator, text: "What is sqrt(1764) * 3.5?" },
  { icon: FileSearch, text: "Summarize the PDF I uploaded." },
];

const uid = () => Math.random().toString(36).slice(2);

const threadFromHash = () => {
  const match = location.hash.match(/^#\/c\/(.+)$/);
  return match ? decodeURIComponent(match[1]) : null;
};

const setHash = (id: string | null) =>
  history.replaceState(null, "", id ? `#/c/${encodeURIComponent(id)}` : location.pathname);

export default function App() {
  const [threads, setThreads] = useState<Thread[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pending, setPending] = useState<PendingInterrupt | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [loadingThread, setLoadingThread] = useState(false);
  const [attachment, setAttachment] = useState<Attachment | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [editingTitle, setEditingTitle] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth > 860);
  const [toast, setToast] = useState<string | null>(null);

  // Bumped on every thread switch so late stream events from another chat are ignored.
  const viewRef = useRef(0);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(true);

  const activeThread = threads.find((t) => t.id === activeId) ?? null;

  const showToast = useCallback((text: string) => {
    setToast(text);
    setTimeout(() => setToast(null), 3500);
  }, []);

  const refreshThreads = useCallback(
    () => api.listThreads().then(setThreads).catch((e) => showToast(e.message)),
    [showToast],
  );

  // ----------------------------------------------------------- navigation

  const closeSidebarOnMobile = () => window.innerWidth <= 860 && setSidebarOpen(false);

  const newChat = useCallback(() => {
    viewRef.current++;
    setActiveId(null);
    setMessages([]);
    setPending(null);
    setStreaming(false);
    setDraftTitle("");
    setEditingTitle(null);
    setHash(null);
    closeSidebarOnMobile();
  }, []);

  const selectThread = useCallback(
    async (id: string) => {
      const view = ++viewRef.current;
      setActiveId(id);
      setHash(id);
      setMessages([]);
      setPending(null);
      setStreaming(false);
      setEditingTitle(null);
      setLoadingThread(true);
      stickToBottom.current = true;
      closeSidebarOnMobile();

      try {
        const detail = await api.getThread(id);
        if (view !== viewRef.current) return;
        setMessages(
          detail.messages.map((m) => ({
            id: uid(),
            role: m.role,
            content: m.content,
            tools: m.tools?.map((name) => ({ name, status: "done" as const })),
          })),
        );
        setPending(detail.pending_interrupt);
      } catch (e) {
        if (view !== viewRef.current) return;
        showToast((e as Error).message);
        newChat();
      } finally {
        if (view === viewRef.current) setLoadingThread(false);
      }
    },
    [newChat, showToast],
  );

  useEffect(() => {
    refreshThreads();
    const fromUrl = threadFromHash();
    if (fromUrl) selectThread(fromUrl);
  }, [refreshThreads, selectThread]);

  // ----------------------------------------------------------- streaming

  /** Run a streaming request into a fresh assistant bubble. */
  const runStream = async (
    start: (onEvent: (e: StreamEvent) => void) => Promise<void>,
    extraMessages: ChatMessage[] = [],
    continueId?: string,
  ) => {
    const view = viewRef.current;
    const assistantId = continueId ?? uid();
    const isCurrent = () => view === viewRef.current;

    const update = (fn: (m: ChatMessage) => ChatMessage) =>
      isCurrent() && setMessages((prev) => prev.map((m) => (m.id === assistantId ? fn(m) : m)));

    stickToBottom.current = true;
    setMessages((prev) =>
      continueId
        ? prev.map((m) =>
            m.id === continueId ? { ...m, streaming: true, awaitingApproval: false, error: undefined } : m,
          )
        : [
            ...prev,
            ...extraMessages,
            { id: assistantId, role: "assistant", content: "", streaming: true, tools: [] },
          ],
    );
    setStreaming(true);

    try {
      await start((e) => {
        switch (e.event) {
          case "thread":
            setThreads((prev) => [e.data, ...prev.filter((t) => t.id !== e.data.id)]);
            if (isCurrent()) {
              setActiveId(e.data.id);
              setHash(e.data.id);
            }
            break;
          case "tool":
            update((m) => {
              const tools = [...(m.tools ?? [])];
              const i = tools.findIndex((t) => t.name === e.data.name);
              if (i >= 0) tools[i] = e.data;
              else tools.push(e.data);
              return { ...m, tools };
            });
            break;
          case "token":
            update((m) => ({ ...m, content: m.content + e.data.text }));
            break;
          case "interrupt":
            update((m) => ({ ...m, awaitingApproval: true }));
            if (isCurrent()) setPending(e.data);
            break;
          case "error":
            update((m) => ({ ...m, error: e.data.message }));
            break;
        }
      });
    } catch (err) {
      update((m) => ({ ...m, error: (err as Error).message }));
    } finally {
      update((m) => ({
        ...m,
        streaming: false,
        tools: m.tools?.map((t) => ({ ...t, status: "done" as const })),
      }));
      if (isCurrent()) setStreaming(false);
      refreshThreads();
    }
  };

  const send = (text: string) => {
    const userMessage: ChatMessage = { id: uid(), role: "user", content: text };
    const isNew = activeId === null;
    runStream(
      (onEvent) =>
        api.chat(
          {
            message: text,
            thread_id: activeId ?? undefined,
            title: isNew ? draftTitle.trim() || undefined : undefined,
          },
          onEvent,
        ),
      [userMessage],
    );
    if (isNew) setDraftTitle("");
  };

  const decide = (decision: "yes" | "no") => {
    if (!activeId) return;
    const threadId = activeId;
    setPending(null);
    // Continue the assistant bubble that asked for approval, if it is on screen
    const waiting = [...messages].reverse().find((m) => m.role === "assistant");
    const continueId = waiting?.awaitingApproval || waiting?.content === "" ? waiting.id : undefined;
    setMessages((prev) => prev.map((m) => ({ ...m, awaitingApproval: false })));
    runStream((onEvent) => api.resume(threadId, decision, onEvent), [], continueId);
  };

  // ----------------------------------------------------------- threads

  const rename = async (id: string, title: string) => {
    try {
      const updated = await api.renameThread(id, title);
      setThreads((prev) => prev.map((t) => (t.id === id ? updated : t)));
    } catch (e) {
      showToast((e as Error).message);
    }
  };

  const remove = async (id: string) => {
    try {
      await api.deleteThread(id);
      setThreads((prev) => prev.filter((t) => t.id !== id));
      if (id === activeId) newChat();
    } catch (e) {
      showToast((e as Error).message);
    }
  };

  const suggestName = async () => {
    try {
      setDraftTitle((await api.randomName()).title);
    } catch (e) {
      showToast((e as Error).message);
    }
  };

  const attach = async (file: File) => {
    setAttachment({ name: file.name, status: "uploading" });
    try {
      await api.uploadPdf(file);
      setAttachment({ name: file.name, status: "ready" });
    } catch (e) {
      setAttachment({ name: file.name, status: "error", error: (e as Error).message });
    }
  };

  // ----------------------------------------------------------- scrolling

  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [messages, pending]);

  const onScroll = () => {
    const el = scrollRef.current;
    if (el) stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  // ----------------------------------------------------------- render

  return (
    <div className={`app ${sidebarOpen ? "sidebar-open" : ""}`}>
      <Sidebar
        threads={threads}
        activeId={activeId}
        onSelect={selectThread}
        onNewChat={newChat}
        onRename={rename}
        onDelete={remove}
      />
      <div className="backdrop" onClick={() => setSidebarOpen(false)} />

      <main className="main">
        <header className="topbar">
          <button
            className="icon-btn"
            title={sidebarOpen ? "Hide sidebar" : "Show sidebar"}
            onClick={() => setSidebarOpen((o) => !o)}
          >
            <PanelLeft size={18} />
          </button>

          {activeThread ? (
            editingTitle !== null ? (
              <form
                className="title-edit"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (editingTitle.trim()) rename(activeThread.id, editingTitle.trim());
                  setEditingTitle(null);
                }}
              >
                <input
                  autoFocus
                  value={editingTitle}
                  maxLength={60}
                  onChange={(e) => setEditingTitle(e.target.value)}
                  onKeyDown={(e) => e.key === "Escape" && setEditingTitle(null)}
                />
                <button className="icon-btn" type="submit" title="Save">
                  <Check size={15} />
                </button>
                <button className="icon-btn" type="button" title="Cancel" onClick={() => setEditingTitle(null)}>
                  <X size={15} />
                </button>
              </form>
            ) : (
              <button
                className="thread-name"
                title="Rename this chat"
                onClick={() => setEditingTitle(activeThread.title)}
              >
                <span>{activeThread.title}</span>
                <Pencil size={13} />
              </button>
            )
          ) : activeId === null ? (
            <div className="title-edit draft">
              <input
                placeholder="Name this chat (optional)"
                value={draftTitle}
                maxLength={60}
                onChange={(e) => setDraftTitle(e.target.value)}
              />
              <button className="icon-btn" title="Suggest a random name" onClick={suggestName}>
                <Dices size={16} />
              </button>
            </div>
          ) : null}
        </header>

        <div className="scroll" ref={scrollRef} onScroll={onScroll}>
          <div className="content">
            <h1 className="page-title">Agentic Chatbot with LangGraph</h1>

            {messages.length === 0 && !loadingThread && (
              <div className="welcome">
                <p className="muted">
                  Ask anything. I can search the web, check the weather and stock prices, do
                  maths, read your PDFs, and buy stocks once you approve the purchase.
                </p>
                <div className="suggestions">
                  {SUGGESTIONS.map(({ icon: Icon, text }) => (
                    <button key={text} className="suggestion" onClick={() => send(text)}>
                      <Icon size={16} />
                      <span>{text}</span>
                    </button>
                  ))}
                </div>
                {!activeId && (
                  <p className="muted small">
                    If you don't name the chat, it takes its name from your first message.
                  </p>
                )}
              </div>
            )}

            {loadingThread && (
              <div className="skeleton">
                <div />
                <div />
                <div />
              </div>
            )}

            {messages.map((m) => (
              <Message key={m.id} message={m} />
            ))}

            {pending && activeId && (
              <ApprovalCard prompt={pending.prompt} busy={streaming} onDecide={decide} />
            )}
          </div>
        </div>

        <div className="bottom">
          <Composer
            disabled={!!pending || loadingThread}
            disabledReason={pending ? "Approve or reject the pending action first" : "Loading…"}
            busy={streaming}
            attachment={attachment}
            onAttach={attach}
            onClearAttachment={() => setAttachment(null)}
            onSend={send}
            focusKey={activeId ?? "new"}
          />
        </div>
      </main>

      {toast && (
        <div className="toast" role="status">
          {toast}
        </div>
      )}
    </div>
  );
}
