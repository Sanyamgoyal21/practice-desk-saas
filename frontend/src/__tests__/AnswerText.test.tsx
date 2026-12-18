import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AnswerText } from "../pages/ChatPages";

describe("AnswerText", () => {
  it("renders bold values and clickable citation chips", () => {
    const onCite = vi.fn();
    render(<AnswerText text={"The deadline is **14 calendar days** [1].\n\n- Section 1.2 says 30 days [2]"} onCite={onCite} />);
    expect(screen.getByText("14 calendar days").tagName).toBe("STRONG");
    fireEvent.click(screen.getByRole("button", { name: "Citation 2" }));
    expect(onCite).toHaveBeenCalledWith(2);
    expect(screen.getByRole("listitem")).toHaveTextContent("Section 1.2 says 30 days");
  });

  it("never injects HTML from answer text (uploaded content is data)", () => {
    const { container } = render(<AnswerText text={'<img src=x onerror="alert(1)"> <script>bad()</script>'} onCite={() => {}} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain("<img src=x");
  });
});
