import { useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Bot, Check, ChevronDown, Copy, Loader2, PauseCircle, User, Wrench } from "lucide-react";
import type { ChatMessage, ToolEvent } from "../types";

const TOOL_LABELS: Record<string, string> = {
  web_search: "Web search",
  tavily_search: "Web search",
  calculator: "Calculator",
  get_stock_price: "Stock price",
  get_current_weather: "Weather",
  rag_tool: "PDF search",
  purchase_stock: "Stock purchase",
};

function ToolStatus({ tools, awaitingApproval }: { tools: ToolEvent[]; awaitingApproval?: boolean }) {
  const running = tools.find((t) => t.status === "running");
  const [open, setOpen] = useState(false);

  let icon = <Check size={15} className="ok" />;
  let label: ReactNode =
    tools.length > 1 ? (
      `Used ${tools.length} tools`
    ) : (
      <>
        Used <code>{tools[0].name}</code>
      </>
    );
  if (awaitingApproval) {
    icon = <PauseCircle size={15} className="warn" />;
    label = "Waiting for human approval";
  } else if (running) {
    icon = <Loader2 size={15} className="spin" />;
    label = (
      <>
        Using <code>{running.name}</code> …
      </>
    );
  }

  return (
    <div className={`status-box ${open || running ? "open" : ""}`}>
      <button className="status-head" onClick={() => setOpen((o) => !o)}>
        {icon}
        <span className="status-label">{label}</span>
        <ChevronDown size={15} className="chevron" />
      </button>
      {(open || running) && (
        <ul className="status-body">
          {tools.map((t) => (
            <li key={t.name}>
              {t.status === "running" ? <Loader2 size={13} className="spin" /> : <Wrench size={13} />}
              <code>{t.name}</code>
              <span className="muted">{TOOL_LABELS[t.name] ?? "Tool"}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Message({ message }: { message: ChatMessage }) {
  const [copied, setCopied] = useState(false);
  const isUser = message.role === "user";
  const thinking = message.streaming && !message.content && !message.tools?.length;

  const copy = async () => {
    await navigator.clipboard.writeText(message.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className={`message ${message.role}`}>
      <div className="avatar" aria-hidden>
        {isUser ? <User size={18} /> : <Bot size={18} />}
      </div>

      <div className="message-body">
        {!!message.tools?.length && (
          <ToolStatus tools={message.tools} awaitingApproval={message.awaitingApproval} />
        )}

        {thinking && (
          <div className="typing" aria-label="Thinking">
            <span />
            <span />
            <span />
          </div>
        )}

        {message.content &&
          (isUser ? (
            <p className="user-text">{message.content}</p>
          ) : (
            <div className={`markdown ${message.streaming ? "streaming" : ""}`}>
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                  a: (props) => <a {...props} target="_blank" rel="noreferrer" />,
                }}
              >
                {message.content}
              </ReactMarkdown>
            </div>
          ))}

        {message.error && <div className="alert alert-error">{message.error}</div>}

        {!isUser && message.content && !message.streaming && (
          <div className="message-actions">
            <button className="icon-btn" onClick={copy} title="Copy">
              {copied ? <Check size={14} /> : <Copy size={14} />}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
