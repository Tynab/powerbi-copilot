"use client";

import { LoaderCircle, SendHorizontal, Sparkles } from "lucide-react";

export function CopilotBox({
  disabled,
  loading,
  prompt,
  onPromptChange,
  onSubmit,
}: {
  disabled: boolean;
  loading: boolean;
  prompt: string;
  onPromptChange: (value: string) => void;
  onSubmit: (prompt: string) => void;
}) {
  const canSubmit = !disabled && prompt.trim().length >= 3;

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (canSubmit) onSubmit(prompt.trim());
  };

  return (
    <form className="rounded-lg border border-[#30394a] bg-[#151922] p-3 shadow-xl" onSubmit={submit}>
      <label className="mb-2 flex items-center gap-2 text-xs font-semibold text-[#536be8]" htmlFor="copilot-prompt">
        <Sparkles size={15} />
        Ask Copilot
      </label>
      <div className="flex gap-2">
        <textarea
          className="min-h-20 flex-1 resize-none rounded-md border border-[#334052] bg-[#0f131a] px-3 py-2 text-sm leading-6 text-white outline-none placeholder:text-[#596272] focus:border-[#63d5ca]"
          disabled={disabled}
          id="copilot-prompt"
          maxLength={1500}
          onChange={(event) => onPromptChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) submit(event);
          }}
          placeholder="Ví dụ: Tạo dashboard doanh thu theo tháng, top khách hàng và sản phẩm bán chạy"
          value={prompt}
        />
        <button
          aria-label="Send prompt"
          className="grid w-12 place-items-center rounded-md bg-[#63d5ca] text-[#081211] hover:bg-[#85e7df]"
          disabled={!canSubmit}
          type="submit"
        >
          {loading ? <LoaderCircle className="animate-spin" size={18} /> : <SendHorizontal size={18} />}
        </button>
      </div>
    </form>
  );
}
