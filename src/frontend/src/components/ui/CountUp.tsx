import { useEffect, useState } from "react";

const reduceMotion = () => typeof window === "undefined" || typeof window.matchMedia !== "function" || typeof window.requestAnimationFrame !== "function" || window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** 숫자가 0부터 목표값까지 올라간다(촤르르). 화면 읽기 프로그램에는 최종값만 읽힌다. */
export function CountUp({ value, duration = 900 }: { value: number; duration?: number }) {
  const [shown, setShown] = useState(() => (reduceMotion() ? value : 0));
  useEffect(() => {
    if (reduceMotion()) { setShown(value); return; }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      setShown(Math.round(value * (1 - Math.pow(1 - t, 3))));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value, duration]);
  if (shown === value) return <>{value}</>;
  return <><span aria-hidden="true">{shown}</span><span className="sr-only">{value}</span></>;
}
