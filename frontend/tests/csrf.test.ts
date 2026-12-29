import { describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import { readBoundedText, rejectCrossOriginMutation } from "../lib/csrf";

describe("same-origin mutation and body guards", () => {
  it("accepts a same-origin browser mutation", () => {
    const request = new NextRequest("http://localhost/api/auth/login", {
      method: "POST",
      headers: { host: "localhost", origin: "http://localhost", "sec-fetch-site": "same-origin" },
      body: "{}",
    });
    expect(rejectCrossOriginMutation(request)).toBeNull();
  });

  it("rejects a cross-origin mutation", () => {
    const request = new NextRequest("http://localhost/api/auth/login", {
      method: "POST",
      headers: { host: "localhost", origin: "https://attacker.example", "sec-fetch-site": "cross-site" },
      body: "{}",
    });
    expect(rejectCrossOriginMutation(request)?.status).toBe(403);
  });

  it("rejects declared and streamed bodies above the route cap", async () => {
    const declared = new NextRequest("http://localhost/api/auth/login", {
      method: "POST",
      headers: { "content-length": "4096" },
      body: "x".repeat(4096),
    });
    expect(await readBoundedText(declared, 2048)).toBeNull();

    const streamed = new NextRequest("http://localhost/api/auth/login", {
      method: "POST",
      body: "x".repeat(20),
    });
    expect(await readBoundedText(streamed, 8)).toBeNull();
  });
});
