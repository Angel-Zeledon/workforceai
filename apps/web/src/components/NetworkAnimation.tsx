import { useEffect, useRef } from 'react';

interface Point {
  x: number;
  y: number;
  vx: number;
  vy: number;
  t: number;
}

const POINT_COUNT = 70;
const LINK_DISTANCE = 120;

/** Linear blend of two RGB triples (blue -> cyan) by t in [0, 1]. */
function blend(t: number): string {
  const a = [37, 99, 235];
  const b = [6, 182, 212];
  const c = a.map((v, i) => Math.round(v + (b[i]! - v) * t));
  return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
}

/**
 * Decorative network of drifting points joined by faint lines. Fills its
 * (relatively positioned) parent. Renders one static frame when the user
 * prefers reduced motion. Safe to reuse for training overlays.
 */
export function NetworkAnimation({ className = '' }: { className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reduce =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    let width = 0;
    let height = 0;
    let raf = 0;
    let points: Point[] = [];

    const seed = (): void => {
      points = Array.from({ length: POINT_COUNT }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.4,
        vy: (Math.random() - 0.5) * 0.4,
        t: Math.random(),
      }));
    };

    const draw = (): void => {
      ctx.clearRect(0, 0, width, height);
      for (let i = 0; i < points.length; i++) {
        const p = points[i]!;
        for (let j = i + 1; j < points.length; j++) {
          const q = points[j]!;
          const d = Math.hypot(p.x - q.x, p.y - q.y);
          if (d < LINK_DISTANCE) {
            ctx.strokeStyle = `rgba(37, 99, 235, ${(1 - d / LINK_DISTANCE) * 0.28})`;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(p.x, p.y);
            ctx.lineTo(q.x, q.y);
            ctx.stroke();
          }
        }
      }
      for (const p of points) {
        ctx.fillStyle = blend(p.t);
        ctx.beginPath();
        ctx.arc(p.x, p.y, 2.2, 0, Math.PI * 2);
        ctx.fill();
      }
    };

    const canRun = (): boolean => width > 0 && height > 0 && !document.hidden;

    const step = (): void => {
      raf = 0;
      if (!canRun()) return; // paused; resume() restarts the loop
      for (const p of points) {
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < 0 || p.x > width) p.vx *= -1;
        if (p.y < 0 || p.y > height) p.vy *= -1;
      }
      draw();
      raf = requestAnimationFrame(step);
    };

    const resume = (): void => {
      if (!reduce && raf === 0 && canRun()) raf = requestAnimationFrame(step);
    };

    const resize = (): void => {
      const rect = canvas.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      width = rect.width;
      height = rect.height;
      if (width === 0 || height === 0) return; // not laid out yet: no seed/draw
      canvas.width = Math.max(1, Math.round(width * dpr));
      canvas.height = Math.max(1, Math.round(height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (points.length === 0) seed();
      else
        for (const p of points) {
          p.x = Math.min(p.x, width);
          p.y = Math.min(p.y, height);
        }
      if (reduce) draw();
      else resume();
    };

    resize();
    const ro =
      typeof ResizeObserver === 'function' ? new ResizeObserver(resize) : null;
    ro?.observe(canvas);
    window.addEventListener('resize', resize);
    document.addEventListener('visibilitychange', resume);

    return () => {
      cancelAnimationFrame(raf);
      ro?.disconnect();
      window.removeEventListener('resize', resize);
      document.removeEventListener('visibilitychange', resume);
    };
  }, []);

  return (
    <canvas
      ref={ref}
      aria-hidden="true"
      className={`absolute inset-0 h-full w-full ${className}`}
    />
  );
}
