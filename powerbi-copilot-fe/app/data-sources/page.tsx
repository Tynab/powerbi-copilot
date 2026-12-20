"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { DataSourceForm } from "@/components/data-source-form";
import { api } from "@/lib/api";
import { loadConnection, saveConnection } from "@/lib/connection-store";
import type { DataSourceConnectInput } from "@/lib/types";

export default function DataSourcesPage() {
  const router = useRouter();
  const [connecting, setConnecting] = useState(false);

  // Errors are shown by DataSourceForm, so this only re-throws them.
  const connect = async (input: DataSourceConnectInput) => {
    setConnecting(true);
    try {
      const response = await api.connect(input);
      // Drop the previous connection on the backend instead of leaving it to expire.
      const previous = loadConnection();
      if (previous && previous.connection_id !== response.connection_id) {
        await api.disconnect(previous.connection_id).catch(() => undefined);
      }
      saveConnection(response);
      router.push("/");
      return response;
    } finally {
      setConnecting(false);
    }
  };

  return (
    <main className="px-5 py-7 md:px-10">
      <div className="mx-auto max-w-4xl">
        <Link href="/" className="text-sm font-semibold text-[#536be8]">
          ← Back to dashboard
        </Link>
        <header className="mt-7">
          <p className="text-xs font-bold uppercase tracking-wider text-[#536be8]">Data Sources</p>
          <h1 className="mt-2 text-4xl font-semibold text-[#17213b]">Connect a data source</h1>
          <p className="mt-3 max-w-2xl text-sm leading-6 text-[#71809c]">
            Use a read-only database account. Credentials stay in the backend&apos;s memory and are dropped when
            you disconnect, after a period of inactivity or when the backend restarts.
          </p>
        </header>
        <section className="mt-7 rounded-2xl border border-[#e3e9f5] bg-white p-6 shadow-sm">
          <DataSourceForm connecting={connecting} onConnect={connect} />
        </section>
      </div>
    </main>
  );
}
