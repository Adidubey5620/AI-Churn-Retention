"use client";

import React from "react";
import { Loader2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import type { IntentClassification, UserDecision } from "@/types/api";

export interface OfferCardProps {
  classification: IntentClassification;
  isResolving: boolean;
  pendingDecision: UserDecision | null;
  onDecision: (decision: UserDecision) => void;
}

export function OfferCard({
  classification,
  isResolving,
  pendingDecision,
  onDecision,
}: OfferCardProps) {
  const { intent, suggested_action } = classification;

  switch (intent) {
    case "OFFER_PAUSE": {
      const pauseMonths = suggested_action.pause_duration_months ?? 3;
      const monthLabel = pauseMonths === 1 ? "month" : "months";

      return (
        <Card className="border-zinc-800 bg-zinc-900/80 text-zinc-100 shadow-none">
          <CardHeader className="pb-2 pt-4 px-4 space-y-2">
            <Badge
              variant="outline"
              className="w-fit border-emerald-500/30 bg-emerald-500/10 text-emerald-400 text-[11px] font-medium"
            >
              Recommended
            </Badge>
            <CardTitle className="text-sm font-medium text-zinc-100 leading-snug">
              Pause your plan for {pauseMonths} {monthLabel}
            </CardTitle>
          </CardHeader>
          <CardContent className="px-4 pb-3 text-xs text-zinc-400 leading-relaxed">
            $0 billed while paused. Your workspace and data stay safe.
          </CardContent>
          <CardFooter className="flex flex-col gap-2 px-4 pb-4 pt-1">
            <Button
              type="button"
              disabled={isResolving}
              onClick={() => onDecision("ACCEPT")}
              className="w-full bg-zinc-100 text-zinc-950 hover:bg-white font-medium h-9 text-xs"
            >
              {isResolving && pendingDecision === "ACCEPT" ? (
                <>
                  <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                  Applying pause...
                </>
              ) : (
                `Accept ${pauseMonths}-Month Pause`
              )}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={isResolving}
              onClick={() => onDecision("DECLINE")}
              className="w-full border-zinc-700 bg-transparent text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 h-9 text-xs"
            >
              {isResolving && pendingDecision === "DECLINE" ? (
                <>
                  <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                  Cancelling...
                </>
              ) : (
                "No thanks, cancel subscription"
              )}
            </Button>
          </CardFooter>
        </Card>
      );
    }

    case "OFFER_DISCOUNT": {
      const discountPercent = suggested_action.discount_percent ?? 20;
      const discountMonths = suggested_action.discount_duration_months ?? 3;
      const monthLabel = discountMonths === 1 ? "month" : "months";

      return (
        <Card className="border-zinc-800 bg-zinc-900/80 text-zinc-100 shadow-none">
          <CardHeader className="pb-2 pt-4 px-4 space-y-2">
            <Badge
              variant="outline"
              className="w-fit border-emerald-500/30 bg-emerald-500/10 text-emerald-400 text-[11px] font-medium"
            >
              Recommended
            </Badge>
            <CardTitle className="text-sm font-medium text-zinc-100 leading-snug">
              Stay with {discountPercent}% off for {discountMonths} {monthLabel}
            </CardTitle>
          </CardHeader>
          <CardContent className="px-4 pb-3 text-xs text-zinc-400 leading-relaxed">
            Applied automatically to your next {discountMonths} billing{" "}
            {discountMonths === 1 ? "cycle" : "cycles"}. Cancel anytime.
          </CardContent>
          <CardFooter className="flex flex-col gap-2 px-4 pb-4 pt-1">
            <Button
              type="button"
              disabled={isResolving}
              onClick={() => onDecision("ACCEPT")}
              className="w-full bg-zinc-100 text-zinc-950 hover:bg-white font-medium h-9 text-xs"
            >
              {isResolving && pendingDecision === "ACCEPT" ? (
                <>
                  <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                  Applying discount...
                </>
              ) : (
                `Apply ${discountPercent}% Discount`
              )}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={isResolving}
              onClick={() => onDecision("DECLINE")}
              className="w-full border-zinc-700 bg-transparent text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 h-9 text-xs"
            >
              {isResolving && pendingDecision === "DECLINE" ? (
                <>
                  <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                  Cancelling...
                </>
              ) : (
                "No thanks, cancel subscription"
              )}
            </Button>
          </CardFooter>
        </Card>
      );
    }

    case "PROCESS_CANCEL": {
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
              disabled={isResolving}
              onClick={() => onDecision("ACCEPT")}
              className="w-full bg-zinc-100 text-zinc-950 hover:bg-white font-medium h-9 text-xs"
            >
              {isResolving ? (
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
  }
}
