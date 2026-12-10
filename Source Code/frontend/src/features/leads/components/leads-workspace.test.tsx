import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LeadsWorkspace } from "./leads-workspace";

vi.mock("next/link", () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>,
}));

function lead(id: string, name: string) {
  return {
    id,
    ref_code: id,
    source: "google_places",
    name,
    category: "clothing_store",
    address: null,
    city: "Cairo",
    governorate: "Cairo",
    website: null,
    rating: null,
    reviews_count: null,
    status: "new",
    score: null,
    score_reasons: [],
    disqualify_reason: null,
    sourcing_run_id: null,
    agent_paused: false,
    created_at: "2026-12-08T00:00:00Z",
    updated_at: "2026-12-08T00:00:00Z",
  };
}

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
}

const STATS = {
  total: 3,
  by_status: { new: 3 },
  avg_score: null,
  qualified_count: 0,
  enriched_count: 0,
  contacted_count: 0,
  won_count: 0,
};

describe("LeadsWorkspace bulk delete", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("deletes every checked lead with one request", async () => {
    let items = [lead("a", "Demo Pharmacy"), lead("b", "Demo Restaurant"), lead("c", "Real Shop")];
    const posts: { url: string; body: unknown }[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        posts.push({ url, body });
        items = items.filter((item) => !body.lead_ids.includes(item.id));
        return json({ deleted: body.lead_ids.length });
      }
      if (url.includes("/leads/stats")) return json(STATS);
      if (url.includes("/leads?")) return json({ items, total: items.length, page: 1, page_size: 50 });
      return json({ items: [] });
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(window, "confirm").mockReturnValue(true);

    render(<LeadsWorkspace />);
    fireEvent.click(await screen.findByLabelText("Select Demo Pharmacy"));
    fireEvent.click(screen.getByLabelText("Select Demo Restaurant"));
    expect(screen.getByText("2 lead(s) selected")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Delete Selected/ }));

    await waitFor(() => expect(screen.getByText("Deleted 2 lead(s).")).toBeTruthy());
    expect(posts).toHaveLength(1);
    expect(posts[0].url).toContain("/leads/bulk-delete");
    expect(posts[0].body).toMatchObject({ lead_ids: ["a", "b"], select_all: false });
    await waitFor(() => expect(screen.queryByText("Demo Pharmacy")).toBeNull());
    expect(screen.getByText("Real Shop")).toBeTruthy();
  });
});
