/**
 * Remove Radix/shadcn layers that can survive route changes and block the whole app.
 * Dialog overlays use `fixed inset-0 z-50 bg-black/80`.
 *
 * IMPORTANT: Only remove portals with data-state="open". Closed/closing portals are
 * still owned by React/Radix during unmount — removing them causes:
 *   NotFoundError: Failed to execute 'removeChild' on 'Node'
 */
function clearScrollAndPointerLocks(): void {
  document.body.style.pointerEvents = "";
  document.body.style.overflow = "";
  document.body.style.paddingRight = "";
  document.documentElement.style.overflow = "";
  document.documentElement.style.pointerEvents = "";
  document.body.removeAttribute("data-scroll-locked");
  document.body.removeAttribute("data-radix-scroll-lock");
  document.documentElement.removeAttribute("data-scroll-locked");
  document.documentElement.removeAttribute("data-radix-scroll-lock");
}

function isStuckOpenOverlay(el: Element): el is HTMLElement {
  const node = el as HTMLElement;
  if (!node.classList.contains("fixed") || !node.classList.contains("inset-0")) return false;
  if (!node.classList.contains("z-50")) return false;
  if (node.closest("[data-sidebar]")) return false;
  if (node.getAttribute("data-state") !== "open") return false;

  const isModalBackdrop =
    node.className.includes("bg-black") ||
    node.getAttribute("role") === "dialog" ||
    node.querySelector("[role='dialog']") != null;

  return isModalBackdrop || node.className.includes("bg-black");
}

export function purgeOrphanedUiLayers(): void {
  try {
    document.querySelectorAll("div.fixed.inset-0.z-50").forEach((el) => {
      if (!isStuckOpenOverlay(el)) return;

      const portal = el.parentElement;
      if (portal && portal !== document.body) {
        portal.remove();
      } else {
        el.remove();
      }
    });

    // Radix dialog/sheet portals can outlive a remounted route and still capture clicks.
    document.querySelectorAll("body > div").forEach((portal) => {
      const overlay = portal.querySelector(":scope > div.fixed.inset-0.z-50");
      if (!overlay || !isStuckOpenOverlay(overlay)) return;
      portal.remove();
    });

    clearScrollAndPointerLocks();
  } catch {
    // ignore
  }
}

/** Defer purge until Radix close animations / React unmount finish. */
export function purgeOrphanedUiLayersDeferred(delayMs = 400): () => void {
  const id = window.setTimeout(() => purgeOrphanedUiLayers(), delayMs);
  return () => window.clearTimeout(id);
}
