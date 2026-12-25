import { describe, expect, it, beforeEach } from "vitest";
import { purgeOrphanedUiLayers } from "./purge-ui-layers";

describe("purgeOrphanedUiLayers", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    document.body.style.pointerEvents = "none";
    document.body.style.overflow = "hidden";
  });

  it("removes stuck open modal backdrops and clears body locks", () => {
    const portal = document.createElement("div");
    const overlay = document.createElement("div");
    overlay.className = "fixed inset-0 z-50 bg-black/80";
    overlay.setAttribute("data-state", "open");
    portal.appendChild(overlay);
    document.body.appendChild(portal);

    purgeOrphanedUiLayers();

    expect(document.body.querySelector(".fixed.inset-0")).toBeNull();
    expect(document.body.style.pointerEvents).toBe("");
    expect(document.body.style.overflow).toBe("");
  });

  it("does not remove closed modal backdrops while React is unmounting", () => {
    const portal = document.createElement("div");
    const overlay = document.createElement("div");
    overlay.className = "fixed inset-0 z-50 bg-black/80";
    overlay.setAttribute("data-state", "closed");
    portal.appendChild(overlay);
    document.body.appendChild(portal);

    purgeOrphanedUiLayers();

    expect(document.body.querySelector(".fixed.inset-0")).not.toBeNull();
    expect(document.body.style.pointerEvents).toBe("");
    expect(document.body.style.overflow).toBe("");
  });
});
