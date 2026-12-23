"use client";

import { useEffect, useRef } from "react";

import { cn } from "@/lib/utils";

export const HOME_MATRIX_TEXT =
  "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<>$#*+=-新华社中经行业洞察产业链路企投研";

const MATRIX_PARAMS = {
  text: HOME_MATRIX_TEXT,
  bg: "#FFFFFF",
  ink: "#FFFFFF",
  order: "random" as const,
  size: 14,
  radius: 56,
  fade: 1100,
  color: "#9CB4FF",
  brightness: 100,
  shuffle: true,
  shuffleMoveMs: 320,
  shuffleRatePerSec: 2.2,
  ambient: 18,
  rain: 0.1,
  speed: 6,
  glow: 0.06,
};

export interface RoundedZone {
  left: number;
  right: number;
  top: number;
  bottom: number;
  r: number;
}

interface MatrixCell {
  id: number;
  dim: number;
  t: number;
  power: number;
  falloff: number;
}

interface MatrixDrop {
  y: number;
  v: number;
  chance: number;
}

/**
 * Signed distance to a rounded rectangle: <= 0 inside, > 0 outside.
 */
function sdRoundedRect(x: number, y: number, rect: RoundedZone): number {
  const cx = (rect.left + rect.right) * 0.5;
  const cy = (rect.top + rect.bottom) * 0.5;
  const hw = Math.max(0, (rect.right - rect.left) * 0.5 - rect.r);
  const hh = Math.max(0, (rect.bottom - rect.top) * 0.5 - rect.r);
  const qx = Math.abs(x - cx) - hw;
  const qy = Math.abs(y - cy) - hh;
  return (
    Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) +
    Math.min(Math.max(qx, qy), 0) -
    rect.r
  );
}

/**
 * Computes the 3-zone contour falloff:
 * - Inside the foreground silhouette (`sd <= 0`): 0 (clean, never flickers).
 * - Immediately outside the silhouette (`16..72px`): 1.0 (deepest halo ring).
 * - Farther toward viewport margins: smoothly fades down to 0.09.
 */
export function computeContourFalloff(
  x: number,
  y: number,
  w: number,
  h: number,
  zones: readonly RoundedZone[],
): number {
  if (zones.length === 0) {
    const nx = (x - w * 0.5) / Math.max(1, w * 0.42);
    const ny = (y - h * 0.5) / Math.max(1, h * 0.42);
    const d = Math.hypot(nx, ny);
    const t = Math.max(0, Math.min(1, (d - 0.28) / 0.72));
    const smooth = t * t * (3 - 2 * t);
    return 1 - smooth * 0.9;
  }

  let sd = Infinity;
  for (const zone of zones) {
    const d = sdRoundedRect(x, y, zone);
    if (d < sd) sd = d;
  }

  if (sd <= 0) return 0;
  if (sd < 16) {
    const u = sd / 16;
    return u * u * (3 - 2 * u);
  }
  const haloBand = 72;
  if (sd <= haloBand) return 1;
  const fadeSpan = Math.max(220, Math.min(w, h) * 0.34);
  const t = Math.max(0, Math.min(1, (sd - haloBand) / fadeSpan));
  const smooth = t * t * (3 - 2 * t);
  return 1 - smooth * 0.91;
}

export function HomeMatrixBackground({ className }: { className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const prefersReducedMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (prefersReducedMotion) return;

    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return;

    const p = MATRIX_PARAMS;
    const chars = Array.from(p.text || "01");
    const rand = () => Math.floor(Math.random() * chars.length);

    let w = 0;
    let h = 0;
    let dx = 16;
    let dy = 20;
    let cols = 0;
    let rows = 0;
    let cells: MatrixCell[] = [];
    let rain: MatrixDrop[] = [];
    let zones: RoundedZone[] = [];
    let zonesSignature = "";
    let atlas: HTMLCanvasElement | null = null;
    let sw = 0;
    let sh = 0;
    let prev: [number, number] | null = null;
    let last = performance.now();
    let scale = 1;
    let rafId: number | null = null;
    let zoneRafId: number | null = null;

    function measureZones(): RoundedZone[] {
      if (!canvas) return [];
      const container = canvas.parentElement;
      if (!container) return [];
      const cb = canvas.getBoundingClientRect();
      if (cb.width <= 0 || cb.height <= 0) return [];

      const pad = 16;
      const greetingEl = container.querySelector(".home-greeting");
      const composerEl = container.querySelector(".cecemate-composer");
      const skillsEl = container.querySelector(".home-featured-skills");

      const g = greetingEl?.getBoundingClientRect();
      const c = composerEl?.getBoundingClientRect();
      const s = skillsEl?.getBoundingClientRect();

      const nextZones: RoundedZone[] = [];
      if (g && g.width > 0 && g.height > 0) {
        const bottom =
          c && c.height > 0
            ? Math.max(g.bottom + pad, c.top + 8)
            : g.bottom + pad;
        nextZones.push({
          left: g.left - cb.left - pad,
          right: g.right - cb.left + pad,
          top: g.top - cb.top - pad,
          bottom: bottom - cb.top,
          r: 26,
        });
      }
      if (c && c.width > 0 && c.height > 0) {
        const bottom =
          s && s.height > 0
            ? Math.max(c.bottom + pad, s.top + 10)
            : c.bottom + pad;
        nextZones.push({
          left: c.left - cb.left - pad,
          right: c.right - cb.left + pad,
          top: c.top - cb.top - pad,
          bottom: bottom - cb.top,
          r: 24,
        });
      }
      if (s && s.width > 0 && s.height > 0) {
        nextZones.push({
          left: s.left - cb.left - pad,
          right: s.right - cb.left + pad,
          top: s.top - cb.top - pad,
          bottom: s.bottom - cb.top + pad,
          r: 24,
        });
      }
      return nextZones;
    }

    function updateFalloffs(force = false) {
      const nextZones = measureZones();
      const nextSig = nextZones
        .map(
          (z) =>
            `${Math.round(z.left)},${Math.round(z.top)},${Math.round(z.right)},${Math.round(z.bottom)}`,
        )
        .join("|");
      if (!force && nextSig === zonesSignature) return;
      zones = nextZones;
      zonesSignature = nextSig;

      for (let index = 0; index < cells.length; index++) {
        const cell = cells[index];
        if (!cell) continue;
        const col = index % cols;
        const row = Math.floor(index / cols);
        cell.falloff = computeContourFalloff(
          (col + 0.5) * dx,
          (row + 0.5) * dy,
          w,
          h,
          zones,
        );
      }
    }

    function scheduleZoneUpdate() {
      if (zoneRafId !== null) return;
      zoneRafId = window.requestAnimationFrame(() => {
        zoneRafId = null;
        if (w > 0 && h > 0) updateFalloffs(false);
      });
    }

    function paintFont() {
      if (!w || !h) return;
      atlas = document.createElement("canvas");
      sw = Math.ceil(dx * scale);
      sh = Math.ceil(dy * scale);
      atlas.width = sw * Math.min(32, chars.length);
      atlas.height = sh * 2 * Math.ceil(chars.length / 32);
      const a = atlas.getContext("2d");
      if (!a) return;
      a.scale(scale, scale);
      a.textAlign = "center";
      a.textBaseline = "middle";
      for (let k = 0; k < 2; k++) {
        a.fillStyle = k ? p.color : p.ink;
        a.font = `${k ? "bold " : ""}${p.size}px Menlo, "PingFang SC", "Microsoft YaHei", monospace`;
        for (let j = 0; j < chars.length; j++) {
          const ch = chars[j];
          if (!ch) continue;
          a.fillText(
            ch,
            (((j % 32) + 0.5) * sw) / scale,
            ((2 * Math.floor(j / 32) + k + 0.5) * sh) / scale,
            dx,
          );
        }
      }
    }

    function resize() {
      const nextW = canvas?.clientWidth ?? 0;
      const nextH = canvas?.clientHeight ?? 0;
      if (!canvas || nextW <= 0 || nextH <= 0) return;
      w = nextW;
      h = nextH;
      scale = Math.min(window.devicePixelRatio || 1, 2);
      scale = Math.min(scale, Math.sqrt(16777216 / Math.max(1, w * h)));
      canvas.width = Math.round(w * scale);
      canvas.height = Math.round(h * scale);
      dx = Math.round(p.size * 1.14);
      dy = Math.round(p.size * 1.42);
      cols = Math.ceil(w / dx);
      rows = Math.ceil(h / dy);
      zones = measureZones();
      zonesSignature = zones
        .map(
          (z) =>
            `${Math.round(z.left)},${Math.round(z.top)},${Math.round(z.right)},${Math.round(z.bottom)}`,
        )
        .join("|");
      cells = Array.from({ length: cols * rows }, (_, index) => {
        const col = index % cols;
        const row = Math.floor(index / cols);
        return {
          id: rand(),
          dim: Math.random() < 0.52 ? 0 : 0.55 + Math.random() * 0.45,
          t: -1e6,
          power: 0,
          falloff: computeContourFalloff(
            (col + 0.5) * dx,
            (row + 0.5) * dy,
            w,
            h,
            zones,
          ),
        };
      });
      rain = Array.from({ length: cols }, () => ({
        y: Math.random() * (rows + 10) - 10,
        v: 0.65 + Math.random() * 0.7,
        chance: Math.random(),
      }));
      prev = null;
      paintFont();
    }

    function onPointerMove(e: PointerEvent) {
      if (!canvas || w <= 0 || h <= 0) return;
      const b = canvas.getBoundingClientRect();
      if (b.width <= 0 || b.height <= 0) return;
      if (
        e.clientX < b.left ||
        e.clientX > b.right ||
        e.clientY < b.top ||
        e.clientY > b.bottom
      ) {
        prev = null;
        return;
      }

      const x = ((e.clientX - b.left) * w) / b.width;
      const y = ((e.clientY - b.top) * h) / b.height;
      const t = performance.now();
      const r = p.radius;
      const [u, v] = prev ?? [x, y];
      const a = x - u;
      const d = y - v;
      const len = a * a + d * d;
      prev = [x, y];

      const jStart = Math.max(0, Math.floor((Math.min(y, v) - r) / dy));
      const jEnd = Math.min(rows, Math.ceil((Math.max(y, v) + r) / dy));
      const iStart = Math.max(0, Math.floor((Math.min(x, u) - r) / dx));
      const iEnd = Math.min(cols, Math.ceil((Math.max(x, u) + r) / dx));

      for (let j = jStart; j < jEnd; j++) {
        for (let i = iStart; i < iEnd; i++) {
          const cell = cells[j * cols + i];
          // Plan B: inner contour cells never activate, while outer contour edge glows softly.
          if (!cell || cell.falloff <= 0) continue;
          const X = (i + 0.5) * dx - u;
          const Y = (j + 0.5) * dy - v;
          const k = len ? Math.max(0, Math.min(1, (X * a + Y * d) / len)) : 0;
          const z = 1 - Math.hypot(X - a * k, Y - d * k) / r;
          if (z <= 0) continue;
          const old = cell.power * Math.max(0, 1 - (t - cell.t) / p.fade);
          if (z >= old) {
            if (p.shuffle && t - cell.t > p.shuffleMoveMs) cell.id = rand();
            cell.t = t;
            cell.power = z;
          }
        }
      }
    }

    function resetPrev() {
      prev = null;
    }

    function frame(t: number) {
      rafId = null;
      if (!canvas || !ctx) return;
      const dt = Math.min(0.1, Math.max(0, (t - last) / 1000));
      last = t;

      if (atlas && w > 0 && h > 0) {
        ctx.globalAlpha = 1;
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        for (let i = 0; i < cols; i++) {
          const drop = rain[i];
          if (!drop) continue;
          drop.y += dt * p.speed * drop.v;
          if (drop.y > rows + 9) {
            drop.y = -1;
            drop.chance = Math.random();
          }

          for (let j = 0; j < rows; j++) {
            const cell = cells[j * cols + i];
            if (!cell || cell.falloff <= 0) continue;
            const gap = drop.y - j;
            const wet =
              drop.chance < p.rain && gap >= 0 && gap < 8
                ? p.glow * (1 - gap / 8)
                : 0;
            const light = Math.max(
              wet,
              Math.min(
                1,
                (cell.power *
                  Math.max(0, 1 - (t - cell.t) / p.fade) *
                  p.brightness) /
                  100,
              ),
            );
            if (!light && (!cell.dim || !p.ambient)) continue;
            if (
              p.shuffle &&
              light > 0.15 &&
              Math.random() < dt * p.shuffleRatePerSec
            ) {
              cell.id = rand();
            }

            const x = Math.round(i * dx * scale);
            const y = Math.round(j * dy * scale);
            if (cell.dim && p.ink !== p.bg) {
              ctx.globalAlpha = ((cell.dim * p.ambient) / 100) * cell.falloff;
              ctx.drawImage(
                atlas,
                (cell.id % 32) * sw,
                2 * Math.floor(cell.id / 32) * sh,
                sw,
                sh,
                x,
                y,
                sw,
                sh,
              );
            }
            if (light) {
              ctx.globalAlpha = light * cell.falloff;
              ctx.drawImage(
                atlas,
                (cell.id % 32) * sw,
                (2 * Math.floor(cell.id / 32) + 1) * sh,
                sw,
                sh,
                x,
                y,
                sw,
                sh,
              );
            }
          }
        }
      }

      if (document.visibilityState !== "hidden") {
        rafId = window.requestAnimationFrame(frame);
      }
    }

    function startLoop() {
      if (rafId !== null) return;
      last = performance.now();
      rafId = window.requestAnimationFrame(frame);
    }

    function stopLoop() {
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId);
        rafId = null;
      }
    }

    function onVisibilityChange() {
      if (document.visibilityState === "hidden") {
        stopLoop();
      } else {
        startLoop();
      }
    }

    resize();
    const mainEl = canvas.parentElement?.querySelector("main") ?? null;
    const resizeObserver =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver((entries) => {
            for (const entry of entries) {
              if (entry.target === canvas) {
                resize();
                return;
              }
            }
            scheduleZoneUpdate();
          })
        : null;
    resizeObserver?.observe(canvas);
    if (mainEl) resizeObserver?.observe(mainEl);

    const mutationObserver =
      mainEl && typeof MutationObserver !== "undefined"
        ? new MutationObserver(() => scheduleZoneUpdate())
        : null;
    if (mainEl) {
      mutationObserver?.observe(mainEl, { childList: true, subtree: true });
    }

    mainEl?.addEventListener("scroll", scheduleZoneUpdate, { passive: true });
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("pointerdown", onPointerMove, { passive: true });
    window.addEventListener("pointerleave", resetPrev);
    window.addEventListener("pointercancel", resetPrev);
    window.addEventListener("pointerup", resetPrev);
    document.addEventListener("visibilitychange", onVisibilityChange);

    if (document.visibilityState !== "hidden") {
      startLoop();
    }

    return () => {
      stopLoop();
      if (zoneRafId !== null) {
        window.cancelAnimationFrame(zoneRafId);
        zoneRafId = null;
      }
      resizeObserver?.disconnect();
      mutationObserver?.disconnect();
      mainEl?.removeEventListener("scroll", scheduleZoneUpdate);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerdown", onPointerMove);
      window.removeEventListener("pointerleave", resetPrev);
      window.removeEventListener("pointercancel", resetPrev);
      window.removeEventListener("pointerup", resetPrev);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      data-testid="home-matrix-background"
      className={cn(
        "pointer-events-none absolute inset-0 z-0 size-full",
        className,
      )}
    />
  );
}
