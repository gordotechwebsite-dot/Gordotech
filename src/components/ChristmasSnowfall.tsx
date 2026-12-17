import React from 'react'

type DepthLayer = 'far' | 'mid' | 'near'

interface Snowflake {
  id: number
  layer: DepthLayer
  left: number
  size: number
  duration: number
  delay: number
  swayDuration: number
  opacity: number
  blur: number
  variant: 0 | 1 | 2
}

// 32 elegant snowflakes across 3 depth layers (far, mid, near) — airy and never floods the screen
const LAYER_SPECS: { layer: DepthLayer; count: number; minSize: number; maxSize: number; minDur: number; maxDur: number; minOp: number; maxOp: number; blur: number }[] = [
  { layer: 'far',  count: 14, minSize: 6,  maxSize: 9,  minDur: 18, maxDur: 24, minOp: 0.22, maxOp: 0.34, blur: 0.9 },
  { layer: 'mid',  count: 12, minSize: 11, maxSize: 15, minDur: 12, maxDur: 16, minOp: 0.40, maxOp: 0.56, blur: 0 },
  { layer: 'near', count: 6,  minSize: 17, maxSize: 22, minDur: 9,  maxDur: 12, minOp: 0.58, maxOp: 0.74, blur: 0 },
]

const SNOWFLAKES: Snowflake[] = (() => {
  const list: Snowflake[] = []
  let id = 0
  for (const spec of LAYER_SPECS) {
    for (let i = 0; i < spec.count; i++) {
      const seed = ((id * 41 + 17) % 100) / 100
      const seed2 = ((id * 67 + 23) % 100) / 100
      const left = ((i + 0.5) / spec.count) * 96 + 2 + (seed - 0.5) * 4
      const size = Math.round(spec.minSize + seed * (spec.maxSize - spec.minSize))
      const duration = +(spec.minDur + seed2 * (spec.maxDur - spec.minDur)).toFixed(1)
      const delay = -+(((i + seed) / spec.count) * duration).toFixed(1)
      const swayDuration = +(3.8 + seed * 3.2).toFixed(1)
      const opacity = +(spec.minOp + seed2 * (spec.maxOp - spec.minOp)).toFixed(2)
      const variant: 0 | 1 | 2 = spec.layer === 'far' ? (i % 2 === 0 ? 2 : 0) : (i % 2 === 0 ? 1 : 0)
      list.push({ id, layer: spec.layer, left, size, duration, delay, swayDuration, opacity, blur: spec.blur, variant })
      id++
    }
  }
  return list
})()

function CrystalIcon({ variant, size }: { variant: 0 | 1 | 2; size: number }) {
  if (variant === 2) {
    return (
      <svg width={size} height={size} viewBox="0 0 12 12" fill="currentColor" aria-hidden="true">
        <circle cx="6" cy="6" r="4.8" />
      </svg>
    )
  }
  if (variant === 1) {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
        <line x1="12" y1="2" x2="12" y2="22" />
        <line x1="3.34" y1="7" x2="20.66" y2="17" />
        <line x1="20.66" y1="7" x2="3.34" y2="17" />
        <polyline points="9.5,5 12,7.5 14.5,5" />
        <polyline points="9.5,19 12,16.5 14.5,19" />
        <polyline points="5.5,11 8.5,10 7.5,7" />
        <polyline points="18.5,13 15.5,14 16.5,17" />
        <polyline points="16.5,7 15.5,10 18.5,11" />
        <polyline points="7.5,17 8.5,14 5.5,13" />
      </svg>
    )
  }
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
      <line x1="12" y1="2" x2="12" y2="22" />
      <line x1="2" y1="12" x2="22" y2="12" />
      <line x1="4.93" y1="4.93" x2="19.07" y2="19.07" />
      <line x1="19.07" y1="4.93" x2="4.93" y2="19.07" />
      <circle cx="12" cy="12" r="2" fill="currentColor" stroke="none" />
    </svg>
  )
}

export const ChristmasSnowfall: React.FC<{ isDarkMode: boolean }> = ({ isDarkMode }) => {
  return (
    <div
      className="christmas-snowfall fixed inset-0 pointer-events-none overflow-hidden select-none z-[60]"
      aria-hidden="true"
    >
      {SNOWFLAKES.map((flake) => {
        const glow = isDarkMode
          ? 'drop-shadow(0 0 4px rgba(186, 230, 253, 0.75))'
          : 'drop-shadow(0 0 3px rgba(147, 197, 253, 0.7))'
        const filter = flake.blur ? `blur(${flake.blur}px) ${glow}` : glow
        return (
          <span
            key={flake.id}
            className="christmas-snowflake-drop"
            style={{
              left: `${flake.left}%`,
              animationDuration: `${flake.duration}s`,
              animationDelay: `${flake.delay}s`,
            }}
          >
            <span
              className="christmas-snowflake-sway"
              style={{
                animationDuration: `${flake.swayDuration}s`,
                opacity: flake.opacity,
                color: isDarkMode ? '#ffffff' : '#7dd3fc',
                filter,
              }}
            >
              <CrystalIcon variant={flake.variant} size={flake.size} />
            </span>
          </span>
        )
      })}
    </div>
  )
}

export default ChristmasSnowfall
