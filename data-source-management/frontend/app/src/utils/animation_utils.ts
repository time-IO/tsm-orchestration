/**
 * Starts an endless animation loop driven by `requestAnimationFrame`.
 *
 * On every frame, `onPhase` receives the progress within the current cycle as a
 * value in `[0, 1)`. Time is measured from the first frame, so the first cycle
 * starts at phase 0 and a new cycle begins every `durationMs` milliseconds.
 *
 * @param durationMs - The duration of one animation cycle in milliseconds.
 * @param onPhase - Called once per frame with the current phase.
 * @returns {() => void} A function that stops the loop.
 */
export function startAnimationLoop(
  durationMs: number,
  onPhase: (phase: number) => void,
): () => void {
  let startTime: number | null = null;
  let frame = requestAnimationFrame(function tick(now) {
    startTime ??= now;
    onPhase(((now - startTime) % durationMs) / durationMs);
    frame = requestAnimationFrame(tick);
  });
  return () => cancelAnimationFrame(frame);
}

export function prefersReducedMotion(): boolean {
  // respect user preferences: https://developer.mozilla.org/de/docs/Web/CSS/Reference/At-rules/@media/prefers-reduced-motion
  return (
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}
