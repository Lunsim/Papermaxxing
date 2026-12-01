import { useState } from 'react'
import type { Paper } from '../api/client'

/** Page-1 thumbnail, or the "PDF" placeholder from the Figma. */
export function Thumb({ paper, size = 'h-14 w-11' }: { paper: Paper; size?: string }) {
  const [broken, setBroken] = useState(false)
  if (paper.has_thumb && !broken) {
    return (
      <img
        src={`/api/papers/${paper.id}/thumb.png`}
        alt=""
        className={`${size} shrink-0 border border-line bg-white object-cover object-top`}
        onError={() => setBroken(true)}
      />
    )
  }
  return (
    <div className={`${size} flex shrink-0 items-center justify-center border border-line bg-surface text-xs text-muted`}>PDF</div>
  )
}
