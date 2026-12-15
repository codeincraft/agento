import { CheckCircle2, ShieldAlert, XCircle } from "lucide-react";

interface Props {
  prompt: string;
  busy: boolean;
  onDecide: (decision: "yes" | "no") => void;
}

export function ApprovalCard({ prompt, busy, onDecide }: Props) {
  return (
    <div className="approval">
      <div className="alert alert-warning">
        <ShieldAlert size={18} />
        <div>
          <strong>Human approval required</strong>
          <p>{prompt}</p>
        </div>
      </div>
      <div className="approval-actions">
        <button className="btn btn-primary" disabled={busy} onClick={() => onDecide("yes")}>
          <CheckCircle2 size={16} /> Approve Purchase
        </button>
        <button className="btn btn-secondary" disabled={busy} onClick={() => onDecide("no")}>
          <XCircle size={16} /> Reject Purchase
        </button>
      </div>
    </div>
  );
}
