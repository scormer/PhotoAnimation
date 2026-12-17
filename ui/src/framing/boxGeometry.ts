export const MIN_BOX_PX = 24;

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

/**
 * Accept a Transformer resize only if it stays inside the photo and above the minimum size.
 * Boxes must be measured without stroke (Transformer ignoreStroke): a full-width box, which is
 * the norm for a portrait photo in landscape output, would otherwise poke out by half the
 * stroke on both sides and every resize would be rejected.
 */
export function acceptResize<B extends Box>(oldBox: B, newBox: B, stageW: number, stageH: number, tol = 1): B {
  if (newBox.width < MIN_BOX_PX || newBox.height < MIN_BOX_PX) return oldBox;
  if (newBox.x < -tol || newBox.y < -tol) return oldBox;
  if (newBox.x + newBox.width > stageW + tol || newBox.y + newBox.height > stageH + tol) return oldBox;
  return newBox;
}

/** Largest stage size with the image aspect that fits in maxW x maxH. */
export function fitStage(imgW: number, imgH: number, maxW: number, maxH: number): [number, number] {
  const aspect = imgW / Math.max(1, imgH);
  let w = maxW;
  let h = Math.round(w / aspect);
  if (h > maxH) {
    h = maxH;
    w = Math.round(h * aspect);
  }
  return [w, h];
}
