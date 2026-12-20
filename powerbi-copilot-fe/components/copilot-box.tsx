"use client";

import { LayoutDashboard, LoaderCircle, MessageSquareText, SendHorizontal, Sparkles } from "lucide-react";

export type CopilotMode = "question" | "dashboard";

const modes: { value: CopilotMode; label: string; icon: React.ReactNode; hint: string }[] = [
  {
    value: "question",
    label: "Ask a question",
    icon: <MessageSquareText size={13} />,
    hint: "One focused answer with a chart, e.g. revenue by month.",
  },
  {
    value: "dashboard",
    label: "Build a dashboard",
    icon: <LayoutDashboard size={13} />,
    hint: "Several widgets planned around your goal.",
  },
];

/** Prompts such as "Tạo dashboard ..." or "Build a dashboard ..." ask for several widgets. */
export function modeForPrompt(prompt: string): CopilotMode {
  return /\bdashboard\b/i.test(prompt) ? "dashboard" : "question";
}

export function CopilotBox({
  disabled,
  loading,
  prompt,
  mode,
  onPromptChange,
  onModeChange,
  onSubmit,
}: {
  disabled: boolean;
  loading: boolean;
  prompt: string;
  mode: CopilotMode;
  onPromptChange: (value: string) => void;
  onModeChange: (mode: CopilotMode) => void;
  onSubmit: (prompt: string, mode: CopilotMode) => void;
}) {
  const canSubmit = !disabled && prompt.trim().length >= 3;
  const activeMode = modes.find((item) => item.value === mode) ?? modes[0];

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (canSubmit) onSubmit(prompt.trim(), mode);
  };

  return (
    <form className="rounded-lg border border-[#e3e9f5] bg-white p-3 shadow-xl" onSubmit={submit}>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <label className="flex items-center gap-2 text-xs font-semibold text-[#536be8]" htmlFor="copilot-prompt">
          <Sparkles size={15} />
          Ask Copilot
        </label>
        <div className="flex gap-1 rounded-lg bg-[#f4f6ff] p-1" role="group" aria-label="Answer type">
          {modes.map((item) => (
            <button
              aria-pressed={mode === item.value}
              className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] font-semibold ${
                mode === item.value ? "bg-[#536be8] text-white" : "text-[#71809c] hover:bg-[#eef1ff]"
              }`}
              disabled={disabled}
              key={item.value}
              onClick={() => onModeChange(item.value)}
              type="button"
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>
      </div>
      <div className="flex gap-2">
        <textarea
          aria-describedby="copilot-mode-hint"
          className="min-h-20 flex-1 resize-none rounded-md border border-[#e3e9f5] bg-white px-3 py-2 text-sm leading-6 text-[#17213b] outline-none placeholder:text-[#9aa4b2] focus:border-[#536be8]"
          disabled={disabled}
          id="copilot-prompt"
          maxLength={mode === "dashboard" ? 1000 : 1500}
          onChange={(event) => onPromptChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) submit(event);
          }}
          placeholder={
            mode === "dashboard"
              ? "Ví dụ: Dashboard doanh thu theo tháng, top khách hàng và sản phẩm bán chạy"
              : "Ví dụ: Doanh thu theo kênh bán trong 6 tháng gần nhất?"
          }
          value={prompt}
        />
        <button
          aria-label="Send prompt"
          className="grid w-12 place-items-center rounded-md bg-[#536be8] text-white hover:bg-[#4358d6]"
          disabled={!canSubmit}
          type="submit"
        >
          {loading ? <LoaderCircle className="animate-spin" size={18} /> : <SendHorizontal size={18} />}
        </button>
      </div>
      <p className="mt-2 text-[11px] text-[#71809c]" id="copilot-mode-hint">
        {activeMode.hint} Ctrl/⌘ + Enter to send.
      </p>
    </form>
  );
}
