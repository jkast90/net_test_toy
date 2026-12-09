// Hand-written UI vocabulary that sits on top of the generated wire types.
//
// types.gen.ts says what the agent sends; this says how to present it —
// display labels, the order things read best in, and the explanation each
// number deserves. None of that belongs in Go, and none of it survives
// regeneration, so it lives here.

import type { BenchMode } from "./types.gen";

/** True when a mode reports latency rather than bandwidth. */
export function isLatencyMode(m: BenchMode): boolean {
  return m.endsWith("-lat");
}

/** Human label for each benchmark mode, with the verb it exercises. */
export const BENCH_MODES: { value: BenchMode; label: string; hint: string }[] = [
  { value: "send", label: "SEND/RECV", hint: "Two-sided — the receiver must post a receive" },
  { value: "write", label: "RDMA WRITE", hint: "One-sided — the receiver’s CPU is not involved" },
  { value: "read", label: "RDMA READ", hint: "One-sided — the initiator pulls from remote memory" },
  { value: "send-lat", label: "SEND latency", hint: "Round-trip latency, two-sided" },
  { value: "write-lat", label: "WRITE latency", hint: "Round-trip latency, one-sided" },
  { value: "read-lat", label: "READ latency", hint: "Round-trip latency, one-sided read" },
  { value: "atomic", label: "Atomic", hint: "Remote fetch-and-add — read-modify-write" },
];

/**
 * Presentation for the counters the agent serves, in the order they tell
 * the story: the cliff first, then the symptoms leading to it, then raw
 * volume for context.
 *
 * `kind` drives presentation, not just colour. An RNR counter means the
 * receiver had no buffer posted — an application flow-control problem, not
 * a network one — so it must not read as fabric damage.
 *
 * The agent also serves a `help` string per counter (CounterMeta). These
 * hints are the longer, teaching version; the ordering and kind are the
 * part Go does not model.
 */
export const COUNTERS: {
  key: string;
  label: string;
  kind: "cliff" | "error" | "rnr" | "volume";
  hint: string;
}[] = [
  {
    key: "retry_exceeded_err",
    label: "Retry exceeded",
    kind: "cliff",
    hint: "The queue pair exhausted its retries and went to ERROR. It does not recover — the application must tear it down and rebuild. Must be 0 on a healthy fabric.",
  },
  {
    key: "retry_rnr_exceeded_err",
    label: "RNR retry exceeded",
    kind: "cliff",
    hint: "Gave up after repeated receiver-not-ready NAKs.",
  },
  {
    key: "rcvd_seq_err",
    label: "Sequence errors",
    kind: "error",
    hint: "A packet arrived with an unexpected sequence number — loss or reordering upstream.",
  },
  {
    key: "out_of_seq_request",
    label: "Out of sequence",
    kind: "error",
    hint: "The responder saw a gap in sequence space.",
  },
  {
    key: "duplicate_request",
    label: "Duplicate requests",
    kind: "error",
    hint: "The peer retransmitted something already received. Climbs whenever retransmission is happening.",
  },
  {
    key: "completer_retry_err",
    label: "Completer retry",
    kind: "error",
    hint: "Transport error on the completer side.",
  },
  { key: "send_err", label: "Send errors", kind: "error", hint: "Transport error on the sender side." },
  {
    key: "link_downed",
    label: "Link downed",
    kind: "error",
    hint: "The port went down. Expected after a link-down chaos action.",
  },
  {
    key: "rcvd_rnr_err",
    label: "RNR received",
    kind: "rnr",
    hint: "The receiver had no posted receive buffer. An application flow-control problem, not a network one.",
  },
  { key: "send_rnr_err", label: "RNR sent", kind: "rnr", hint: "This side signalled receiver-not-ready." },
  { key: "sent_pkts", label: "Packets sent", kind: "volume", hint: "Raw count, for rate context." },
  { key: "rcvd_pkts", label: "Packets received", kind: "volume", hint: "Raw count, for rate context." },
];

/** Counter keys that indicate real fabric trouble (RNR and volume excluded). */
export const ERROR_COUNTERS = COUNTERS.filter((c) => c.kind === "cliff" || c.kind === "error").map((c) => c.key);

/**
 * Chaos actions.
 *
 * The agent validates the action name and serves its own one-line help via
 * ChaosActions(); what it does not model is what the operator should
 * *expect to see*, which is the whole teaching point of the view. Keep the
 * action strings in step with chaosActions in api/internal/lab/chaos.go —
 * an unknown action is rejected server-side.
 */
export const CHAOS_ACTIONS: {
  action: string;
  label: string;
  models: string;
  expect: string;
  destructive: boolean;
  needsEndpoint: boolean;
}[] = [
  {
    action: "kill-device",
    label: "Kill RDMA device",
    models: "The device is yanked out from under live traffic.",
    expect: "Queue pairs are torn down immediately and the endpoint goes down.",
    destructive: true,
    needsEndpoint: true,
  },
  {
    action: "kill-container",
    label: "Kill container",
    models: "The peer process vanishes without closing its queue pairs.",
    expect:
      "The survivor sees no immediate error — it retries until retry_exceeded_err trips, seconds later. That delay is the point.",
    destructive: true,
    needsEndpoint: true,
  },
  {
    action: "link-down",
    label: "Link down",
    models: "A cable pull or switch failure.",
    expect: "Both endpoints stay alive but the path is broken.",
    destructive: true,
    needsEndpoint: true,
  },
  {
    action: "link-up",
    label: "Link up",
    models: "The cable goes back in.",
    expect: "The path returns — but queue pairs already in ERROR stay broken.",
    destructive: false,
    needsEndpoint: true,
  },
  {
    action: "restore",
    label: "Restore lab",
    models: "Rebuild everything (rdma-lab-up).",
    expect: "Devices, links and containers are recreated from scratch.",
    destructive: true,
    needsEndpoint: false,
  },
];

/** The tuning knobs, and the lesson each curve teaches. */
export const TUNE_KNOBS: {
  knob: string;
  flag: string;
  label: string;
  lesson: string;
  /** Formats a knob setting for an axis tick. */
  fmt: (v: number) => string;
}[] = [
  {
    knob: "qp",
    flag: "-q",
    label: "Queue pairs",
    lesson:
      "One queue pair cannot saturate a fast link — completion processing serialises. This is why NCCL and storage targets open several per peer.",
    fmt: (v) => String(v),
  },
  {
    knob: "size",
    flag: "-s",
    label: "Message size",
    lesson:
      "Where a workload stops being overhead-bound and starts being bandwidth-bound. Decides whether batching is worth it.",
    fmt: (v) => (v >= 1024 ? `${v / 1024}K` : `${v}B`),
  },
  {
    knob: "depth",
    flag: "-t",
    label: "TX queue depth",
    lesson:
      "Too shallow and the pipeline drains between completions. The knee sits roughly at the bandwidth-delay product.",
    fmt: (v) => String(v),
  },
  {
    knob: "inline",
    flag: "-I",
    label: "Inline data",
    lesson: "The payload is written into the work request, skipping a DMA read. Helps small messages only.",
    fmt: (v) => `${v}B`,
  },
];
