/**
 * Deterministic Turn-1 opening message builder.
 *
 * Mirrors backend/app/services/telemetry.py (calculate_days_inactive and
 * build_opening_message) character-for-character so the modal renders Turn 1
 * optimistically before POST /api/session/start resolves.
 */

const INACTIVE_THRESHOLD_DAYS = 14;
const MS_PER_DAY = 86_400_000;
const ISO_DATE_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;

export interface OpeningMessageInput {
  tier?: string | null | undefined;
  subscriptionStatus?: string | null | undefined;
  lastActive?: string | null | undefined;
  customContext?: Record<string, string> | null | undefined;
}

/**
 * Parse strict YYYY-MM-DD and return non-negative UTC calendar days elapsed,
 * matching backend calculate_days_inactive(). Returns null if missing/invalid.
 */
export function calculateDaysInactiveUtc(
  lastActiveDate: string
): number | null {
  const match = ISO_DATE_PATTERN.exec(lastActiveDate.trim());
  if (!match) {
    return null;
  }

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);

  const parsed = new Date(Date.UTC(year, month - 1, day));
  if (
    parsed.getUTCFullYear() !== year ||
    parsed.getUTCMonth() !== month - 1 ||
    parsed.getUTCDate() !== day
  ) {
    return null;
  }

  const now = new Date();
  const todayUtcMs = Date.UTC(
    now.getUTCFullYear(),
    now.getUTCMonth(),
    now.getUTCDate()
  );
  const diffDays = Math.floor((todayUtcMs - parsed.getTime()) / MS_PER_DAY);
  return Math.max(diffDays, 0);
}

/**
 * Generate the deterministic Turn-1 greeting in strict priority order:
 * 1. subscriptionStatus === "trialing"
 * 2. non-empty trimmed customContext.usage_note
 * 3. daysInactive > 14 (UTC calendar days)
 * 4. default active subscription tier prompt
 */
export function buildOpeningMessage(telemetry: OpeningMessageInput): string {
  if ((telemetry.subscriptionStatus ?? "").trim().toLowerCase() === "trialing") {
    return "I noticed you're still on your trial—did you run into a setup blocker, or do you just need a bit more time to evaluate?";
  }

  const usageNote = telemetry.customContext?.usage_note;
  if (typeof usageNote === "string" && usageNote.trim().length > 0) {
    return "I noticed you're only using part of your current plan—are you looking to cut down unused capacity, or did something else change?";
  }

  const daysInactive = telemetry.lastActive
    ? calculateDaysInactiveUtc(telemetry.lastActive)
    : null;
  if (daysInactive !== null && daysInactive > INACTIVE_THRESHOLD_DAYS) {
    return "I noticed you haven't logged in for a few weeks—are you wrapping up a project, taking a break, or running into something we can help with?";
  }

  const planLabel = (telemetry.tier ?? "").trim() || "subscription";
  return `Before you cancel your ${planLabel}, what's the main reason it's no longer working for you?`;
}
