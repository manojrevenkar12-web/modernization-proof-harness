import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "../app/App";
import raw from "./report.fixture.json";
import type { Report } from "../shared/types";

const fixture = raw as unknown as Report;

afterEach(() => vi.restoreAllMocks());

function mockFetch(body: unknown, status = 200) {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify(body), { status }) as Response);
}

describe("console", () => {
  it("shows a skeleton while loading", () => {
    vi.spyOn(globalThis, "fetch").mockReturnValue(new Promise(() => {}));
    render(<App />);
    expect(screen.getByRole("status", { name: "Loading the report" })).toBeTruthy();
  });

  it("explains how to make results when there are none", async () => {
    mockFetch({}, 404);
    render(<App />);
    expect(await screen.findByText("No results yet")).toBeTruthy();
  });

  it("offers a retry when the report fails", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new Error("network down"));
    render(<App />);
    expect(await screen.findByText("The report did not load")).toBeTruthy();
    mockFetch(fixture);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Where each converter fault stopped")).toBeTruthy();
  });

  it("renders one fault bar per design and every section", async () => {
    mockFetch(fixture);
    render(<App />);
    await screen.findByText("Where each converter fault stopped");
    expect(screen.getAllByRole("img")).toHaveLength(3);
    expect(screen.getByText("Which gate exposes which fault")).toBeTruthy();
    expect(screen.getByText("Turn one part off")).toBeTruthy();
    expect(screen.getByText("Three document models, one month of traffic")).toBeTruthy();
    expect(screen.getByText("Claims written before the held-out run")).toBeTruthy();
  });

  it("filters the gate matrix to faults today's tests miss", async () => {
    mockFetch(fixture);
    render(<App />);
    const all = await screen.findAllByRole("row");
    await userEvent.click(screen.getByRole("button", { name: "Faults today's tests miss" }));
    expect(screen.getAllByRole("row").length).toBeLessThan(all.length);
  });
});
