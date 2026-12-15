import { useEffect, useRef, useState } from "react";
import { ArrowUp, FileText, Loader2, Paperclip, X } from "lucide-react";

export interface Attachment {
  name: string;
  status: "uploading" | "ready" | "error";
  error?: string;
}

interface Props {
  disabled: boolean;
  disabledReason?: string;
  busy: boolean;
  attachment: Attachment | null;
  onAttach: (file: File) => void;
  onClearAttachment: () => void;
  onSend: (text: string) => void;
  focusKey: string;
}

export function Composer(props: Props) {
  const { disabled, disabledReason, busy, attachment, onAttach, onClearAttachment, onSend, focusKey } =
    props;
  const [text, setText] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!disabled) textareaRef.current?.focus();
  }, [focusKey, disabled]);

  // Grow with the content, up to a limit
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [text]);

  const canSend = !disabled && !busy && text.trim().length > 0 && attachment?.status !== "uploading";

  const submit = () => {
    if (!canSend) return;
    onSend(text.trim());
    setText("");
  };

  return (
    <div className="composer-wrap">
      {attachment && (
        <div className={`attachment ${attachment.status}`}>
          {attachment.status === "uploading" ? (
            <Loader2 size={14} className="spin" />
          ) : (
            <FileText size={14} />
          )}
          <span className="attachment-name">{attachment.name}</span>
          <span className="muted small">
            {attachment.status === "uploading" && "Processing…"}
            {attachment.status === "ready" && "Ready — ask about it"}
            {attachment.status === "error" && (attachment.error ?? "Upload failed")}
          </span>
          {attachment.status !== "uploading" && (
            <button className="icon-btn" onClick={onClearAttachment} title="Dismiss">
              <X size={13} />
            </button>
          )}
        </div>
      )}

      <form
        className={`composer ${disabled ? "disabled" : ""}`}
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <button
          type="button"
          className="icon-btn attach"
          title="Attach a PDF"
          disabled={disabled || attachment?.status === "uploading"}
          onClick={() => fileRef.current?.click()}
        >
          <Paperclip size={18} />
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="application/pdf,.pdf"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onAttach(file);
            e.target.value = "";
          }}
        />

        <textarea
          ref={textareaRef}
          rows={1}
          value={text}
          disabled={disabled}
          placeholder={disabled ? disabledReason : "Type here"}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />

        <button type="submit" className="send" disabled={!canSend} title="Send">
          {busy ? <Loader2 size={18} className="spin" /> : <ArrowUp size={18} />}
        </button>
      </form>
      <p className="hint muted small">Enter to send · Shift + Enter for a new line · PDFs only</p>
    </div>
  );
}
