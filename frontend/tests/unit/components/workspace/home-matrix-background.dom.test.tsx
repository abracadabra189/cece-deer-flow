import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

import {
  HOME_MATRIX_TEXT,
  HomeMatrixBackground,
} from "@/components/workspace/home-matrix-background";

function createMockCanvasContext() {
  return {
    globalAlpha: 1,
    fillStyle: "",
    font: "",
    textAlign: "start" as CanvasTextAlign,
    textBaseline: "alphabetic" as CanvasTextBaseline,
    scale: rs.fn(),
    fillText: rs.fn(),
    clearRect: rs.fn(),
    drawImage: rs.fn(),
  };
}

afterEach(() => {
  cleanup();
  rs.restoreAllMocks();
});

describe("HomeMatrixBackground", () => {
  it("uses the configured character set", () => {
    expect(HOME_MATRIX_TEXT).toBe(
      "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<>$#*+=-新华社中经行业洞察产业链路企投研",
    );
  });

  it("starts the matrix animation loop and cleans up on unmount", () => {
    const mainCtx = createMockCanvasContext();
    const atlasCtx = createMockCanvasContext();
    let getContextCalls = 0;

    rs.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(
      () =>
        (getContextCalls++ === 0
          ? mainCtx
          : atlasCtx) as unknown as CanvasRenderingContext2D,
    );
    rs.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(640);
    rs.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(360);
    rs.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
      left: 0,
      top: 0,
      right: 640,
      bottom: 360,
      width: 640,
      height: 360,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    });

    let rafCallback: FrameRequestCallback | null = null;
    const requestAnimationFrameSpy = rs
      .spyOn(window, "requestAnimationFrame")
      .mockImplementation((callback) => {
        rafCallback = callback;
        return 42;
      });
    const cancelAnimationFrameSpy = rs
      .spyOn(window, "cancelAnimationFrame")
      .mockImplementation(() => undefined);

    const observe = rs.fn();
    const disconnect = rs.fn();
    const originalResizeObserver = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      observe = observe;
      unobserve = rs.fn();
      disconnect = disconnect;
    } as unknown as typeof ResizeObserver;

    try {
      const { unmount } = render(<HomeMatrixBackground />);

      const canvas = screen.getByTestId("home-matrix-background");
      expect(canvas.getAttribute("aria-hidden")).toBe("true");
      expect(canvas.className).toContain("pointer-events-none");
      expect(observe).toHaveBeenCalledWith(canvas);
      expect(requestAnimationFrameSpy).toHaveBeenCalledTimes(1);
      expect(atlasCtx.fillText).toHaveBeenCalled();

      fireEvent.pointerMove(window, { clientX: 120, clientY: 140 });
      (rafCallback as FrameRequestCallback | null)?.(performance.now() + 16);
      expect(mainCtx.clearRect).toHaveBeenCalled();

      unmount();
      expect(cancelAnimationFrameSpy).toHaveBeenCalledWith(42);
      expect(disconnect).toHaveBeenCalledTimes(1);
    } finally {
      globalThis.ResizeObserver = originalResizeObserver;
    }
  });

  it("skips animation when prefers-reduced-motion is enabled", () => {
    rs.spyOn(window, "matchMedia").mockReturnValue({
      matches: true,
      media: "(prefers-reduced-motion: reduce)",
      onchange: null,
      addListener: rs.fn(),
      removeListener: rs.fn(),
      addEventListener: rs.fn(),
      removeEventListener: rs.fn(),
      dispatchEvent: rs.fn(() => false),
    });
    const requestAnimationFrameSpy = rs.spyOn(window, "requestAnimationFrame");

    render(<HomeMatrixBackground />);
    expect(screen.getByTestId("home-matrix-background")).toBeTruthy();
    expect(requestAnimationFrameSpy).not.toHaveBeenCalled();
  });
});
