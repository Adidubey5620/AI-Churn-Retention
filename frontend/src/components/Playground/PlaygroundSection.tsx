"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowRight, RotateCcw } from "lucide-react";
import { ChurnModal } from "@/components/ChurnModal";
import { buildSimulatedStripeSnippet } from "@/lib/stripe-preview";
import type {
  IntentClassification,
  PlaygroundLifecycleEvent,
  ResolveResponse,
} from "@/types/api";
import {
  buildPersonaStartRequest,
  buildPersonaTelemetry,
  DEFAULT_DEMO_PERSONA,
  DEMO_PERSONAS,
  type DemoPersona,
} from "./personas";

type InspectorTab = "status" | "telemetry" | "stripe";

const DEFAULT_STRIPE_PREVIEW = `# Awaiting Turn-2 subscriber reply to classify intent...
# Once classified, the policy-bound Stripe v17 async call renders here.`;

export interface PlaygroundSectionProps {
  className?: string;
}

export function PlaygroundSection({ className }: PlaygroundSectionProps) {
  const [selectedPersonaId, setSelectedPersonaId] = useState<string>(
    DEFAULT_DEMO_PERSONA.id
  );
  const [runCounter, setRunCounter] = useState<number>(1);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("status");
  const [externalPrompt, setExternalPrompt] = useState<{
    id: number;
    text: string;
  } | null>(null);
  const [promptCounter, setPromptCounter] = useState<number>(0);

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turn1LatencyMs, setTurn1LatencyMs] = useState<number>(0);
  const [classification, setClassification] =
    useState<IntentClassification | null>(null);
  const [resolveResponse, setResolveResponse] =
    useState<ResolveResponse | null>(null);
  const [stripeSnippet, setStripeSnippet] = useState<string>(
    DEFAULT_STRIPE_PREVIEW
  );
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [hydratedNowMs, setHydratedNowMs] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        setHydratedNowMs(Date.now());
      }
    });
    return () => {
      active = false;
    };
  }, []);

  const activePersona: DemoPersona = useMemo(() => {
    return (
      DEMO_PERSONAS.find((p) => p.id === selectedPersonaId) ??
      DEFAULT_DEMO_PERSONA
    );
  }, [selectedPersonaId]);

  const personaTelemetry = useMemo(
    () =>
      hydratedNowMs !== null
        ? buildPersonaTelemetry(activePersona, hydratedNowMs)
        : null,
    [activePersona, hydratedNowMs]
  );

  const telemetryStartPayload = useMemo(
    () =>
      hydratedNowMs !== null
        ? buildPersonaStartRequest(activePersona, hydratedNowMs)
        : null,
    [activePersona, hydratedNowMs]
  );

  const resetInspectorAndRun = useCallback((nextPersonaId?: string) => {
    if (nextPersonaId) {
      setSelectedPersonaId(nextPersonaId);
    }
    setRunCounter((n) => n + 1);
    setExternalPrompt(null);
    setSessionId(null);
    setTurn1LatencyMs(0);
    setClassification(null);
    setResolveResponse(null);
    setStripeSnippet(DEFAULT_STRIPE_PREVIEW);
    setErrorMessage(null);
  }, []);

  const handleSelectPersona = useCallback(
    (persona: DemoPersona) => {
      if (persona.id === selectedPersonaId) {
        return;
      }
      resetInspectorAndRun(persona.id);
    },
    [resetInspectorAndRun, selectedPersonaId]
  );

  const handleReset = useCallback(() => {
    resetInspectorAndRun();
  }, [resetInspectorAndRun]);

  const handleSendPersonaPrompt = useCallback(
    (promptText: string) => {
      const nextId = promptCounter + 1;
      setPromptCounter(nextId);
      setExternalPrompt({ id: nextId, text: promptText });
    },
    [promptCounter]
  );

  const handleLifecycleEvent = useCallback(
    (event: PlaygroundLifecycleEvent) => {
      switch (event.type) {
        case "TURN_1_RENDERED":
          setTurn1LatencyMs(event.latencyMs);
          break;
        case "SESSION_STARTED":
          setSessionId(event.sessionId);
          setErrorMessage(null);
          break;
        case "MESSAGE_SENT":
          setErrorMessage(null);
          break;
        case "MESSAGE_RECEIVED":
          if (event.intentClassified && event.classification) {
            setClassification(event.classification);
            setStripeSnippet(
              buildSimulatedStripeSnippet(
                "ACCEPT",
                event.classification.intent,
                event.classification.suggested_action
              )
            );
          }
          break;
        case "OFFER_RESOLVED":
          setResolveResponse(event.resolveResponse);
          setStripeSnippet(event.stripeSnippet);
          break;
        case "SESSION_ERROR":
          setErrorMessage(event.message);
          break;
      }
    },
    []
  );

  const statusJsonPreview = useMemo(() => {
    if (errorMessage) {
      return JSON.stringify(
        {
          status: "ERROR",
          detail: errorMessage,
          session_id: sessionId,
        },
        null,
        2
      );
    }
    if (classification) {
      return JSON.stringify(classification, null, 2);
    }
    return JSON.stringify(
      {
        phase: "TURN_1_READY",
        intent_classified: false,
        awaiting_subscriber_reply: true,
        session_id: sessionId ?? "initializing...",
      },
      null,
      2
    );
  }, [classification, errorMessage, sessionId]);

  const telemetryJsonPreview = useMemo(
    () =>
      telemetryStartPayload
        ? JSON.stringify(telemetryStartPayload, null, 2)
        : "// Initializing client UTC telemetry...",
    [telemetryStartPayload]
  );

  const hasStripePayload = classification !== null || resolveResponse !== null;

  return (
    <div
      className={
        className
          ? `max-w-6xl mx-auto rounded-2xl border border-zinc-800/80 bg-[#0d0d10] shadow-[0_24px_80px_-24px_rgba(0,0,0,0.85)] overflow-hidden ${className}`
          : "max-w-6xl mx-auto rounded-2xl border border-zinc-800/80 bg-[#0d0d10] shadow-[0_24px_80px_-24px_rgba(0,0,0,0.85)] overflow-hidden"
      }
    >
      {/* Workbench Header Row */}
      <div className="px-4 py-2.5 border-b border-zinc-800/80 bg-zinc-950/80 flex items-center justify-between gap-4">
        <span className="font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-400">
          Interactive Workbench
        </span>
        <div className="flex items-center gap-4">
          <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-zinc-300">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            Live Engine
          </span>
          <button
            type="button"
            onClick={handleReset}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-400 hover:text-zinc-100 transition-colors cursor-pointer"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span>Reset</span>
          </button>
        </div>
      </div>

      {/* Top 4-Persona Segmented Selector Bar */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 p-3 border-b border-zinc-800/80 bg-zinc-950/60">
        {DEMO_PERSONAS.map((persona) => {
          const isSelected = persona.id === activePersona.id;
          return (
            <button
              key={persona.id}
              type="button"
              onClick={() => handleSelectPersona(persona)}
              className={
                isSelected
                  ? "h-full flex flex-col justify-between rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2.5 text-left text-zinc-50 transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-zinc-500"
                  : "h-full flex flex-col justify-between rounded-lg border border-zinc-800/70 bg-transparent px-3.5 py-2.5 text-left text-zinc-400 hover:bg-zinc-900/60 hover:text-zinc-200 transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-zinc-500"
              }
            >
              <div className="flex items-center justify-between gap-2 w-full">
                <span className="text-xs font-semibold tracking-tight truncate">
                  {persona.title}
                </span>
                {isSelected && (
                  <span
                    aria-hidden="true"
                    className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400"
                  />
                )}
              </div>
              <span className="mt-1 font-mono text-[11px] text-zinc-500 truncate w-full">
                {persona.tier} · ${persona.monthlySpendUsd}/mo ·{" "}
                {persona.inactiveLabel}
              </span>
            </button>
          );
        })}
      </div>

      {/* Pixel-Matched 2-Column Split */}
      <div className="grid grid-cols-1 lg:grid-cols-12 divide-y lg:divide-y-0 lg:divide-x divide-zinc-800/80">
        {/* Left Pane: Mock Host Context + Height-Matched <ChurnModal> */}
        <div className="lg:col-span-6 p-5 bg-[#09090b] flex flex-col lg:h-[560px] min-w-0">
          <div className="mb-3 flex items-center justify-between gap-2 px-0.5 shrink-0">
            <span className="font-mono text-[11px] text-zinc-500 truncate">
              App / Settings / Billing
            </span>
            <span className="font-mono text-[11px] text-zinc-500 shrink-0">
              {activePersona.tier} · ${activePersona.monthlySpendUsd}/mo
            </span>
          </div>

          <div className="flex-1 min-h-0 h-[490px] lg:h-auto flex items-stretch justify-center">
            {personaTelemetry ? (
              <ChurnModal
                key={`${activePersona.id}-${runCounter}`}
                telemetry={personaTelemetry}
                transport="playground"
                externalPrompt={externalPrompt}
                onLifecycleEvent={handleLifecycleEvent}
                onResetRequest={handleReset}
              />
            ) : (
              <div
                aria-hidden="true"
                className="w-full h-full max-h-[510px] rounded-xl border border-zinc-800/90 bg-[#0a0a0a]"
              />
            )}
          </div>
        </div>

        {/* Right Pane: Sample Prompt Bar + Tabbed Engine Inspector */}
        <div className="lg:col-span-6 flex flex-col bg-[#0c0c0e] lg:h-[560px] min-w-0">
          {/* 1-Click Sample Prompt Bar */}
          <div className="border-b border-zinc-800/80 px-4 py-3 flex items-center justify-between gap-3 bg-zinc-950/40 shrink-0">
            <p className="text-xs text-zinc-300 truncate min-w-0">
              &ldquo;{activePersona.suggestedPrompt}&rdquo;
            </p>
            <button
              type="button"
              disabled={resolveResponse !== null}
              onClick={() => handleSendPersonaPrompt(activePersona.suggestedPrompt)}
              className="shrink-0 inline-flex items-center gap-1.5 rounded-md bg-zinc-100 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-white disabled:opacity-45 disabled:cursor-not-allowed transition-colors cursor-pointer"
            >
              <span>Send sample reply</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* Inspector Tabs */}
          <div className="border-b border-zinc-800/80 px-4 flex items-center gap-5 overflow-x-auto shrink-0">
            {(
              [
                { id: "status", label: "Engine Status" },
                { id: "telemetry", label: "Telemetry JSON" },
                { id: "stripe", label: "Stripe v17 Payload" },
              ] as const
            ).map((tab) => {
              const active = inspectorTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setInspectorTab(tab.id)}
                  className={
                    active
                      ? "border-b-2 border-zinc-100 py-2.5 text-xs font-medium text-zinc-100 whitespace-nowrap cursor-pointer"
                      : "border-b-2 border-transparent py-2.5 text-xs font-medium text-zinc-400 hover:text-zinc-200 whitespace-nowrap transition-colors cursor-pointer"
                  }
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {/* Monochrome Status Strip */}
          <div className="border-b border-zinc-800/80 px-4 py-2 flex items-center gap-2 flex-wrap shrink-0">
            <span className="rounded-md border border-zinc-800 bg-zinc-900/80 px-2 py-0.5 font-mono text-[11px] text-zinc-300 tabular-nums">
              Turn-1: {turn1LatencyMs}ms
            </span>
            <span className="rounded-md border border-zinc-800 bg-zinc-900/80 px-2 py-0.5 font-mono text-[11px] text-zinc-300">
              Policy-Bound
            </span>
            <span className="rounded-md border border-zinc-800 bg-zinc-900/80 px-2 py-0.5 font-mono text-[11px] text-zinc-400">
              Sandbox Simulated
            </span>
          </div>

          {/* Scrollable Code Output Area */}
          <div className="flex-1 min-h-0 overflow-y-auto font-mono text-xs p-5 leading-relaxed">
            {inspectorTab === "status" && (
              <div className="space-y-5">
                <div>
                  <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                    Classification JSON
                  </div>
                  <pre className="whitespace-pre-wrap break-words text-zinc-300">
                    {statusJsonPreview}
                  </pre>
                </div>
                <div className="border-t border-zinc-800/80 pt-4">
                  <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                    Stripe v17 Execution
                  </div>
                  <pre
                    className={
                      hasStripePayload
                        ? "whitespace-pre-wrap break-words text-emerald-400/90"
                        : "whitespace-pre-wrap break-words text-zinc-500"
                    }
                  >
                    {stripeSnippet}
                  </pre>
                </div>
              </div>
            )}

            {inspectorTab === "telemetry" && (
              <div>
                <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                  POST /api/demo/start Payload
                </div>
                <pre className="whitespace-pre-wrap break-words text-zinc-300">
                  {telemetryJsonPreview}
                </pre>
              </div>
            )}

            {inspectorTab === "stripe" && (
              <div className="space-y-5">
                <div>
                  <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                    Python SDK v17 Mutation Preview
                  </div>
                  <pre
                    className={
                      hasStripePayload
                        ? "whitespace-pre-wrap break-words text-emerald-400/90"
                        : "whitespace-pre-wrap break-words text-zinc-500"
                    }
                  >
                    {stripeSnippet}
                  </pre>
                </div>
                <div className="border-t border-zinc-800/80 pt-4">
                  <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                    Simulated /api/demo/resolve Response
                  </div>
                  <pre
                    className={
                      resolveResponse
                        ? "whitespace-pre-wrap break-words text-zinc-300"
                        : "whitespace-pre-wrap break-words text-zinc-500"
                    }
                  >
                    {resolveResponse
                      ? JSON.stringify(resolveResponse, null, 2)
                      : "// Accept or decline an offer in the modal to inspect the resolved payload."}
                  </pre>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
