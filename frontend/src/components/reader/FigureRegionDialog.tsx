import { useRef, useState, type PointerEvent } from 'react'
import type { Anchor } from '../../lib/interactions'
import { Modal } from '../ui/Modal'

type Region = NonNullable<Anchor['figure_region']>
const sides = ['left', 'top', 'right', 'bottom'] as const
const percentage = (fraction: number) => Math.round(Math.max(0, Math.min(1, fraction)) * 1000) / 10

export function FigureRegionOutline({ region }: { region: Region }) {
  return (
    <span
      aria-hidden="true"
      className="pointer-events-none absolute border-2 border-dashed border-black bg-black/10 outline outline-1 outline-white"
      style={{
        left: region.left * 100 + '%',
        top: region.top * 100 + '%',
        width: (region.right - region.left) * 100 + '%',
        height: (region.bottom - region.top) * 100 + '%',
      }}
    />
  )
}

export function FigureRegionDialog({ label, src, onClose, onSelect }: {
  label: string
  src: string
  onClose: () => void
  onSelect: (region: Region) => void
}) {
  const drag = useRef<{ pointerId: number; x: number; y: number } | null>(null)
  const [bounds, setBounds] = useState<Record<(typeof sides)[number], number | ''>>({
    left: 15, top: 15, right: 85, bottom: 85,
  })
  const [imageStatus, setImageStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const { left, top, right, bottom } = bounds
  const region = left !== '' && top !== '' && right !== '' && bottom !== '' &&
    left >= 0 && top >= 0 && right <= 100 && bottom <= 100 && left < right && top < bottom
    ? { left: left / 100, top: top / 100, right: right / 100, bottom: bottom / 100 }
    : null

  function point(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect()
    return { x: percentage((event.clientX - box.left) / box.width), y: percentage((event.clientY - box.top) / box.height) }
  }

  function start(event: PointerEvent<HTMLDivElement>) {
    if (imageStatus !== 'ready' || event.button !== 0 || !event.isPrimary) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { pointerId: event.pointerId, ...point(event) }
  }

  function resize(event: PointerEvent<HTMLDivElement>) {
    const origin = drag.current
    if (!origin || origin.pointerId !== event.pointerId) return
    const { x, y } = point(event)
    setBounds({ left: Math.min(origin.x, x), top: Math.min(origin.y, y), right: Math.max(origin.x, x), bottom: Math.max(origin.y, y) })
  }

  return (
    <Modal title={`Select a region · ${label}`} onClose={onClose} width="max-w-3xl">
      <p className="mb-3 hint">Drag a box over the part of the image you want to ask about, or enter the bounds below.</p>
      <div
        className="relative mx-auto w-fit max-w-full touch-none cursor-crosshair select-none"
        onPointerDown={start}
        onPointerMove={resize}
        onPointerUp={(event) => {
          const origin = drag.current
          if (origin?.pointerId !== event.pointerId) return
          const { x, y } = point(event)
          if (x !== origin.x || y !== origin.y) resize(event)
          drag.current = null
        }}
        onLostPointerCapture={() => { drag.current = null }}
      >
        <img
          className="block max-h-[50dvh] max-w-full bg-white"
          src={src}
          alt={label}
          draggable={false}
          onLoad={() => setImageStatus('ready')}
          onError={() => setImageStatus('error')}
        />
        {imageStatus === 'ready' && region && <FigureRegionOutline region={region} />}
      </div>
      {imageStatus === 'error' && <p role="alert" className="mt-2 text-sm text-danger">The figure image could not be loaded.</p>}
      <fieldset className="my-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <legend className="mb-1 text-xs">Region bounds (%)</legend>
        {sides.map((side) => (
          <label key={side} className="text-xs capitalize">
            {side}
            <input
              className="input mt-1"
              type="number"
              min={0}
              max={100}
              step="any"
              value={bounds[side]}
              onChange={(event) => setBounds({ ...bounds, [side]: event.target.value === '' ? '' : event.target.valueAsNumber })}
            />
          </label>
        ))}
      </fieldset>
      {!region && <p role="status" className="mb-2 text-sm text-danger">Choose bounds from 0 to 100 with a positive width and height.</p>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button
          type="button"
          className="btn-primary"
          disabled={imageStatus !== 'ready' || !region}
          onClick={() => { if (region) onSelect(region) }}
        >
          Ask about region
        </button>
      </div>
    </Modal>
  )
}
