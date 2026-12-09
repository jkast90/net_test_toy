// The UI's type surface: generated wire types plus hand-written labels.
//
// Import from here rather than reaching into either file directly, so the
// split between "what the agent sends" and "how we present it" stays an
// implementation detail.
//
//   types.gen.ts  generated from the Go structs — never edit
//   labels.ts     display vocabulary — never generated

export * from "./types.gen";
export * from "./labels";

export interface RunState {
  running: boolean;
  senders: string[];
  receiver: string | null;
}
