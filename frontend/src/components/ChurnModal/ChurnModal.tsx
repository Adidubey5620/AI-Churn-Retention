"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Loader2,
  Send,
  X,
} from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import {
  ApiError,
  expireSession,
  resolveSession,
  sendMessage,
  startSession,
} from "@/lib/api-client";
import type {
  ChurnIntent,
  ChurnRescueTelemetry,
  EmbedCloseReason,
  IntentClassification,
  ResolveOutcome,
  ResolveResponse,
} from "@/types/api";
import { OfferCard } from "./OfferCard";

export interface ChurnModalProps {
  telemetry: ChurnRescueTelemetry;
  onRequestClose: (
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

type ModalPhase =
  | "STARTING"
  | "CHATTING"
  | "OFFER"
  | "CONFIRMED"
  | "EXPIRED"
  | "ERROR";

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

export function ChurnModal({
  telemetry,
  onRequestClose,
  onSessionChange,
}: ChurnModalProps) {
  const [phase, setPhase] = useState<ModalPhase>("STARTING");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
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

  const beginSession = useCallback(async () => {
    setPhase("STARTING");
    setErrorMessage(null);
    setRetryTarget(null);
    setClassification(null);
    setResolution(null);
    setExchangeCount(0);
    setChipsVisible(true);
    setInputValue("");
    setMessages([]);
    hasClosedRef.current = false;

    try {
      const data = await startSession(telemetry.apiKey, startPayload());
      setSessionId(data.session_id);
      onSessionChange?.(data.session_id);
      setExchangeCount(data.exchange_count);
      setMessages([
        {
          id: `ai-start-${data.session_id}`,
          role: "assistant",
          content: data.ai_message,
        },
      ]);
      setPhase("CHATTING");
      resetInactivityTimer();
    } catch (err: unknown) {
      const msg =
        err instanceof ApiError
          ? err.detail
          : "Unable to start your cancellation session. Please try again.";
      setErrorMessage(msg);
      setRetryTarget({ kind: "start" });
      setPhase("ERROR");
    }
  }, [onSessionChange, resetInactivityTimer, startPayload, telemetry.apiKey]);

  useEffect(() => {
    let cancelled = false;

    void (async () => {
      try {
        const data = await startSession(telemetry.apiKey, startPayload());
        if (cancelled) {
          return;
        }
        setSessionId(data.session_id);
        onSessionChange?.(data.session_id);
        setExchangeCount(data.exchange_count);
        setMessages([
          {
            id: `ai-start-${data.session_id}`,
            role: "assistant",
            content: data.ai_message,
          },
        ]);
        setPhase("CHATTING");
        resetInactivityTimer();
      } catch (err: unknown) {
        if (cancelled) {
          return;
        }
        const msg =
          err instanceof ApiError
            ? err.detail
            : "Unable to start your cancellation session. Please try again.";
        setErrorMessage(msg);
        setRetryTarget({ kind: "start" });
        setPhase("ERROR");
      }
    })();

    return () => {
      cancelled = true;
      if (expiryTimerRef.current !== null) {
        clearTimeout(expiryTimerRef.current);
      }
    };
  }, [onSessionChange, resetInactivityTimer, startPayload, telemetry.apiKey]);

  useEffect(() => {
    bottomAnchorRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isSending, phase, classification]);

  useEffect(() => {
    if (phase !== "CONFIRMED" || !resolution) {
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
        onRequestClose(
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
  }, [onRequestClose, phase, resolution]);

  const handleCloseClick = useCallback(() => {
    if (hasClosedRef.current) {
      return;
    }
    hasClosedRef.current = true;

    if (
      sessionId &&
      (phase === "CHATTING" || phase === "OFFER" || phase === "ERROR")
    ) {
      void expireSession(telemetry.apiKey, sessionId).catch(() => {
        // Best-effort cleanup on user dismissal
      });
    }

    if (phase === "CONFIRMED" && resolution) {
      onRequestClose("completed", resolution.outcome, resolution.session_id);
      return;
    }

    if (phase === "EXPIRED") {
      onRequestClose("expired", undefined, sessionId ?? undefined);
      return;
    }

    onRequestClose("user_dismissed", undefined, sessionId ?? undefined);
  }, [onRequestClose, phase, resolution, sessionId, telemetry.apiKey]);

  const submitUserText = useCallback(
    async (rawText: string, appendUserBubble = true) => {
      const trimmed = rawText.trim().slice(0, MAX_CHAR_LIMIT);
      if (!trimmed || !sessionId || isSending) {
        return;
      }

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

      try {
        const res = await sendMessage(telemetry.apiKey, sessionId, {
          user_message: trimmed,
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
        }
      } finally {
        setIsSending(false);
      }
    },
    [isSending, resetInactivityTimer, sessionId, telemetry.apiKey]
  );

  const executeResolve = useCallback(
    async (
      action: ChurnIntent | "DECLINE",
      selectedIntent?: ChurnIntent
    ) => {
      if (!sessionId || loadingAction !== null) {
        return;
      }

      setLoadingAction(action);
      setErrorMessage(null);
      setRetryTarget(null);
      resetInactivityTimer();

      try {
        const payload =
          action === "DECLINE"
            ? { user_decision: "DECLINE" as const }
            : {
                user_decision: "ACCEPT" as const,
                selected_intent: selectedIntent ?? action,
              };
        const res = await resolveSession(telemetry.apiKey, sessionId, payload);
        setResolution(res);
        setCountdown(getAutoCloseSeconds(res));
        setPhase("CONFIRMED");
      } catch (err: unknown) {
        if (err instanceof ApiError && err.isExpired) {
          setPhase("EXPIRED");
        } else if (err instanceof ApiError && err.isConflict) {
          setErrorMessage(err.detail);
          setRetryTarget(
            classification ? { kind: "back_to_offer" } : { kind: "start" }
          );
          setPhase("ERROR");
        } else {
          const msg =
            err instanceof ApiError
              ? err.detail
              : "We could not complete your billing update. Please retry.";
          setErrorMessage(msg);
          setRetryTarget(
            action === "DECLINE"
              ? { kind: "resolve_decline" }
              : { kind: "resolve_accept", selectedIntent: selectedIntent ?? action }
          );
          setPhase("ERROR");
        }
      } finally {
        setLoadingAction(null);
      }
    },
    [
      classification,
      loadingAction,
      resetInactivityTimer,
      sessionId,
      telemetry.apiKey,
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
      void beginSession();
      return;
    }
    switch (retryTarget.kind) {
      case "start":
        void beginSession();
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

  const showComposer = phase === "CHATTING" || phase === "STARTING";
  const composerDisabled =
    phase !== "CHATTING" || isSending || loadingAction !== null || !sessionId;
  const showTurnOneChips =
    phase === "CHATTING" &&
    exchangeCount === 0 &&
    chipsVisible &&
    !isSending &&
    messages.length > 0;

  return (
    <div className="flex flex-col w-full h-full max-w-[520px] max-h-[720px] min-w-0 overflow-hidden rounded-xl border border-zinc-800 bg-[#0a0a0a] text-zinc-100 shadow-2xl">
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
          aria-label="Close modal"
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
                  Done
                </Button>
                <span className="text-[11px] text-zinc-500">
                  Closing automatically in {countdown}s
                </span>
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
            onClick={() => void beginSession()}
            className="bg-zinc-100 text-zinc-950 hover:bg-white h-9 px-5 text-xs font-medium"
          >
            Start Over
          </Button>
        </div>
      ) : (
        <>
          {/* Transcript Scroll Container */}
          <div className="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-3">
            {phase === "STARTING" && (
              <div className="flex items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-900 px-3.5 py-2.5 text-xs text-zinc-400 w-fit">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-zinc-400" />
                <span>Starting conversation...</span>
              </div>
            )}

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
