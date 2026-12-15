import { useMemo, useState } from "react";
import { Check, MessageSquare, Pencil, Plus, Search, Trash2, X } from "lucide-react";
import type { Thread } from "../types";

interface Props {
  threads: Thread[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNewChat: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}

function groupLabel(iso: string): string {
  const time = new Date(iso).getTime();
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const daysAgo = (n: number) => today.getTime() - n * 86_400_000;
  if (time >= daysAgo(0)) return "Today";
  if (time >= daysAgo(1)) return "Yesterday";
  if (time >= daysAgo(7)) return "Previous 7 days";
  if (time >= daysAgo(30)) return "Previous 30 days";
  return "Older";
}

export function Sidebar({ threads, activeId, onSelect, onNewChat, onRename, onDelete }: Props) {
  const [query, setQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const result: { label: string; items: Thread[] }[] = [];
    for (const t of threads) {
      if (q && !t.title.toLowerCase().includes(q)) continue;
      const label = groupLabel(t.updated_at);
      const group = result.find((g) => g.label === label);
      if (group) group.items.push(t);
      else result.push({ label, items: [t] });
    }
    return result;
  }, [threads, query]);

  const startEdit = (t: Thread) => {
    setEditingId(t.id);
    setDraft(t.title);
  };

  const commitEdit = () => {
    if (editingId && draft.trim()) onRename(editingId, draft.trim());
    setEditingId(null);
  };

  return (
    <aside className="sidebar">
      <div className="sidebar-header">
        <h2>My Conversations</h2>
        <button className="btn btn-secondary btn-block" onClick={onNewChat}>
          <Plus size={16} /> New Chat
        </button>
        <label className="search">
          <Search size={14} />
          <input
            placeholder="Search chats"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
      </div>

      <nav className="thread-list">
        {groups.length === 0 && (
          <p className="muted small empty-list">
            {query ? "No chats match your search." : "No conversations yet."}
          </p>
        )}

        {groups.map((group) => (
          <section key={group.label}>
            <h3 className="group-label">{group.label}</h3>
            {group.items.map((t) =>
              editingId === t.id ? (
                <form
                  key={t.id}
                  className="thread-item editing"
                  onSubmit={(e) => {
                    e.preventDefault();
                    commitEdit();
                  }}
                >
                  <input
                    autoFocus
                    value={draft}
                    maxLength={60}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => e.key === "Escape" && setEditingId(null)}
                  />
                  <button type="submit" className="icon-btn" title="Save">
                    <Check size={14} />
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    title="Cancel"
                    onClick={() => setEditingId(null)}
                  >
                    <X size={14} />
                  </button>
                </form>
              ) : (
                <div
                  key={t.id}
                  className={`thread-item ${t.id === activeId ? "active" : ""}`}
                  onClick={() => onSelect(t.id)}
                  onDoubleClick={() => startEdit(t)}
                  title={t.title}
                >
                  <MessageSquare size={14} className="thread-icon" />
                  <span className="thread-title">{t.title}</span>
                  <span className="thread-actions" onClick={(e) => e.stopPropagation()}>
                    <button className="icon-btn" title="Rename" onClick={() => startEdit(t)}>
                      <Pencil size={13} />
                    </button>
                    <button
                      className="icon-btn danger"
                      title="Delete"
                      onClick={() => {
                        if (confirm(`Delete “${t.title}”? This cannot be undone.`)) onDelete(t.id);
                      }}
                    >
                      <Trash2 size={13} />
                    </button>
                  </span>
                </div>
              ),
            )}
          </section>
        ))}
      </nav>

      <footer className="sidebar-footer muted small">Powered by LangGraph</footer>
    </aside>
  );
}
