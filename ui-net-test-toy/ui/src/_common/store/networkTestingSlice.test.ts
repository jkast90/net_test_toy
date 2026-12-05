import { describe, expect, it } from "vitest";
import reducer, { appendTestOutput, finishTest, setTestError, startTest } from "./networkTestingSlice";

const start = (id: string) => startTest({ id, tool: "ping", sourceIP: "10.0.0.1", targetIP: "10.0.0.2" });

describe("networkTesting slice", () => {
  it("runs a test into its history with the output it gathered", () => {
    let state = reducer(undefined, start("t1"));
    expect(state.currentTest).toMatchObject({ id: "t1", isRunning: true, output: [] });
    state = reducer(state, appendTestOutput("64 bytes from 10.0.0.2"));
    state = reducer(state, finishTest());
    expect(state.currentTest.isRunning).toBe(false);
    expect(state.testHistory).toHaveLength(1);
    expect(state.testHistory[0]).toMatchObject({
      id: "t1",
      tool: "ping",
      status: "finished",
      output: ["64 bytes from 10.0.0.2"],
    });
  });

  it("records a failed test as an error", () => {
    let state = reducer(undefined, start("t2"));
    state = reducer(state, setTestError("host unreachable"));
    expect(state.currentTest.isRunning).toBe(false);
    state = reducer(state, finishTest());
    expect(state.testHistory[0]).toMatchObject({ id: "t2", status: "error", error: "host unreachable" });
  });

  it("keeps the newest 50 tests", () => {
    let state = reducer(undefined, start("t0"));
    for (let i = 0; i < 55; i++) state = reducer(reducer(state, start(`t${i}`)), finishTest());
    expect(state.testHistory).toHaveLength(50);
    expect(state.testHistory[0].id).toBe("t54");
  });
});
