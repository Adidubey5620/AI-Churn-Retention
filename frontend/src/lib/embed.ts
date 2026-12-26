/**
 * Churn-Rescue Embeddable JavaScript Snippet
 * Pure vanilla TypeScript — zero framework dependencies.
 */

export interface ChurnRescueCloseDetail {
  reason?: string;
  outcome?: string;
  sessionId?: string;
}

export interface ChurnRescueInitConfig {
  apiKey: string;
  cancelSelector: string;
  stripeCustomerId: string;
  tier: string;
  subscriptionStatus?: string;
  lastActive: string;
  monthlySpendUsd: number;
  customContext?: Record<string, string>;
  modalOrigin?: string;
  onClose?: (detail: ChurnRescueCloseDetail) => void;
}

interface ChurnRescueGlobal {
  init: (config: ChurnRescueInitConfig) => void;
  open: () => void;
  close: () => void;
}

declare global {
  interface Window {
    ChurnRescue?: ChurnRescueGlobal;
  }
}

const DEFAULT_MODAL_ORIGIN = "http://localhost:3000";
const OVERLAY_ID = "churn-rescue-overlay";

const SCRIPT_TAG_ORIGIN: string | null = (() => {
  if (
    typeof document !== "undefined" &&
    document.currentScript instanceof HTMLScriptElement &&
    document.currentScript.src
  ) {
    try {
      return new URL(document.currentScript.src).origin;
    } catch {
      return null;
    }
  }
  return null;
})();

let activeConfig: ChurnRescueInitConfig | null = null;
let boundElement: Element | null = null;
let boundClickHandler: ((event: Event) => void) | null = null;

let overlayEl: HTMLDivElement | null = null;
let iframeEl: HTMLIFrameElement | null = null;
let mountedOrigin: string | null = null;
let activeKeydownHandler: ((event: KeyboardEvent) => void) | null = null;
let activeMessageHandler: ((event: MessageEvent<unknown>) => void) | null = null;
let dismissFallbackTimer: number | null = null;
let previousBodyOverflow = "";
let handshakeComplete = false;
let isOpen = false;
let pendingOpen = false;

function getFallbackModalOrigin(): string {
  if (SCRIPT_TAG_ORIGIN) {
    return SCRIPT_TAG_ORIGIN;
  }
  if (
    typeof window !== "undefined" &&
    window.location?.origin &&
    window.location.origin !== "null"
  ) {
    return window.location.origin;
  }
  return DEFAULT_MODAL_ORIGIN;
}

function normalizeOrigin(rawOrigin?: string): string {
  const fallback = getFallbackModalOrigin();
  const candidate = (rawOrigin ?? fallback).trim();
  try {
    return new URL(candidate).origin;
  } catch {
    return fallback;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function setOverlayVisibility(visible: boolean): void {
  if (!overlayEl || !iframeEl) {
    return;
  }
  if (visible) {
    overlayEl.setAttribute("aria-hidden", "false");
    overlayEl.style.visibility = "visible";
    overlayEl.style.opacity = "1";
    overlayEl.style.pointerEvents = "auto";
    iframeEl.tabIndex = 0;
  } else {
    overlayEl.setAttribute("aria-hidden", "true");
    overlayEl.style.visibility = "hidden";
    overlayEl.style.opacity = "0";
    overlayEl.style.pointerEvents = "none";
    iframeEl.tabIndex = -1;
  }
}

function clearDismissFallbackTimer(): void {
  if (dismissFallbackTimer !== null) {
    window.clearTimeout(dismissFallbackTimer);
    dismissFallbackTimer = null;
  }
}

function detachKeydownListener(): void {
  if (activeKeydownHandler) {
    document.removeEventListener("keydown", activeKeydownHandler);
    activeKeydownHandler = null;
  }
}

function teardownModal(): void {
  clearDismissFallbackTimer();
  detachKeydownListener();
  if (activeMessageHandler) {
    window.removeEventListener("message", activeMessageHandler);
    activeMessageHandler = null;
  }
  if (overlayEl && overlayEl.parentNode) {
    overlayEl.parentNode.removeChild(overlayEl);
  }
  overlayEl = null;
  iframeEl = null;
  mountedOrigin = null;
  handshakeComplete = false;
  pendingOpen = false;
  if (isOpen) {
    isOpen = false;
    document.body.style.overflow = previousBodyOverflow;
  }
}

function sendInitPayload(): void {
  if (!activeConfig || !iframeEl?.contentWindow || !mountedOrigin) {
    return;
  }
  const config = activeConfig;
  iframeEl.contentWindow.postMessage(
    {
      type: "CHURN_RESCUE_INIT",
      payload: {
        apiKey: config.apiKey,
        stripeCustomerId: config.stripeCustomerId,
        tier: config.tier,
        ...(config.subscriptionStatus
          ? { subscriptionStatus: config.subscriptionStatus }
          : {}),
        lastActive: config.lastActive,
        monthlySpendUsd: config.monthlySpendUsd,
        ...(config.customContext
          ? { customContext: config.customContext }
          : {}),
      },
    },
    mountedOrigin
  );
}

function hideModal(detail?: ChurnRescueCloseDetail): void {
  clearDismissFallbackTimer();
  detachKeydownListener();
  pendingOpen = false;

  if (isOpen) {
    isOpen = false;
    document.body.style.overflow = previousBodyOverflow;
  }

  setOverlayVisibility(false);

  if (detail && activeConfig?.onClose) {
    activeConfig.onClose(detail);
  }
}

function requestDismiss(): void {
  if (!isOpen || !overlayEl || !activeConfig) {
    hideModal();
    return;
  }

  const targetOrigin = mountedOrigin ?? normalizeOrigin(activeConfig.modalOrigin);
  if (iframeEl?.contentWindow && handshakeComplete) {
    clearDismissFallbackTimer();
    iframeEl.contentWindow.postMessage(
      { type: "CHURN_RESCUE_PARENT_DISMISS" },
      targetOrigin
    );
    dismissFallbackTimer = window.setTimeout(() => {
      dismissFallbackTimer = null;
      if (isOpen) {
        hideModal({ reason: "user_dismissed" });
      }
    }, 180);
    return;
  }

  hideModal({ reason: "user_dismissed" });
}

function ensurePrewarmedIframe(): void {
  if (!activeConfig || !document.body) {
    return;
  }

  const modalOrigin = normalizeOrigin(activeConfig.modalOrigin);
  if (overlayEl && iframeEl) {
    if (mountedOrigin === modalOrigin) {
      return;
    }
    teardownModal();
  }

  const overlay = document.createElement("div");
  overlay.id = OVERLAY_ID;
  overlay.setAttribute("role", "dialog");
  overlay.setAttribute("aria-modal", "true");
  overlay.setAttribute("aria-label", "Cancel subscription assistant");
  overlay.style.cssText = [
    "position:fixed",
    "inset:0",
    "z-index:999999",
    "display:flex",
    "align-items:center",
    "justify-content:center",
    "padding:12px",
    "background:rgba(0,0,0,0.72)",
    "backdrop-filter:blur(6px)",
    "-webkit-backdrop-filter:blur(6px)",
    "box-sizing:border-box",
    "visibility:hidden",
    "opacity:0",
    "pointer-events:none",
  ].join(";");

  const iframe = document.createElement("iframe");
  iframe.src = `${modalOrigin}/embed`;
  iframe.title = "Churn-Rescue Retention Modal";
  iframe.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
  iframe.setAttribute("allowtransparency", "true");
  iframe.tabIndex = -1;
  iframe.style.cssText = [
    "width:min(520px, calc(100vw - 24px))",
    "height:min(720px, calc(100dvh - 32px))",
    "border:0",
    "background:transparent",
    "display:block",
  ].join(";");

  overlay.addEventListener("click", (event: MouseEvent) => {
    if (event.target === overlay && isOpen) {
      requestDismiss();
    }
  });

  const messageHandler = (event: MessageEvent<unknown>) => {
    if (event.origin !== modalOrigin || event.source !== iframe.contentWindow) {
      return;
    }
    if (!isRecord(event.data) || typeof event.data.type !== "string") {
      return;
    }

    if (event.data.type === "CHURN_RESCUE_READY") {
      handshakeComplete = true;
      if (pendingOpen && isOpen) {
        pendingOpen = false;
        sendInitPayload();
      }
      return;
    }

    if (event.data.type === "CHURN_RESCUE_CLOSE") {
      const detail: ChurnRescueCloseDetail = {
        ...(typeof event.data.reason === "string"
          ? { reason: event.data.reason }
          : {}),
        ...(typeof event.data.outcome === "string"
          ? { outcome: event.data.outcome }
          : {}),
        ...(typeof event.data.sessionId === "string"
          ? { sessionId: event.data.sessionId }
          : {}),
      };
      hideModal(detail);
    }
  };

  activeMessageHandler = messageHandler;
  overlayEl = overlay;
  iframeEl = iframe;
  mountedOrigin = modalOrigin;
  handshakeComplete = false;
  setOverlayVisibility(false);

  window.addEventListener("message", messageHandler);
  overlay.appendChild(iframe);
  document.body.appendChild(overlay);
}

function openModal(): void {
  if (!activeConfig) {
    return;
  }

  ensurePrewarmedIframe();
  if (!overlayEl || !iframeEl || isOpen) {
    return;
  }

  isOpen = true;
  previousBodyOverflow = document.body.style.overflow;
  document.body.style.overflow = "hidden";
  setOverlayVisibility(true);

  detachKeydownListener();
  const keydownHandler = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      event.preventDefault();
      requestDismiss();
    }
  };
  activeKeydownHandler = keydownHandler;
  document.addEventListener("keydown", keydownHandler);

  if (handshakeComplete) {
    pendingOpen = false;
    sendInitPayload();
  } else {
    pendingOpen = true;
  }
}

function attachListener(): void {
  if (boundElement && boundClickHandler) {
    boundElement.removeEventListener("click", boundClickHandler);
    boundElement = null;
    boundClickHandler = null;
  }

  if (!activeConfig) {
    return;
  }

  const target = document.querySelector(activeConfig.cancelSelector);
  if (!target) {
    console.warn(
      `[ChurnRescue] No element matched cancelSelector "${activeConfig.cancelSelector}".`
    );
    return;
  }

  const clickHandler = (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
    openModal();
  };

  target.addEventListener("click", clickHandler);
  boundElement = target;
  boundClickHandler = clickHandler;
}

function setupOnReady(): void {
  attachListener();
  ensurePrewarmedIframe();
}

function init(config: ChurnRescueInitConfig): void {
  activeConfig = config;
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", setupOnReady, { once: true });
  } else {
    setupOnReady();
  }
}

if (typeof window !== "undefined") {
  window.ChurnRescue = {
    init,
    open: openModal,
    close: requestDismiss,
  };
}
