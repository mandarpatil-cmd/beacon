/** "Nice" y-axis ticks from 0: steps of 1, 2 or 5 x 10^n, about `count` of them. */
export function niceTicks(max: number, count = 4): number[] {
  if (max <= 0) return [0, 1];
  const rough = max / count;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((m) => m * magnitude).find((s) => s >= rough) ?? 10 * magnitude;
  const ticks: number[] = [];
  for (let value = 0; value < max + step; value += step) {
    ticks.push(Math.round(value * 1e9) / 1e9);
    if (value >= max) break;
  }
  return ticks;
}

/** Index of the point nearest to x, for crosshairs that snap to data. */
export function nearestIndex(x: number, width: number, points: number): number {
  if (points <= 1) return 0;
  const index = Math.round((x / width) * (points - 1));
  return Math.min(points - 1, Math.max(0, index));
}

/** Which x labels to draw so they never collide: about `maxLabels`, evenly spaced. */
export function labelIndexes(points: number, maxLabels: number): number[] {
  if (points <= maxLabels) return Array.from({ length: points }, (_, i) => i);
  const every = Math.ceil(points / maxLabels);
  const indexes: number[] = [];
  for (let i = 0; i < points; i += every) indexes.push(i);
  return indexes;
}
