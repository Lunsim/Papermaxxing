export function GoalProgressBar({ value }: { value: number }) {
  const percent = Math.round(value * 100)

  return (
    <div className="max-w-56">
      <div className="mb-1 flex justify-between gap-2 text-xs text-muted">
        <span>Reading goal progress</span>
        <span>{percent}%</span>
      </div>
      <div
        className="h-2 border border-line"
        role="progressbar"
        aria-label="Reading goal progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
      >
        <div className="h-full bg-inverse-bg" style={{ width: `${percent}%` }} />
      </div>
    </div>
  )
}
