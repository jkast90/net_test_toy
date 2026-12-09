import type { ReactNode } from "react";
import type { Health } from "../types";

export function Panel({
  title,
  actions,
  note,
  children,
}: {
  title?: string;
  actions?: ReactNode;
  note?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="panel">
      {(title || actions) && (
        <header className="panel-head">
          {title && <h2 className="panel-title">{title}</h2>}
          <div className="spacer" />
          {actions}
        </header>
      )}
      {note && <div className="panel-note">{note}</div>}
      <div className="panel-body">{children}</div>
    </section>
  );
}

export function StatusPill({ health, label }: { health: Health; label?: string }) {
  return (
    <span className={`pill pill-${health}`}>
      <span className={`dot dot-${health}`} />
      {label ?? health}
    </span>
  );
}

export function Tile({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: Health }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value tabular" style={tone ? { color: `var(--${tone})` } : undefined}>
        {value}
      </div>
      {sub && <div className="tile-sub">{sub}</div>}
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
    </label>
  );
}

export function Banner({ kind, children }: { kind: "error" | "warning"; children: ReactNode }) {
  return <div className={`banner banner-${kind}`}>{children}</div>;
}

export function Spinner() {
  return <span className="spin" aria-label="running" />;
}
