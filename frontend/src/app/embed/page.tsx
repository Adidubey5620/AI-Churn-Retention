"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ChurnModal } from "@/components/ChurnModal";
import { expireSession } from "@/lib/api-client";
import {
  ChurnRescueTelemetry,
  EmbedCloseReason,
  EmbedToParentMessage,
  ParentToEmbedMessageSchema,
  ResolveOutcome,
} from "@/types/api";

function getSafeInitialParentOrigin(): string {
  if (typeof document !== "undefined" && document.referrer) {
    try {
      return new URL(document.referrer).origin;
    } catch {
      return "*";
    }
  }
  return "*";
}

export default function EmbedPage() {
  const [telemetry, setTelemetry] = useState<ChurnRescueTelemetry | null>(null);
  const telemetryRef = useRef<ChurnRescueTelemetry | null>(null);
  const parentOriginRef = useRef<string>("*");
  const activeSessionIdRef = useRef<string | null>(null);

  const postToParent = useCallback(
    (message: EmbedToParentMessage, targetOrigin: string) => {
      if (typeof window === "undefined" || window.parent === window) {
        return;
      }
      window.parent.postMessage(message, targetOrigin);
    },
    []
  );

  useEffect(() => {
    const handleMessage = (event: MessageEvent<unknown>) => {
      const parsed = ParentToEmbedMessageSchema.safeParse(event.data);
      if (!parsed.success) {
        return;
      }

      if (parsed.data.type === "CHURN_RESCUE_INIT") {
        const origin = event.origin || "*";
        parentOriginRef.current = origin;
        telemetryRef.current = parsed.data.payload;
        setTelemetry(parsed.data.payload);
        return;
      }

      if (parsed.data.type === "CHURN_RESCUE_PARENT_DISMISS") {
        const sid = activeSessionIdRef.current;
        const currentTelemetry = telemetryRef.current;
        if (sid && currentTelemetry) {
          void expireSession(currentTelemetry.apiKey, sid).catch(() => {
            // Best-effort cleanup
          });
        }
        postToParent(
          {
            type: "CHURN_RESCUE_CLOSE",
            reason: "user_dismissed",
            ...(sid ? { sessionId: sid } : {}),
          },
          event.origin || parentOriginRef.current
        );
      }
    };

    window.addEventListener("message", handleMessage);
    postToParent({ type: "CHURN_RESCUE_READY" }, getSafeInitialParentOrigin());

    return () => {
      window.removeEventListener("message", handleMessage);
    };
  }, [postToParent]);

  const handleRequestClose = useCallback(
    (
      reason: EmbedCloseReason,
      outcome?: ResolveOutcome,
      sessionId?: string
    ) => {
      postToParent(
        {
          type: "CHURN_RESCUE_CLOSE",
          reason,
          ...(outcome ? { outcome } : {}),
          ...(sessionId ? { sessionId } : {}),
        },
        parentOriginRef.current
      );
    },
    [postToParent]
  );

  return (
    <main className="h-dvh w-screen overflow-hidden bg-transparent flex items-center justify-center">
      {telemetry ? (
        <ChurnModal
          telemetry={telemetry}
          onRequestClose={handleRequestClose}
          onSessionChange={(sid) => {
            activeSessionIdRef.current = sid;
          }}
        />
      ) : (
        <div className="flex items-center justify-center w-full h-full max-w-[520px] max-h-[720px] rounded-xl border border-zinc-800 bg-[#0a0a0a] p-6 text-center text-xs text-zinc-400">
          Connecting...
        </div>
      )}
    </main>
  );
}
