import { useLayoutEffect, useRef, useState } from 'react'

const storageKey = 'orchestra.transcriptPercent'
const min = 35
const max = 70
const initial = 64

function savedSplit() {
  try {
    const value = Number(localStorage.getItem(storageKey))
    if (value >= min && value <= max) return value
  } catch { /* Storage may be disabled. */ }
  return initial
}

export function SessionDivider({ controls, onResize }: { controls: string; onResize: () => void }) {
  const [split, setSplit] = useState(savedSplit)
  const divider = useRef<HTMLDivElement>(null)
  const start = useRef<{ x: number; width: number; split: number }>()

  // Keep pointer updates local so dragging doesn't re-render the transcript.
  useLayoutEffect(() => {
    divider.current?.parentElement?.style.setProperty('--board-width', `${100 - split}%`)
    onResize()
  }, [split, onResize])

  function resize(value: number, save = true) {
    const next = Math.min(max, Math.max(min, Math.round(value * 10) / 10))
    setSplit(next)
    if (save) {
      try { localStorage.setItem(storageKey, String(next)) } catch { /* Keep in memory. */ }
    }
  }

  return (
    <div ref={divider} role="separator" tabIndex={0} aria-orientation="vertical"
      aria-label="Resize transcript and decision board" aria-controls={controls}
      aria-valuemin={min} aria-valuemax={max} aria-valuenow={split}
      aria-valuetext={`Transcript ${split}%, decision board ${(100 - split).toFixed(1)}%`}
      title="Drag or use arrow keys to resize. Double-click to reset."
      className="group relative hidden lg:flex w-3 shrink-0 cursor-col-resize touch-none select-none items-center justify-center focus-visible:outline-none"
      onPointerDown={e => {
        if (!e.isPrimary || e.button !== 0) return
        e.currentTarget.setPointerCapture(e.pointerId)
        start.current = { x: e.clientX, width: e.currentTarget.parentElement!.clientWidth, split }
      }}
      onPointerMove={e => {
        const origin = start.current
        if (!origin || !e.currentTarget.hasPointerCapture(e.pointerId)) return
        resize(origin.split + 100 * (e.clientX - origin.x) / origin.width, false)
      }}
      onLostPointerCapture={() => { start.current = undefined; resize(split) }}
      onDoubleClick={() => resize(initial)}
      onKeyDown={e => {
        const step = e.shiftKey ? 5 : 1
        const keys: Record<string, number> = {
          ArrowLeft: split - step, ArrowRight: split + step, Home: min, End: max, Enter: initial,
        }
        if (typeof keys[e.key] === "number") {
          e.preventDefault()
          resize(keys[e.key])
        }
      }}>
      <span className="absolute inset-y-0 w-px bg-[var(--c-border)] group-hover:bg-[var(--c-secondary)] group-focus-visible:bg-[var(--c-fg)]" />
      <span className="relative h-10 w-1 rounded-full bg-[var(--c-muted-2)] group-hover:bg-[var(--c-fg)] group-focus-visible:bg-[var(--c-fg)]" />
    </div>
  )
}
