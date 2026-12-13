"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Send,
  X,
} from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import {
  ApiError,
  expireDemoSession,
  expireSession,
  resolveDemoSession,
  resolveSession,
  sendDemoMessage,
  sendMessage,
  startDemoSession,
  startSession,
} from "@/lib/api-client";
import { buildOpeningMessage } from "@/lib/opening-message";
import { buildSimulatedStripeSnippet } from "@/lib/stripe-preview";
import type {
  ChurnIntent,
  ChurnModalTransport,
  ChurnRescueTelemetry,
  EmbedCloseReason,
  IntentClassification,
  PlaygroundLifecycleEvent,
  ResolveOutcome,
  ResolveResponse,
  SuggestedAction,
} from "@/types/api";
import { OfferCard } from "./OfferCard";

export interface ChurnModalProps {
  telemetry: ChurnRescueTelemetry;
  transport?: ChurnModalTransport;
  parentDismissCount?: number;
  externalPrompt?: { id: number; text: string } | null;
  onLifecycleEvent?: (event: PlaygroundLifecycleEvent) => void;
  onResetRequest?: () => void;
  onRequestClose?: (
    reason: EmbedCloseReason,
    outcome?: ResolveOutcome,
    sessionId?: string
  ) => void;
  onSessionChange?: (sessionId: string | null) => void;
}

interface ChatMessage {
  id: string;
  role: "assistant" | "user";
  content: string;
}

type ModalPhase = "CHATTING" | "OFFER" | "CONFIRMED" | "EXPIRED" | "ERROR";

const MAX_CHAR_LIMIT = 2000;
const CHAR_COUNTER_THRESHOLD = 1500;
const SESSION_TIMEOUT_MS = 15 * 60 * 1000;
const AUTO_CLOSE_SECONDS = 3;
const TRIAL_ONBOARDING_AUTO_CLOSE_SECONDS = 10;

const TURN_ONE_CHIPS: readonly string[] = [
  "Taking a temporary break",
  "Paying for unused tokens / seats",
  "Too expensive for our budget",
  "Haven't finished setting up",
];

function formatPlanBadge(tier: string, monthlySpendUsd: number): string | null {
  const trimmedTier = tier.trim();
  if (!trimmedTier && !Number.isFinite(monthlySpendUsd)) {
    return null;
  }

  const normalizedTier = trimmedTier
    ? `${trimmedTier.charAt(0).toUpperCase()}${trimmedTier.slice(1)}`
    : "";
  const tierLabel = normalizedTier
    ? /plan$/i.test(normalizedTier)
      ? normalizedTier
      : `${normalizedTier} Plan`
    : "";

  const spendLabel = Number.isFinite(monthlySpendUsd)
    ? `$${Number.isInteger(monthlySpendUsd) ? monthlySpendUsd : monthlySpendUsd.toFixed(2)}/mo`
    : "";

  if (tierLabel && spendLabel) {
    return `${tierLabel} • ${spendLabel}`;
  }
  return tierLabel || spendLabel || null;
}

function getOutcomeHeadline(outcome: ResolveOutcome): string {
  switch (outcome) {
    case "PAUSED":
      return "Subscription Paused";
    case "DISCOUNTED":
      return "Discount Applied";
    case "DOWNGRADED":
      return "Plan Updated";
    case "TRIAL_EXTENDED":
      return "Trial Extended";
    case "CANCELLED":
      return "Subscription Cancelled";
  }
}

function getSafeHttpUrl(rawUrl: string | null | undefined): string | null {
  const trimmed = rawUrl?.trim();
  if (!trimmed) {
    return null;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return parsed.toString();
    }
  } catch {
    return null;
  }
  return null;
}

function getAutoCloseSeconds(res: ResolveResponse): number {
  if (
    res.outcome === "TRIAL_EXTENDED" &&
    getSafeHttpUrl(res.onboarding_url) !== null
  ) {
    return TRIAL_ONBOARDING_AUTO_CLOSE_SECONDS;
  }
  return AUTO_CLOSE_SECONDS;
}

function findSuggestedActionForIntent(
  classification: IntentClassification | null,
  intent: ChurnIntent
): SuggestedAction | null {
  if (!classification) {
    return null;
  }
  if (classification.intent === intent) {
    return classification.suggested_action;
  }
  if (classification.alternative_offer?.intent === intent) {
    return classification.alternative_offer.suggested_action;
  }
  return null;
}

export function ChurnModal({
  telemetry,
  transport = "embed",
  parentDismissCount = 0,
  externalPrompt = null,
  onLifecycleEvent,
  onResetRequest,
  onRequestClose,
  onSessionChange,
}: ChurnModalProps) {
  const [phase, setPhase] = useState<ModalPhase>("CHATTING");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>(() => [
    {
      id: "ai-turn1-1",
      role: "assistant",
      content: buildOpeningMessage(telemetry),
    },
  ]);
  const [exchangeCount, setExchangeCount] = useState<number>(0);
  const [chipsVisible, setChipsVisible] = useState<boolean>(true);
  const [inputValue, setInputValue] = useState<string>("");
  const [isSending, setIsSending] = useState<boolean>(false);
  const [classification, setClassification] =
    useState<IntentClassification | null>(null);
  const [loadingAction, setLoadingAction] = useState<
    ChurnIntent | "DECLINE" | null
  >(null);
  const [resolution, setResolution] = useState<ResolveResponse | null>(null);
  const [countdown, setCountdown] = useState<number>(AUTO_CLOSE_SECONDS);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [retryTarget, setRetryTarget] = useState<
    | { kind: "start" }
    | { kind: "message"; text: string }
    | { kind: "resolve_accept"; selectedIntent: ChurnIntent }
    | { kind: "resolve_decline" }
    | { kind: "back_to_offer" }
    | null
  >(null);

  const bottomAnchorRef = useRef<HTMLDivElement | null>(null);
  const expiryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hasClosedRef = useRef<boolean>(false);
  const runIdRef = useRef<number>(1);
  const startPromiseRef = useRef<Promise<string | null> | null>(null);
  const dismissedRunsRef = useRef<Set<number>>(new Set());
  const completedRunsRef = useRef<Set<number>>(new Set());
  const handledParentDismissRef = useRef<number>(0);
  const lastExternalPromptIdRef = useRef<number | null>(null);
  const onLifecycleEventRef = useRef(onLifecycleEvent);

  useEffect(() => {
    onLifecycleEventRef.current = onLifecycleEvent;
  }, [onLifecycleEvent]);

  const emitLifecycle = useCallback((event: PlaygroundLifecycleEvent) => {
    onLifecycleEventRef.current?.(event);
  }, []);

  const expireSessionByTransport = useCallback(
    (sid: string) => {
      const promise =
        transport === "playground"
          ? expireDemoSession(sid)
          : expireSession(telemetry.apiKey, sid);
      void promise.catch(() => {
        // Best-effort cleanup on dismissal or stale start
      });
    },
    [telemetry.apiKey, transport]
  );

  const planBadge = formatPlanBadge(telemetry.tier, telemetry.monthlySpendUsd);

  const resetInactivityTimer = useCallback(() => {
    if (expiryTimerRef.current !== null) {
      clearTimeout(expiryTimerRef.current);
    }
    expiryTimerRef.current = setTimeout(() => {
      setPhase((current) => {
        if (current === "CHATTING" || current === "OFFER") {
          return "EXPIRED";
        }
        return current;
      });
    }, SESSION_TIMEOUT_MS);
  }, []);

  const startPayload = useCallback(() => {
    return {
      stripe_customer_id: telemetry.stripeCustomerId,
      subscription_tier: telemetry.tier,
      ...(telemetry.subscriptionStatus
        ? { subscription_status: telemetry.subscriptionStatus }
        : {}),
      last_active_date: telemetry.lastActive,
      monthly_spend_usd: telemetry.monthlySpendUsd,
      ...(telemetry.customContext
        ? { custom_context: telemetry.customContext }
        : {}),
    };
  }, [telemetry]);

  const launchBackgroundStart = useCallback(
    (runId: number, isCancelled?: () => boolean): Promise<string | null> => {
      const startedAt = performance.now();
      const promise = (async (): Promise<string | null> => {
        try {
          const payload = startPayload();
          const data =
            transport === "playground"
              ? await startDemoSession(payload)
              : await startSession(telemetry.apiKey, payload);
          const wasDismissed = dismissedRunsRef.current.has(runId);
          const isStale = runId !== runIdRef.current;

          if (wasDismissed || isStale) {
            if (!completedRunsRef.current.has(runId)) {
              expireSessionByTransport(data.session_id);
            }
            return null;
          }

          if (isCancelled?.()) {
            return null;
          }

          setSessionId(data.session_id);
          onSessionChange?.(data.session_id);
          setExchangeCount(data.exchange_count);
          emitLifecycle({
            type: "SESSION_STARTED",
            sessionId: data.session_id,
            latencyMs: Math.round(performance.now() - startedAt),
          });
          return data.session_id;
        } catch (err: unknown) {
          if (
            isCancelled?.() ||
            runId !== runIdRef.current ||
            dismissedRunsRef.current.has(runId)
          ) {
            return null;
          }
          setSessionId(null);
          onSessionChange?.(null);
          const msg =
            err instanceof ApiError
              ? err.detail
              : "Unable to start your cancellation session. Please try again.";
          setErrorMessage(msg);
          setRetryTarget({ kind: "start" });
          setPhase("ERROR");
          emitLifecycle({ type: "SESSION_ERROR", message: msg });
          return null;
        }
      })();

      startPromiseRef.current = promise;
      return promise;
    },
    [
      emitLifecycle,
      expireSessionByTransport,
      onSessionChange,
      startPayload,
      telemetry.apiKey,
      transport,
    ]
  );

  const beginSession = useCallback(() => {
    const nextRunId = ++runIdRef.current;
    const openingMessage = buildOpeningMessage(telemetry);
    hasClosedRef.current = false;
    onSessionChange?.(null);
    setSessionId(null);
    setErrorMessage(null);
    setRetryTarget(null);
    setClassification(null);
    setLoadingAction(null);
    setIsSending(false);
    setResolution(null);
    setCountdown(AUTO_CLOSE_SECONDS);
    setExchangeCount(0);
    setChipsVisible(true);
    setInputValue("");
    setMessages([
      {
        id: `ai-turn1-${nextRunId}`,
        role: "assistant",
        content: openingMessage,
      },
    ]);
    setPhase("CHATTING");
    emitLifecycle({
      type: "TURN_1_RENDERED",
      openingMessage,
      latencyMs: 0,
    });
    resetInactivityTimer();
    void launchBackgroundStart(nextRunId);
  }, [
    emitLifecycle,
    launchBackgroundStart,
    onSessionChange,
    resetInactivityTimer,
    telemetry,
  ]);

  useEffect(() => {
    let cancelled = false;
    const initialRunId = runIdRef.current;
    emitLifecycle({
      type: "TURN_1_RENDERED",
      openingMessage: buildOpeningMessage(telemetry),
      latencyMs: 0,
    });
    resetInactivityTimer();
    void launchBackgroundStart(initialRunId, () => cancelled);

    return () => {
      cancelled = true;
      if (expiryTimerRef.current !== null) {
        clearTimeout(expiryTimerRef.current);
      }
    };
  }, [
    emitLifecycle,
    launchBackgroundStart,
    resetInactivityTimer,
    telemetry,
  ]);

  useEffect(() => {
    if (transport === "playground") {
      return;
    }
    bottomAnchorRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isSending, phase, classification, transport]);

  useEffect(() => {
    if (transport === "playground" && messages.length > 1) {
      bottomAnchorRef.current?.scrollIntoView({
        behavior: "smooth",
        block: "nearest",
      });
    }
  }, [messages.length, isSending, phase, classification, transport]);

  useEffect(() => {
    if (transport === "playground" || phase !== "CONFIRMED" || !resolution) {
      return;
    }

    const intervalId = setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          clearInterval(intervalId);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);

    const closeSeconds = getAutoCloseSeconds(resolution);
    const closeTimer = setTimeout(() => {
      if (!hasClosedRef.current) {
        hasClosedRef.current = true;
        onRequestClose?.(
          "completed",
          resolution.outcome,
          resolution.session_id
        );
      }
    }, closeSeconds * 1000);

    return () => {
      clearInterval(intervalId);
      clearTimeout(closeTimer);
    };
  }, [onRequestClose, phase, resolution, transport]);

  const markDismissedAndExpire = useCallback(() => {
    if (hasClosedRef.current) {
      return;
    }
    hasClosedRef.current = true;
    const activeRunId = runIdRef.current;

    if (phase !== "CONFIRMED" && phase !== "EXPIRED") {
      dismissedRunsRef.current.add(activeRunId);
      if (sessionId) {
        expireSessionByTransport(sessionId);
      }
    }
  }, [expireSessionByTransport, phase, sessionId]);

  useEffect(() => {
    if (parentDismissCount > handledParentDismissRef.current) {
      handledParentDismissRef.current = parentDismissCount;
      markDismissedAndExpire();
    }
  }, [markDismissedAndExpire, parentDismissCount]);

  const handleCloseClick = useCallback(() => {
    if (transport === "playground") {
      if (!hasClosedRef.current) {
        markDismissedAndExpire();
      }
      if (onResetRequest) {
        onResetRequest();
      } else {
        beginSession();
      }
      return;
    }

    if (hasClosedRef.current) {
      return;
    }
    markDismissedAndExpire();

    if (phase === "CONFIRMED" && resolution) {
      onRequestClose?.("completed", resolution.outcome, resolution.session_id);
      return;
    }

    if (phase === "EXPIRED") {
      onRequestClose?.("expired", undefined, sessionId ?? undefined);
      return;
    }

    onRequestClose?.("user_dismissed", undefined, sessionId ?? undefined);
  }, [
    beginSession,
    markDismissedAndExpire,
    onRequestClose,
    onResetRequest,
    phase,
    resolution,
    sessionId,
    transport,
  ]);

  const submitUserText = useCallback(
    async (rawText: string, appendUserBubble = true) => {
      const trimmed = rawText.trim().slice(0, MAX_CHAR_LIMIT);
      if (!trimmed || isSending) {
        return;
      }

      const activeRunId = runIdRef.current;
      setChipsVisible(false);
      setErrorMessage(null);
      setRetryTarget(null);

      if (appendUserBubble) {
        setMessages((prev) => [
          ...prev,
          {
            id: `user-${Date.now()}-${prev.length}`,
            role: "user",
            content: trimmed,
          },
        ]);
        setInputValue("");
      }

      setIsSending(true);
      resetInactivityTimer();
      emitLifecycle({ type: "MESSAGE_SENT", userMessage: trimmed });
      const msgStartedAt = performance.now();

      try {
        let activeSessionId = sessionId;
        if (!activeSessionId && startPromiseRef.current) {
          activeSessionId = await startPromiseRef.current;
        }

        if (
          activeRunId !== runIdRef.current ||
          dismissedRunsRef.current.has(activeRunId)
        ) {
          return;
        }

        if (!activeSessionId) {
          // /start failed (e.g. 403 or network error); ERROR phase is already active
          return;
        }

        const res =
          transport === "playground"
            ? await sendDemoMessage(activeSessionId, { user_message: trimmed })
            : await sendMessage(telemetry.apiKey, activeSessionId, {
                user_message: trimmed,
              });

        if (
          activeRunId !== runIdRef.current ||
          dismissedRunsRef.current.has(activeRunId)
        ) {
          return;
        }

        emitLifecycle({
          type: "MESSAGE_RECEIVED",
          intentClassified: res.intent_classified,
          classification: res.classification ?? null,
          exchangeCount: res.exchange_count,
          latencyMs: Math.round(performance.now() - msgStartedAt),
        });

        setExchangeCount(res.exchange_count);
        setMessages((prev) => [
          ...prev,
          {
            id: `ai-${res.exchange_count}-${Date.now()}`,
            role: "assistant",
            content: res.ai_message,
          },
        ]);

        if (res.session_status === "EXPIRED") {
          setPhase("EXPIRED");
        } else if (res.intent_classified && res.classification) {
          setClassification(res.classification);
          setPhase("OFFER");
        } else {
          setPhase("CHATTING");
        }
      } catch (err: unknown) {
        if (
          activeRunId !== runIdRef.current ||
          dismissedRunsRef.current.has(activeRunId)
        ) {
          return;
        }
        if (err instanceof ApiError && err.isExpired) {
          setPhase("EXPIRED");
        } else {
          const msg =
            err instanceof ApiError
              ? err.detail
              : "Something went wrong sending your message.";
          setErrorMessage(msg);
          setRetryTarget({ kind: "message", text: trimmed });
          setPhase("ERROR");
          emitLifecycle({ type: "SESSION_ERROR", message: msg });
        }
      } finally {
        if (activeRunId === runIdRef.current) {
          setIsSending(false);
        }
      }
    },
    [
      emitLifecycle,
      isSending,
      resetInactivityTimer,
      sessionId,
      telemetry.apiKey,
      transport,
    ]
  );

  const submitUserTextRef = useRef(submitUserText);
  useEffect(() => {
    submitUserTextRef.current = submitUserText;
  }, [submitUserText]);

  useEffect(() => {
    if (
      !externalPrompt ||
      externalPrompt.id === lastExternalPromptIdRef.current
    ) {
      return;
    }
    lastExternalPromptIdRef.current = externalPrompt.id;
    const promptText = externalPrompt.text;
    const timerId = window.setTimeout(() => {
      void submitUserTextRef.current(promptText);
    }, 0);
    return () => {
      window.clearTimeout(timerId);
    };
  }, [externalPrompt]);

  const executeResolve = useCallback(
    async (
      action: ChurnIntent | "DECLINE",
      selectedIntent?: ChurnIntent
    ) => {
      if (loadingAction !== null) {
        return;
      }

      const activeRunId = runIdRef.current;
      let activeSessionId = sessionId;
      if (!activeSessionId && startPromiseRef.current) {
        activeSessionId = await startPromiseRef.current;
      }
      if (!activeSessionId || activeRunId !== runIdRef.current) {
        return;
      }

      setLoadingAction(action);
      setErrorMessage(null);
      setRetryTarget(null);
      resetInactivityTimer();
      const resolveStartedAt = performance.now();

      const resolvedIntent: ChurnIntent =
        action === "DECLINE"
          ? (classification?.intent ?? "PROCESS_CANCEL")
          : (selectedIntent ?? action);
      const decision = action === "DECLINE" ? ("DECLINE" as const) : ("ACCEPT" as const);
      const chosenAction = findSuggestedActionForIntent(
        classification,
        resolvedIntent
      );

      try {
        const res =
          transport === "playground"
            ? await resolveDemoSession(activeSessionId, {
                user_decision: decision,
                ...(action !== "DECLINE"
                  ? { selected_intent: resolvedIntent }
                  : {}),
                ...(chosenAction ? { suggested_action: chosenAction } : {}),
              })
            : await resolveSession(
                telemetry.apiKey,
                activeSessionId,
                action === "DECLINE"
                  ? { user_decision: "DECLINE" }
                  : {
                      user_decision: "ACCEPT",
                      selected_intent: resolvedIntent,
                    }
              );
        if (activeRunId !== runIdRef.current) {
          return;
        }
        completedRunsRef.current.add(activeRunId);
        setResolution(res);
        setCountdown(getAutoCloseSeconds(res));
        setPhase("CONFIRMED");
        emitLifecycle({
          type: "OFFER_RESOLVED",
          decision,
          selectedIntent: resolvedIntent,
          resolveResponse: res,
          stripeSnippet: buildSimulatedStripeSnippet(
            decision,
            resolvedIntent,
            chosenAction,
            res.stripe_subscription_id
          ),
          latencyMs: Math.round(performance.now() - resolveStartedAt),
        });
      } catch (err: unknown) {
        if (activeRunId !== runIdRef.current) {
          return;
        }
        if (err instanceof ApiError && err.isExpired) {
          setPhase("EXPIRED");
        } else if (err instanceof ApiError && err.isConflict) {
          setErrorMessage(err.detail);
          setRetryTarget(
            classification ? { kind: "back_to_offer" } : { kind: "start" }
          );
          setPhase("ERROR");
          emitLifecycle({ type: "SESSION_ERROR", message: err.detail });
        } else {
          const msg =
            err instanceof ApiError
              ? err.detail
              : "We could not complete your billing update. Please retry.";
          setErrorMessage(msg);
          setRetryTarget(
            action === "DECLINE"
              ? { kind: "resolve_decline" }
              : {
                  kind: "resolve_accept",
                  selectedIntent: selectedIntent ?? action,
                }
          );
          setPhase("ERROR");
          emitLifecycle({ type: "SESSION_ERROR", message: msg });
        }
      } finally {
        if (activeRunId === runIdRef.current) {
          setLoadingAction(null);
        }
      }
    },
    [
      classification,
      emitLifecycle,
      loadingAction,
      resetInactivityTimer,
      sessionId,
      telemetry.apiKey,
      transport,
    ]
  );

  const handleAccept = useCallback(
    (selectedIntent: ChurnIntent) => {
      void executeResolve(selectedIntent, selectedIntent);
    },
    [executeResolve]
  );

  const handleDecline = useCallback(() => {
    void executeResolve("DECLINE");
  }, [executeResolve]);

  const handleRetry = useCallback(() => {
    if (!retryTarget) {
      beginSession();
      return;
    }
    switch (retryTarget.kind) {
      case "start":
        beginSession();
        break;
      case "message":
        setPhase("CHATTING");
        void submitUserText(retryTarget.text, false);
        break;
      case "resolve_accept":
        setPhase("OFFER");
        void executeResolve(
          retryTarget.selectedIntent,
          retryTarget.selectedIntent
        );
        break;
      case "resolve_decline":
        setPhase("OFFER");
        void executeResolve("DECLINE");
        break;
      case "back_to_offer":
        setErrorMessage(null);
        setRetryTarget(null);
        setPhase("OFFER");
        break;
    }
  }, [beginSession, executeResolve, retryTarget, submitUserText]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void submitUserText(inputValue);
    }
  };

  const showComposer = phase === "CHATTING";
  const composerDisabled =
    phase !== "CHATTING" || isSending || loadingAction !== null;
  const showTurnOneChips =
    phase === "CHATTING" &&
    exchangeCount === 0 &&
    chipsVisible &&
    !isSending &&
    messages.length > 0;

  const rootContainerClass =
    transport === "playground"
      ? "flex flex-col w-full h-full max-h-[510px] min-w-0 overflow-hidden rounded-xl border border-zinc-800/90 bg-[#0a0a0a] text-zinc-100 shadow-xl"
      : "flex flex-col w-full h-full max-w-[520px] max-h-[720px] min-w-0 overflow-hidden rounded-xl border border-zinc-800 bg-[#0a0a0a] text-zinc-100 shadow-2xl";

  return (
    <div className={rootContainerClass}>
      {/* Header */}
      <header className="shrink-0 border-b border-zinc-800 px-4 py-3 flex items-center justify-between gap-3 bg-[#0a0a0a]">
        <div className="flex items-center gap-2.5 min-w-0 flex-wrap">
          <h2 className="text-sm font-semibold tracking-tight text-zinc-100">
            Before you go
          </h2>
          {planBadge && (
            <Badge
              variant="secondary"
              className="bg-zinc-900 border border-zinc-800 text-zinc-300 font-normal text-[11px] truncate max-w-[230px]"
            >
              {planBadge}
            </Badge>
          )}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={
            transport === "playground" ? "Reset demo" : "Close modal"
          }
          onClick={handleCloseClick}
          className="h-7 w-7 shrink-0 text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900"
        >
          <X className="h-4 w-4" />
        </Button>
      </header>

      {/* Body */}
      {phase === "CONFIRMED" && resolution ? (
        (() => {
          const onboardingHref =
            resolution.outcome === "TRIAL_EXTENDED"
              ? getSafeHttpUrl(resolution.onboarding_url)
              : null;
          return (
            <div className="flex-1 min-h-0 overflow-y-auto flex flex-col items-center justify-center text-center px-6 py-10 gap-4">
              <div className="flex h-11 w-11 items-center justify-center rounded-full border border-emerald-500/30 bg-emerald-500/10">
                <CheckCircle2 className="h-5 w-5 text-emerald-500" />
              </div>
              <div className="space-y-1.5 max-w-sm">
                <h3 className="text-base font-semibold text-zinc-100">
                  {getOutcomeHeadline(resolution.outcome)}
                </h3>
                <p className="text-xs text-zinc-400 leading-relaxed">
                  {resolution.confirmation_message}
                </p>
              </div>
              <div className="flex flex-col items-center gap-2.5 w-full max-w-[260px] pt-2">
                {onboardingHref && (
                  <a
                    href={onboardingHref}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-md border border-emerald-500/40 bg-emerald-500/15 px-3 h-9 text-xs font-medium text-emerald-300 transition-colors hover:bg-emerald-500/25 hover:text-emerald-200"
                  >
                    <span>Open Setup Guide / Book Onboarding</span>
                    <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                  </a>
                )}
                <Button
                  type="button"
                  onClick={handleCloseClick}
                  className="w-full bg-zinc-100 text-zinc-950 hover:bg-white h-9 text-xs font-medium"
                >
                  {transport === "playground" ? "Run another scenario" : "Done"}
                </Button>
                {transport !== "playground" && (
                  <span className="text-[11px] text-zinc-500">
                    Closing automatically in {countdown}s
                  </span>
                )}
              </div>
            </div>
          );
        })()
      ) : phase === "EXPIRED" ? (
        <div className="flex-1 min-h-0 overflow-y-auto flex flex-col items-center justify-center text-center px-6 py-10 gap-4">
          <div className="flex h-11 w-11 items-center justify-center rounded-full border border-zinc-800 bg-zinc-900">
            <Clock className="h-5 w-5 text-zinc-400" />
          </div>
          <div className="space-y-1.5 max-w-sm">
            <h3 className="text-base font-semibold text-zinc-100">
              Session expired
            </h3>
            <p className="text-xs text-zinc-400 leading-relaxed">
              This cancellation session timed out due to inactivity. Start a
              fresh session to continue.
            </p>
          </div>
          <Button
            type="button"
            onClick={beginSession}
            className="bg-zinc-100 text-zinc-950 hover:bg-white h-9 px-5 text-xs font-medium"
          >
            Start Over
          </Button>
        </div>
      ) : (
        <>
          {/* Transcript Scroll Container */}
          <div className="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-3">
            {messages.map((msg) =>
              msg.role === "assistant" ? (
                <div key={msg.id} className="flex justify-start">
                  <div className="max-w-[85%] rounded-xl rounded-tl-sm border border-zinc-800 bg-zinc-900 px-3.5 py-2.5 text-xs leading-relaxed text-zinc-100">
                    {msg.content}
                  </div>
                </div>
              ) : (
                <div key={msg.id} className="flex justify-end">
                  <div className="max-w-[85%] rounded-xl rounded-tr-sm bg-blue-600 px-3.5 py-2.5 text-xs leading-relaxed text-white">
                    {msg.content}
                  </div>
                </div>
              )
            )}

            {isSending && (
              <div className="flex justify-start">
                <div
                  aria-label="Assistant is typing"
                  className="flex items-center gap-1.5 rounded-xl rounded-tl-sm border border-zinc-800 bg-zinc-900 px-4 py-3"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-zinc-400 animate-bounce [animation-delay:-0.3s]" />
                  <span className="h-1.5 w-1.5 rounded-full bg-zinc-400 animate-bounce [animation-delay:-0.15s]" />
                  <span className="h-1.5 w-1.5 rounded-full bg-zinc-400 animate-bounce" />
                </div>
              </div>
            )}

            {phase === "OFFER" && classification && (
              <div className="pt-1">
                <OfferCard
                  classification={classification}
                  loadingAction={loadingAction}
                  onAccept={handleAccept}
                  onDecline={handleDecline}
                />
              </div>
            )}

            {phase === "ERROR" && errorMessage && (
              <Alert
                variant="destructive"
                className="border-red-900/60 bg-red-950/30 text-zinc-100"
              >
                <AlertCircle className="h-4 w-4 text-red-400" />
                <AlertTitle className="text-xs font-medium text-red-200">
                  Something went wrong
                </AlertTitle>
                <AlertDescription className="text-xs text-zinc-300 mt-1 space-y-2.5">
                  <p>{errorMessage}</p>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={handleRetry}
                    className="h-7 border-zinc-700 bg-zinc-900 text-zinc-100 hover:bg-zinc-800 text-xs"
                  >
                    {retryTarget?.kind === "back_to_offer" ? "Back" : "Retry"}
                  </Button>
                </AlertDescription>
              </Alert>
            )}

            <div ref={bottomAnchorRef} />
          </div>

          {/* Turn-1 Quick-Reply Chips */}
          {showTurnOneChips && (
            <div className="shrink-0 px-4 pb-2.5 pt-1 flex flex-wrap gap-1.5 bg-[#0a0a0a]">
              {TURN_ONE_CHIPS.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  onClick={() => void submitUserText(chip)}
                  className="rounded-full border border-zinc-800 bg-zinc-900/90 px-3 py-1 text-[11px] text-zinc-300 transition-colors hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100 cursor-pointer"
                >
                  {chip}
                </button>
              ))}
            </div>
          )}

          {/* Sticky Composer — hidden during OfferCard, Confirmation, Expired, and Error */}
          {showComposer && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void submitUserText(inputValue);
              }}
              className="shrink-0 border-t border-zinc-800 bg-[#0a0a0a] p-3 space-y-1.5"
            >
              <div className="flex items-end gap-2">
                <Textarea
                  value={inputValue}
                  onChange={(e) =>
                    setInputValue(e.target.value.slice(0, MAX_CHAR_LIMIT))
                  }
                  onKeyDown={handleKeyDown}
                  disabled={composerDisabled}
                  maxLength={MAX_CHAR_LIMIT}
                  rows={2}
                  placeholder="Share your reason in your own words..."
                  className="min-h-[44px] max-h-[110px] resize-none border-zinc-800 bg-zinc-900/80 text-xs text-zinc-100 placeholder:text-zinc-500 focus-visible:ring-zinc-700"
                />
                <Button
                  type="submit"
                  size="icon"
                  disabled={composerDisabled || inputValue.trim().length === 0}
                  aria-label="Send message"
                  className="h-10 w-10 shrink-0 bg-zinc-100 text-zinc-950 hover:bg-white disabled:opacity-40"
                >
                  <Send className="h-4 w-4" />
                </Button>
              </div>
              {inputValue.length > CHAR_COUNTER_THRESHOLD && (
                <div className="flex justify-end">
                  <span className="text-[10px] text-zinc-500 tabular-nums">
                    {inputValue.length}/{MAX_CHAR_LIMIT}
                  </span>
                </div>
              )}
            </form>
          )}
        </>
      )}
    </div>
  );
}
