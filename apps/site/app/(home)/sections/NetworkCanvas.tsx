'use client';

/**
 * Hero background: ~70 drifting points joined by faint lines when closer than
 * 120px. Draws a single static frame when the user prefers reduced motion.
 */
import { useEffect, useRef } from 'react';

const POINTS = 70;
const LINK_DISTANCE = 120;

interface Point {
  x: number;
  y: number;
  vx: number;
  vy: number;
}

export function NetworkCanvas() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let points: Point[] = [];
    let raf = 0;

    const draw = () => {
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      ctx.clearRect(0, 0, w, h);
      for (let i = 0; i < points.length; i++) {
        for (let j = i + 1; j < points.length; j++) {
          const d = Math.hypot(points[i].x - points[j].x, points[i].y - points[j].y);
          if (d < LINK_DISTANCE) {
            ctx.strokeStyle = `rgba(37,99,235,${(1 - d / LINK_DISTANCE) * 0.28})`;
            ctx.beginPath();
            ctx.moveTo(points[i].x, points[i].y);
            ctx.lineTo(points[j].x, points[j].y);
            ctx.stroke();
          }
        }
      }
      for (const p of points) {
        const g = ctx.createLinearGradient(p.x - 2, p.y - 2, p.x + 2, p.y + 2);
        g.addColorStop(0, '#2563eb');
        g.addColorStop(1, '#06b6d4');
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 2.4, 0, Math.PI * 2);
        ctx.fill();
      }
    };

    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      canvas.width = canvas.clientWidth * dpr;
      canvas.height = canvas.clientHeight * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (points.length === 0) {
        points = Array.from({ length: POINTS }, () => ({
          x: Math.random() * canvas.clientWidth,
          y: Math.random() * canvas.clientHeight,
          vx: (Math.random() - 0.5) * 0.35,
          vy: (Math.random() - 0.5) * 0.35,
        }));
      }
      if (reduced) draw();
    };

    const tick = () => {
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      for (const p of points) {
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < 0 || p.x > w) p.vx *= -1;
        if (p.y < 0 || p.y > h) p.vy *= -1;
      }
      draw();
      raf = requestAnimationFrame(tick);
    };

    resize();
    window.addEventListener('resize', resize);
    if (!reduced) raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('resize', resize);
    };
  }, []);

  return <canvas ref={ref} aria-hidden className="absolute inset-0 h-full w-full" />;
}
