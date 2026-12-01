/** Outlined progress bar from the Figma, with its value next to it. */
export function ProgressBar({ value, label, width = 'w-28' }: { value: number; label?: string; width?: string }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100)
  return (
    <div className="flex items-center gap-3">
      <div
        className={`h-2.5 ${width} border border-line`}
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className="h-full bg-inverse-bg" style={{ width: `${pct}%` }} />
      </div>
      <span className="w-10 text-sm">{label ?? `${pct}%`}</span>
    </div>
  )
}
