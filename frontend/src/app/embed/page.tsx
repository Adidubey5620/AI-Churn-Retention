"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ChurnModal } from "@/components/ChurnModal";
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

interface InitRunState {
  key: number;
  telemetry: ChurnRescueTelemetry;
}

export default function EmbedPage() {
  const [initRun, setInitRun] = useState<InitRunState | null>(null);
  const [parentDismissCount, setParentDismissCount] = useState<number>(0);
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
        const nextTelemetry = parsed.data.payload;
        parentOriginRef.current = origin;
        activeSessionIdRef.current = null;
        setParentDismissCount(0);
        setInitRun((prev) => ({
          key: (prev?.key ?? 0) + 1,
          telemetry: nextTelemetry,
        }));
        return;
      }

      if (parsed.data.type === "CHURN_RESCUE_PARENT_DISMISS") {
        const sid = activeSessionIdRef.current;
        setParentDismissCount((prev) => prev + 1);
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

  const handleSessionChange = useCallback((sid: string | null) => {
    activeSessionIdRef.current = sid;
  }, []);

  return (
    <main className="h-dvh w-screen overflow-hidden bg-transparent flex items-center justify-center">
      {initRun ? (
        <ChurnModal
          key={initRun.key}
          telemetry={initRun.telemetry}
          parentDismissCount={parentDismissCount}
          onRequestClose={handleRequestClose}
          onSessionChange={handleSessionChange}
        />
      ) : (
        <div
          aria-hidden="true"
          className="w-full h-full max-w-[520px] max-h-[720px] rounded-xl border border-zinc-800 bg-[#0a0a0a]"
        />
      )}
    </main>
  );
}
