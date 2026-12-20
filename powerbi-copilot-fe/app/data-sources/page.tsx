"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { DataSourceForm } from "@/components/data-source-form";
import { api } from "@/lib/api";
import type { DataSourceConnectInput } from "@/lib/types";

export default function DataSourcesPage() {
  const router = useRouter();
  const [connecting, setConnecting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const connect = async (input: DataSourceConnectInput) => {
    setConnecting(true); setError(null);
    try {
      const response = await api.connect(input);
      localStorage.setItem("dag-connection", JSON.stringify(response));
      router.push("/");
      return response;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not connect to data source");
      throw reason;
    } finally { setConnecting(false); }
  };

  return <main className="min-h-screen px-5 py-7 md:px-10"><div className="mx-auto max-w-4xl"><Link href="/" className="text-sm font-semibold text-[#536be8]">← Back to dashboard</Link><header className="mt-7"><p className="text-xs font-bold uppercase tracking-wider text-[#536be8]">Data Sources</p><h1 className="mt-2 text-4xl font-semibold text-[#17213b]">Connect a data source</h1><p className="mt-3 max-w-2xl text-sm leading-6 text-[#71809c]">Connect using a read-only database account. Credentials exist only for this running backend session.</p></header><section className="mt-7 rounded-2xl border border-[#e3e9f5] bg-white p-6 shadow-sm"><DataSourceForm connecting={connecting} onConnect={connect}/>{error && <p className="mt-4 text-sm text-red-600">{error}</p>}</section></div></main>;
}
