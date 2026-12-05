import { beforeEach, describe, expect, it } from "vitest";
import reducer, { clearUser, fetchToken, setUserEmail, storeTokens, validateToken } from "./authSlice";

describe("auth slice", () => {
  beforeEach(() => localStorage.clear());

  it("starts loading and signed out when nothing is stored", () => {
    const state = reducer(undefined, { type: "init" });
    expect(state).toMatchObject({ isLoading: true, isAuthenticated: false, error: null });
  });

  it("stores the email and tokens it is given", () => {
    let state = reducer(undefined, setUserEmail("a@b.c"));
    expect(state.userEmail).toBe("a@b.c");
    state = reducer(state, storeTokens({ access_token: "acc", refresh_token: "ref" }));
    expect(state).toMatchObject({ accessToken: "acc", refreshToken: "ref", isAuthenticated: true });
    expect(localStorage.getItem("auth_access_token")).toBe("acc");
  });

  it("clears the user and storage", () => {
    let state = reducer(undefined, storeTokens({ accessToken: "acc" }));
    state = reducer(state, clearUser());
    expect(state).toMatchObject({ userEmail: null, isAuthenticated: false, isLoading: false, accessToken: null });
    expect(localStorage.getItem("auth_access_token")).toBeNull();
  });

  it("handles a rejected token fetch and a fulfilled validation", () => {
    let state = reducer(undefined, fetchToken.rejected(null, "r", undefined, "Missing code"));
    expect(state).toMatchObject({ isLoading: false, error: "Missing code" });
    state = reducer(state, validateToken.fulfilled({ username: "me@x.y" }, "r", undefined));
    expect(state).toMatchObject({ userEmail: "me@x.y", isAuthenticated: true, isLoading: false });
  });
});
