import { useEffect, useRef, useState } from "react";
import type { Endpoint } from "../types";

/** Where the menu was opened, and on what. */
export interface ContextTarget {
  endpoint: Endpoint;
  x: number;
  y: number;
  /** 'link' when opened on the veth, 'device' on the rxe box or container. */
  on: "link" | "device";
}

interface Props {
  target: ContextTarget;
  busy: boolean;
  onImpair: (endpoint: string, kind: "loss" | "delay" | "rate" | "clear", value?: number, jitter?: number) => void;
  onBenchFrom: (endpoint: string) => void;
  onClose: () => void;
}

/**
 * Right-click menu for a device or its link.
 *
 * Impairment belongs on the link rather than in a form somewhere else: the
 * veth is the thing netem is attached to, so pointing at it and choosing a
 * value is the shortest path from "what if this link were bad" to seeing
 * the answer.
 */
export function ContextMenu({ target, busy, onImpair, onBenchFrom, onClose }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [custom, setCustom] = useState<"loss" | "delay" | null>(null);
  const [value, setValue] = useState(2);
  const [jitter, setJitter] = useState(0);
  const { endpoint: ep } = target;

  // Dismiss on outside click, scroll, or Escape — the usual contract for a
  // menu that floats above everything.
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onClose, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onClose, true);
    };
  }, [onClose]);

  // Keep the menu on screen when opened near an edge.
  const [pos, setPos] = useState({ left: target.x, top: target.y });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    setPos({
      left: Math.min(target.x, window.innerWidth - r.width - 8),
      top: Math.min(target.y, window.innerHeight - r.height - 8),
    });
  }, [target.x, target.y]);

  const apply = (kind: "loss" | "delay" | "rate" | "clear", v?: number, j?: number) => {
    onImpair(ep.name, kind, v, j);
    onClose();
  };

  return (
    <div ref={ref} className="ctx-menu" style={{ left: pos.left, top: pos.top }} role="menu">
      <div className="ctx-title">
        {target.on === "link" ? ep.veth : ep.name}
        {ep.impairment && (
          <>
            {" "}
            · <span style={{ color: "var(--degraded)" }}>impaired</span>
          </>
        )}
      </div>

      <button className="ctx-item" role="menuitem" disabled={busy} onClick={() => apply("loss", 1)}>
        <span>Packet loss</span>
        <span className="ctx-note">1%</span>
      </button>
      <button className="ctx-item" role="menuitem" disabled={busy} onClick={() => apply("loss", 5)}>
        <span>Packet loss</span>
        <span className="ctx-note">5%</span>
      </button>
      <button
        className="ctx-item"
        role="menuitem"
        disabled={busy}
        onClick={() => {
          setCustom(custom === "loss" ? null : "loss");
          setValue(2);
        }}
      >
        <span>Packet loss…</span>
        <span className="ctx-note">custom</span>
      </button>
      {custom === "loss" && (
        <div className="ctx-form">
          <label htmlFor="ctx-loss">%</label>
          <input
            id="ctx-loss"
            className="input"
            type="number"
            min={0}
            max={100}
            step={0.1}
            value={value}
            autoFocus
            onChange={(e) => setValue(Number(e.target.value))}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply("loss", value);
            }}
          />
          <button className="btn btn-primary" disabled={busy} onClick={() => apply("loss", value)}>
            Apply
          </button>
        </div>
      )}

      <div className="ctx-sep" />

      <button className="ctx-item" role="menuitem" disabled={busy} onClick={() => apply("delay", 10, 0)}>
        <span>Latency</span>
        <span className="ctx-note">10ms</span>
      </button>
      <button className="ctx-item" role="menuitem" disabled={busy} onClick={() => apply("delay", 50, 10)}>
        <span>Latency + jitter</span>
        <span className="ctx-note">50ms ± 10</span>
      </button>
      <button
        className="ctx-item"
        role="menuitem"
        disabled={busy}
        onClick={() => {
          setCustom(custom === "delay" ? null : "delay");
          setValue(25);
          setJitter(5);
        }}
      >
        <span>Latency…</span>
        <span className="ctx-note">custom</span>
      </button>
      {custom === "delay" && (
        <div className="ctx-form">
          <label htmlFor="ctx-delay">ms</label>
          <input
            id="ctx-delay"
            className="input"
            type="number"
            min={0}
            value={value}
            autoFocus
            style={{ width: 60 }}
            onChange={(e) => setValue(Number(e.target.value))}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply("delay", value, jitter);
            }}
          />
          <label htmlFor="ctx-jitter">±</label>
          <input
            id="ctx-jitter"
            className="input"
            type="number"
            min={0}
            value={jitter}
            style={{ width: 52 }}
            onChange={(e) => setJitter(Number(e.target.value))}
            onKeyDown={(e) => {
              if (e.key === "Enter") apply("delay", value, jitter);
            }}
          />
          <button className="btn btn-primary" disabled={busy} onClick={() => apply("delay", value, jitter)}>
            Apply
          </button>
        </div>
      )}

      <div className="ctx-sep" />

      <button
        className="ctx-item ctx-item-danger"
        role="menuitem"
        disabled={busy || !ep.impairment}
        onClick={() => apply("clear")}
      >
        <span>Clear impairment</span>
        <span className="ctx-note">{ep.impairment ? "" : "link is clean"}</span>
      </button>

      <div className="ctx-sep" />

      <button
        className="ctx-item"
        role="menuitem"
        disabled={busy}
        onClick={() => {
          onBenchFrom(ep.name);
          onClose();
        }}
      >
        <span>Benchmark from here</span>
        <span className="ctx-note">pick a target</span>
      </button>
    </div>
  );
}
