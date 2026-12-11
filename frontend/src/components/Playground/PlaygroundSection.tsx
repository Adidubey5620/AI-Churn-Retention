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
  const [lastApiLatencyMs, setLastApiLatencyMs] = useState<number | null>(null);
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
    setLastApiLatencyMs(null);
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
          setLastApiLatencyMs(event.latencyMs);
          setErrorMessage(null);
          break;
        case "MESSAGE_SENT":
          setErrorMessage(null);
          break;
        case "MESSAGE_RECEIVED":
          setLastApiLatencyMs(event.latencyMs);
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
          setLastApiLatencyMs(event.latencyMs);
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

  const latencySummary =
    lastApiLatencyMs !== null
      ? `Turn-1: ${turn1LatencyMs}ms • Last API: ${lastApiLatencyMs}ms`
      : `Turn-1: ${turn1LatencyMs}ms • Ready`;

  return (
    <div
      className={
        className
          ? `grid grid-cols-1 lg:grid-cols-12 gap-6 items-start ${className}`
          : "grid grid-cols-1 lg:grid-cols-12 gap-6 items-start"
      }
    >
      {/* Left 7 columns: Persona Selector Grid + Dark Tabbed Engine Inspector */}
      <div className="lg:col-span-7 space-y-4 min-w-0">
        {/* Top bar */}
        <div className="flex items-center justify-between gap-4">
          <span className="font-mono text-[11px] font-medium uppercase tracking-wider text-zinc-500">
            Interactive Playground
          </span>
          <div className="flex items-center gap-4">
            <span className="inline-flex items-center gap-1.5 font-mono text-xs text-zinc-700">
              <span className="h-2 w-2 rounded-full bg-emerald-600" />
              LIVE ENGINE
            </span>
            <button
              type="button"
              onClick={handleReset}
              className="inline-flex items-center gap-1 text-xs font-medium text-zinc-500 hover:text-zinc-950 transition-colors cursor-pointer"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset
            </button>
          </div>
        </div>

        {/* 2x2 Pure-White Persona Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {DEMO_PERSONAS.map((persona) => {
            const isSelected = persona.id === activePersona.id;
            return (
              <div
                key={persona.id}
                role="button"
                tabIndex={0}
                onClick={() => handleSelectPersona(persona)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handleSelectPersona(persona);
                  }
                }}
                className={
                  isSelected
                    ? "rounded-xl border border-emerald-600/50 ring-1 ring-emerald-600/15 bg-white p-4 text-left shadow-[0_1px_2px_rgba(0,0,0,0.04)] transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-950"
                    : "rounded-xl border border-zinc-200/90 bg-white p-4 text-left shadow-[0_1px_2px_rgba(0,0,0,0.04)] hover:border-zinc-300 hover:shadow-[0_2px_6px_rgba(0,0,0,0.05)] transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-950"
                }
              >
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-zinc-950">
                    {persona.title}
                  </h3>
                  {isSelected && (
                    <span className="inline-flex items-center rounded-full border border-emerald-200/80 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
                      Active
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-zinc-500">
                  {persona.tier} • ${persona.monthlySpendUsd}/mo •{" "}
                  {persona.inactiveLabel}
                </p>
                <p className="mt-2.5 text-xs text-zinc-600 leading-relaxed">
                  &ldquo;{persona.suggestedPrompt}&rdquo;
                </p>
                {isSelected && (
                  <div className="mt-3">
                    <button
                      type="button"
                      disabled={resolveResponse !== null}
                      onClick={(e) => {
                        e.stopPropagation();
                        handleSendPersonaPrompt(persona.suggestedPrompt);
                      }}
                      className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-[11px] font-medium text-zinc-900 hover:bg-zinc-100 hover:border-zinc-300 disabled:opacity-45 disabled:cursor-not-allowed transition-colors cursor-pointer"
                    >
                      <span>Send prompt</span>
                      <ArrowRight className="h-3 w-3" />
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {/* Dark Tabbed Engine Inspector */}
        <div className="bg-[#0c0c0e] text-zinc-100 border border-zinc-800/90 rounded-xl shadow-[0_8px_24px_rgba(9,9,11,0.08)] overflow-hidden">
          {/* Tab Strip */}
          <div className="border-b border-zinc-800/80 px-4 flex items-center gap-5 overflow-x-auto">
            {(
              [
                { id: "status", label: "Engine Status" },
                { id: "telemetry", label: "Live Telemetry JSON" },
                { id: "stripe", label: "Stripe v17 API Payload" },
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
                      ? "border-b-2 border-zinc-100 py-3 text-xs font-medium text-zinc-100 whitespace-nowrap cursor-pointer"
                      : "border-b-2 border-transparent py-3 text-xs font-medium text-zinc-400 hover:text-zinc-200 whitespace-nowrap transition-colors cursor-pointer"
                  }
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {/* Sub-bar: Status Pill + Latency */}
          <div className="border-b border-zinc-800/80 px-4 py-2.5 flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2.5">
              <span className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-200">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                Live Engine
              </span>
              <span className="rounded-full border border-amber-500/20 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-medium text-amber-400">
                Sandbox Simulated
              </span>
            </div>
            <span className="font-mono text-[11px] text-zinc-400 tabular-nums">
              {latencySummary}
            </span>
          </div>

          {/* Tab Content */}
          {inspectorTab === "status" && (
            <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-zinc-800/80 font-mono text-xs leading-relaxed">
              <div className="p-4 min-w-0">
                <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                  Classification JSON
                </div>
                <pre className="max-h-[260px] overflow-auto whitespace-pre-wrap break-words text-zinc-200">
                  {statusJsonPreview}
                </pre>
              </div>
              <div className="p-4 min-w-0">
                <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                  Stripe v17 Execution
                </div>
                <pre className="max-h-[260px] overflow-auto whitespace-pre-wrap break-words text-emerald-300/90">
                  {stripeSnippet}
                </pre>
              </div>
            </div>
          )}

          {inspectorTab === "telemetry" && (
            <div className="p-4 font-mono text-xs leading-relaxed">
              <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                POST /api/demo/start Payload
              </div>
              <pre className="max-h-[280px] overflow-auto whitespace-pre-wrap break-words text-zinc-200">
                {telemetryJsonPreview}
              </pre>
            </div>
          )}

          {inspectorTab === "stripe" && (
            <div className="divide-y divide-zinc-800/80 font-mono text-xs leading-relaxed">
              <div className="p-4">
                <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                  Python SDK v17 Mutation Preview
                </div>
                <pre className="max-h-[180px] overflow-auto whitespace-pre-wrap break-words text-emerald-300/90">
                  {stripeSnippet}
                </pre>
              </div>
              <div className="p-4">
                <div className="mb-2 text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                  Simulated /api/demo/resolve Response
                </div>
                <pre className="max-h-[180px] overflow-auto whitespace-pre-wrap break-words text-zinc-200">
                  {resolveResponse
                    ? JSON.stringify(resolveResponse, null, 2)
                    : "// Accept or decline an offer in the modal to inspect the resolved payload."}
                </pre>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Right 5 columns: #f4f4f5 bezel framing live matte #0a0a0a <ChurnModal> */}
      <div className="lg:col-span-5 lg:sticky lg:top-20 min-w-0">
        <div className="bg-[#f4f4f5] p-2.5 sm:p-3 rounded-2xl border border-zinc-200/90 shadow-[0_1px_3px_rgba(0,0,0,0.05)]">
          <div className="w-full h-[680px] rounded-xl overflow-hidden shadow-[0_12px_32px_rgba(9,9,11,0.14)]">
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
                className="w-full h-full rounded-xl border border-zinc-800 bg-[#0a0a0a]"
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
