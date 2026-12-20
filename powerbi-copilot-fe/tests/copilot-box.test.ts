import { describe, expect, it } from "vitest";

import { modeForPrompt } from "@/components/copilot-box";

describe("modeForPrompt", () => {
  it("routes dashboard requests to the dashboard planner", () => {
    expect(modeForPrompt("Tạo dashboard tổng quan cho dữ liệu trong orders")).toBe("dashboard");
    expect(modeForPrompt("Build a sales Dashboard")).toBe("dashboard");
  });

  it("keeps other prompts as questions", () => {
    expect(modeForPrompt("Top 10 khách hàng theo doanh thu?")).toBe("question");
  });
});
