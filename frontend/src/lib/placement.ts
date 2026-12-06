/** Where popups may go: the visible window minus the reader's right-hand AI panel (when it's open). */
export function readingBounds() {
  const panel = document.querySelector<HTMLElement>('aside[aria-label="AI help"]')
  const right = panel ? panel.getBoundingClientRect().left : window.innerWidth
  return { left: 0, top: 0, right, bottom: window.innerHeight }
}

/**
 * Position a popup of size w×h next to an anchor rect, inside the reading area.
 * Prefers below the anchor, starting at its left edge; when that runs past the right edge it opens
 * leftwards (ending at the anchor's right edge); when there's no room below it opens above.
 */
export function placePopup(anchor: DOMRect, w: number, h: number, gap = 4, margin = 8) {
  const b = readingBounds()
  let left = anchor.left
  if (left + w > b.right - margin) left = anchor.right - w
  left = Math.max(b.left + margin, Math.min(left, b.right - margin - w))

  let top = anchor.bottom + gap
  if (top + h > b.bottom - margin && anchor.top - gap - h >= b.top + margin) top = anchor.top - gap - h
  top = Math.max(b.top + margin, Math.min(top, b.bottom - margin - h))
  return { left, top }
}
