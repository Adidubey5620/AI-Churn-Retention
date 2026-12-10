"use client";

import React from "react";
import { Loader2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type {
  ChurnIntent,
  IntentClassification,
  SuggestedAction,
} from "@/types/api";

export interface OfferCardProps {
  classification: IntentClassification;
  loadingAction: ChurnIntent | "DECLINE" | null;
  onAccept: (selectedIntent: ChurnIntent) => void;
  onDecline: () => void;
}

interface OfferCopy {
  headline: string;
  subtext: string;
  ctaLabel: string;
  loadingLabel: string;
}

function formatMonthlyPrice(price: number | null | undefined): string | null {
  if (price === null || price === undefined || !Number.isFinite(price)) {
    return null;
  }
  const formatted = Number.isInteger(price) ? String(price) : price.toFixed(2);
  return `$${formatted}/mo`;
}

function getOfferCopy(
  intent: Exclude<ChurnIntent, "PROCESS_CANCEL">,
  action: SuggestedAction
): OfferCopy {
  switch (intent) {
    case "OFFER_PAUSE": {
      const pauseMonths = action.pause_duration_months ?? 3;
      const monthLabel = pauseMonths === 1 ? "month" : "months";
      return {
        headline: `Pause your plan for ${pauseMonths} ${monthLabel}`,
        subtext: "$0 billed while paused. Your workspace and data stay safe.",
        ctaLabel: `Accept ${pauseMonths}-Month Pause`,
        loadingLabel: "Applying pause...",
      };
    }

    case "OFFER_DISCOUNT": {
      const discountPercent = action.discount_percent ?? 20;
      const discountMonths = action.discount_duration_months ?? 3;
      const monthLabel = discountMonths === 1 ? "month" : "months";
      return {
        headline: `Stay with ${discountPercent}% off for ${discountMonths} ${monthLabel}`,
        subtext: `Applied automatically to your next ${discountMonths} billing ${
          discountMonths === 1 ? "cycle" : "cycles"
        }. Cancel anytime.`,
        ctaLabel: `Apply ${discountPercent}% Discount`,
        loadingLabel: "Applying discount...",
      };
    }

    case "OFFER_DOWNSELL": {
      const planName = action.target_plan_name?.trim() || "Lite Plan";
      const formattedPrice = formatMonthlyPrice(action.target_plan_price_usd);
      return {
        headline: formattedPrice
          ? `Switch to ${planName} — ${formattedPrice}`
          : `Switch to ${planName}`,
        subtext:
          "Keep your account and data while paying only for what you use. Takes effect on your next billing cycle.",
        ctaLabel: `Switch to ${planName}`,
        loadingLabel: "Switching plan...",
      };
    }

    case "OFFER_TRIAL_EXTENSION": {
      const days = action.trial_extension_days ?? 14;
      return {
        headline: `Extend your trial by ${days} days`,
        subtext:
          "Take extra time to finish setup with $0 billed during the extension.",
        ctaLabel: `Extend Trial (+${days} Days)`,
        loadingLabel: "Extending trial...",
      };
    }
  }
}

export function OfferCard({
  classification,
  loadingAction,
  onAccept,
  onDecline,
}: OfferCardProps) {
  const isAnyBusy = loadingAction !== null;

  if (classification.intent === "PROCESS_CANCEL") {
    const isCancelLoading = loadingAction === "PROCESS_CANCEL";
    return (
      <Card className="border-zinc-800 bg-zinc-900/80 text-zinc-100 shadow-none">
        <CardHeader className="pb-2 pt-4 px-4">
          <CardTitle className="text-sm font-medium text-zinc-100 leading-snug">
            Ready to cancel your subscription
          </CardTitle>
        </CardHeader>
        <CardContent className="px-4 pb-3 text-xs text-zinc-400 leading-relaxed">
          Your plan will remain active until the end of your current billing
          period, and you will not be charged again.
        </CardContent>
        <CardFooter className="px-4 pb-4 pt-1">
          <Button
            type="button"
            disabled={isAnyBusy}
            onClick={() => onAccept("PROCESS_CANCEL")}
            className="w-full bg-zinc-100 text-zinc-950 hover:bg-white font-medium h-9 text-xs"
          >
            {isCancelLoading ? (
              <>
                <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                Processing cancellation...
              </>
            ) : (
              "Confirm Cancellation"
            )}
          </Button>
        </CardFooter>
      </Card>
    );
  }

  const primaryIntent = classification.intent;
  const primaryCopy = getOfferCopy(primaryIntent, classification.suggested_action);
  const isPrimaryLoading = loadingAction === primaryIntent;

  const altOffer = classification.alternative_offer ?? null;
  const altIntent =
    altOffer && altOffer.intent !== "PROCESS_CANCEL" ? altOffer.intent : null;
  const altCopy =
    altOffer && altIntent
      ? getOfferCopy(altIntent, altOffer.suggested_action)
      : null;
  const isAltLoading = altIntent !== null && loadingAction === altIntent;
  const isDeclineLoading = loadingAction === "DECLINE";

  return (
    <div className="space-y-2.5">
      {/* Primary Offer Card */}
      <Card className="border-zinc-800 bg-zinc-900/80 text-zinc-100 shadow-none">
        <CardHeader className="pb-2 pt-4 px-4 space-y-2">
          <Badge
            variant="outline"
            className="w-fit border-emerald-500/30 bg-emerald-500/10 text-emerald-400 text-[11px] font-medium"
          >
            Recommended
          </Badge>
          <CardTitle className="text-sm font-medium text-zinc-100 leading-snug">
            {primaryCopy.headline}
          </CardTitle>
        </CardHeader>
        <CardContent className="px-4 pb-3 text-xs text-zinc-400 leading-relaxed">
          {primaryCopy.subtext}
        </CardContent>
        <CardFooter className="px-4 pb-4 pt-1">
          <Button
            type="button"
            disabled={isAnyBusy}
            onClick={() => onAccept(primaryIntent)}
            className="w-full bg-zinc-100 text-zinc-950 hover:bg-white font-medium h-9 text-xs"
          >
            {isPrimaryLoading ? (
              <>
                <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                {primaryCopy.loadingLabel}
              </>
            ) : (
              primaryCopy.ctaLabel
            )}
          </Button>
        </CardFooter>
      </Card>

      {/* Optional Compact Alternative Offer Card */}
      {altIntent && altCopy && (
        <div className="border border-zinc-800 bg-zinc-900/60 rounded-xl p-4 space-y-3">
          <div className="space-y-1.5">
            <Badge
              variant="outline"
              className="w-fit border-zinc-700 bg-zinc-800/80 text-zinc-300 text-[11px] font-medium"
            >
              Alternative
            </Badge>
            <h4 className="text-sm font-medium text-zinc-100 leading-snug">
              {altCopy.headline}
            </h4>
            <p className="text-xs text-zinc-400 leading-relaxed">
              {altCopy.subtext}
            </p>
          </div>
          <Button
            type="button"
            variant="outline"
            disabled={isAnyBusy}
            onClick={() => onAccept(altIntent)}
            className="w-full bg-zinc-900 hover:bg-zinc-800 hover:text-zinc-100 border border-zinc-700 text-zinc-100 h-9 text-xs font-medium"
          >
            {isAltLoading ? (
              <>
                <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                {altCopy.loadingLabel}
              </>
            ) : (
              altCopy.ctaLabel
            )}
          </Button>
        </div>
      )}

      {/* Single Shared Decline Action */}
      <Button
        type="button"
        variant="outline"
        disabled={isAnyBusy}
        onClick={onDecline}
        className="w-full border-zinc-700 bg-transparent text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 h-9 text-xs"
      >
        {isDeclineLoading ? (
          <>
            <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
            Cancelling...
          </>
        ) : (
          "No thanks, cancel subscription"
        )}
      </Button>
    </div>
  );
}
