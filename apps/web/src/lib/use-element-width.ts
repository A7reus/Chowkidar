"use client";

import * as React from "react";

/** Track an element's content width so D3 layouts can be computed in pixels. */
export function useElementWidth<T extends HTMLElement>(fallback = 600) {
  const ref = React.useRef<T>(null);
  const [width, setWidth] = React.useState(fallback);

  React.useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const update = () => setWidth(Math.max(240, Math.floor(element.clientWidth)));
    update();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return [ref, width] as const;
}
