import type { ChurnIntent, IntentClassification } from "@/types/api";

export interface FounderSummary {
  id: string;
  clerk_user_id: string;
  email: string;
  full_name: string | null;
  role: string;
}

export interface TenantAuthSummary {
  id: string;
  company_name: string;
  api_key_prefix: string | null;
  signing_secret_prefix: string | null;
  require_signed_customer_tokens: boolean;
  allowed_origins: string[];
  stripe_connect_status: string;
  billing_status: string;
}

export interface AuthMeResponse {
  provisioned: boolean;
  clerk_user_id: string;
  founder: FounderSummary | null;
  tenant: TenantAuthSummary | null;
}

export interface WorkspaceCreatePayload {
  company_name: string;
  allowed_origin?: string | null;
}

export interface WorkspaceCreateResponse {
  provisioned: true;
  founder: FounderSummary;
  tenant: TenantAuthSummary;
  api_key: string;
  signing_secret: string;
}

export interface PausePolicy {
  max_months: number;
}

export interface DiscountPolicy {
  max_percent: number;
  max_months: number;
}

export interface TrialExtensionPolicy {
  min_days: number;
  max_days: number;
}

export type RetentionOfferIntent = Exclude<ChurnIntent, "PROCESS_CANCEL">;

export interface TenantOfferPolicy {
  allowed_intents: ChurnIntent[];
  allow_alternative_offer: boolean;
  pause: PausePolicy;
  discount: DiscountPolicy;
  trial_extension: TrialExtensionPolicy;
}

export interface PortalOfferPolicyUpdatePayload {
  lite_price_id: string | null;
  lite_plan_name: string | null;
  lite_plan_price_usd: number | null;
  onboarding_url: string | null;
  max_trial_extension_days?: number;
  offer_policy: TenantOfferPolicy;
}

export interface PortalTenantResponse {
  id: string;
  company_name: string;
  api_key_prefix: string | null;
  signing_secret_prefix: string | null;
  require_signed_customer_tokens: boolean;
  allowed_origins: string[];
  lite_price_id: string | null;
  lite_plan_name: string | null;
  lite_plan_price_usd: number | null;
  onboarding_url: string | null;
  max_trial_extension_days: number;
  offer_policy: TenantOfferPolicy;
  stripe_account_id: string | null;
  stripe_connect_status: string;
  billing_status: string;
  created_at: string;
  updated_at: string;
}

export interface PortalTenantUpdateRequest {
  company_name?: string;
  allowed_origins?: string[];
  lite_price_id?: string | null;
  lite_plan_name?: string | null;
  lite_plan_price_usd?: number | null;
  onboarding_url?: string | null;
  max_trial_extension_days?: number;
  offer_policy?: TenantOfferPolicy;
  require_signed_customer_tokens?: boolean;
}

export interface ApiKeyRotateResponse {
  api_key: string;
  api_key_prefix: string;
  rotated_at: string;
}

export interface SigningSecretRotateResponse {
  signing_secret: string;
  signing_secret_prefix: string;
  rotated_at: string;
}

export interface ConnectStartResponse {
  authorize_url: string;
  expires_in_seconds: number;
}

export interface ConnectDisconnectResponse {
  stripe_connect_status: "DISCONNECTED";
  stripe_account_id: null;
}

export interface BillingCheckoutResponse {
  checkout_url: string;
  session_id: string;
}

export interface BillingPortalResponse {
  portal_url: string;
}

export interface BillingSyncRequest {
  session_id?: string | null;
}

export interface BillingSyncResponse {
  synced: boolean;
  billing_status: string;
  billing_customer_id: string | null;
  billing_subscription_id: string | null;
  detail: string;
}

export interface OnboardingChecklist {
  workspace_created: boolean;
  stripe_connected: boolean;
  billing_active: boolean;
  origin_configured: boolean;
  first_session_seen: boolean;
}

export interface RecentSessionItem {
  id: string;
  stripe_customer_id: string;
  subscription_tier: string;
  intent: string | null;
  outcome: string | null;
  status: string;
  created_at: string;
}

export interface PortalOverviewResponse {
  total_sessions: number;
  completed_sessions: number;
  saved_sessions: number;
  cancelled_sessions: number;
  save_rate_percent: number;
  active_attributions: number;
  total_retained_revenue_cents: number;
  total_commission_due_cents: number;
  onboarding: OnboardingChecklist;
  recent_sessions: RecentSessionItem[];
}

export interface AttributionItem {
  id: string;
  churn_session_id: string;
  stripe_customer_id: string;
  stripe_subscription_id: string;
  saved_outcome: string;
  commission_rate_bps: number;
  cycles_total: number;
  cycles_billed: number;
  status: string;
  created_at: string;
}

export interface CommissionLedgerItem {
  id: string;
  attribution_id: string;
  stripe_subscription_id: string;
  stripe_invoice_id: string;
  currency: string;
  invoice_paid_cents: number;
  commission_rate_bps: number;
  commission_due_cents: number;
  cycle_number: number;
  created_at: string;
}

export interface LedgerSummary {
  total_invoice_paid_cents: number;
  total_commission_due_cents: number;
  active_attributions_count: number;
  completed_attributions_count: number;
  churned_attributions_count: number;
}

export interface PortalLedgerResponse {
  summary: LedgerSummary;
  attributions: AttributionItem[];
  entries: CommissionLedgerItem[];
}

export interface InstallDiagnosticError {
  code: string;
  message: string;
  origin: string | null;
  occurred_at: string;
}

export interface PortalInstallStatusResponse {
  verified: boolean;
  total_sessions: number;
  last_session_at: string | null;
  allowed_origins: string[];
  require_signed_customer_tokens: boolean;
  last_error: InstallDiagnosticError | null;
}

export type PreviewSubscriptionStatus = "active" | "trialing";

export interface PreviewCustomerContext {
  tier: string;
  monthly_spend_usd: number;
  days_inactive: number;
  subscription_status: PreviewSubscriptionStatus;
}

export interface PortalPreviewStartRequest {
  tier?: string | null;
  monthly_spend_usd?: number | null;
  days_inactive?: number | null;
  subscription_status?: PreviewSubscriptionStatus | null;
}

export interface PortalPreviewStartResponse {
  company_name: string;
  opening_message: string;
  active_policy_summary: string[];
  simulated_customer: PreviewCustomerContext;
}

export interface PreviewHistoryTurn {
  role: "user" | "assistant";
  content: string;
}

export interface PortalPreviewChatRequest {
  message: string;
  history: PreviewHistoryTurn[];
  tier?: string | null;
  monthly_spend_usd?: number | null;
  days_inactive?: number | null;
  subscription_status?: PreviewSubscriptionStatus | null;
}

export interface PortalPreviewChatResponse {
  reply: string;
  detected_reason: string | null;
  offer: IntentClassification | null;
  can_accept_simulated: boolean;
  sandbox_notice: string;
}
