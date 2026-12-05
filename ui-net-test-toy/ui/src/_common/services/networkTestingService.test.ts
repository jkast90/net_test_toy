import { afterEach, describe, expect, it, vi } from "vitest";
import { networkTestingService } from "./networkTestingService";

afterEach(() => vi.unstubAllGlobals());

class FakeSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  readyState = FakeSocket.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;
  close() {
    this.closed = true;
  }
}

const asSocket = (fake: FakeSocket): WebSocket => fake as unknown as WebSocket;

describe("networkTestingService.closeQuietly", () => {
  it("waits for a connecting socket to open before closing it, and drops its handlers", () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    const ws = new FakeSocket();
    ws.onerror = () => {};
    networkTestingService.closeQuietly(asSocket(ws));
    expect(ws.closed).toBe(false);
    expect(ws.onerror).toBeNull();
    ws.onopen?.();
    expect(ws.closed).toBe(true);
  });

  it("closes an open socket at once", () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    const ws = new FakeSocket();
    ws.readyState = FakeSocket.OPEN;
    networkTestingService.closeQuietly(asSocket(ws));
    expect(ws.closed).toBe(true);
  });
});
