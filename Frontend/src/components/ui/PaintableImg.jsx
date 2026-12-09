import { useState, useMemo, useEffect, useRef } from 'react'
import { FiCamera, FiEdit3, FiRotateCcw, FiTrash2 } from 'react-icons/fi'

// Shared by E-Survey and E-Survey (WB IN): paint-on-image + helpers.

// ── paint (draw on image) ─────────────────────────────────────────────────────
// A stroke = { color, size, pts:[[x,y],...] }; x/y are 0..1 of the image,
// size is a fraction of image width → same drawing on screen at any zoom and in the PDF.
export const PAINT_COLORS = ['#ef4444', '#facc15', '#22c55e', '#3b82f6', '#ffffff', '#000000']
export const PAINT_SIZES  = [{ label: 'S', v: 0.003 }, { label: 'M', v: 0.006 }, { label: 'L', v: 0.011 }]

export function drawStrokes(ctx, strokes, ox, oy, rw, rh) {
  ctx.lineCap = 'round'; ctx.lineJoin = 'round'
  for (const st of strokes || []) {
    if (!st.pts?.length) continue
    ctx.strokeStyle = st.color; ctx.fillStyle = st.color
    ctx.lineWidth = Math.max(1, st.size * rw)
    ctx.beginPath()
    st.pts.forEach(([x, y], i) => { const px = ox + x * rw, py = oy + y * rh; i ? ctx.lineTo(px, py) : ctx.moveTo(px, py) })
    if (st.pts.length === 1) {
      const [x, y] = st.pts[0]
      ctx.arc(ox + x * rw, oy + y * rh, ctx.lineWidth / 2, 0, Math.PI * 2); ctx.fill()
    } else ctx.stroke()
  }
}

// returns { dataUrl, w, h } so the PDF can keep the original aspect ratio
// (strokes = paint marks to burn into the image)
export function loadImageForPdf(url, strokes) {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => {
      const canvas = document.createElement('canvas')
      canvas.width = img.naturalWidth
      canvas.height = img.naturalHeight
      const ctx = canvas.getContext('2d')
      ctx.drawImage(img, 0, 0)
      drawStrokes(ctx, strokes, 0, 0, img.naturalWidth, img.naturalHeight)
      resolve({ dataUrl: canvas.toDataURL('image/jpeg', 0.85), w: img.naturalWidth, h: img.naturalHeight })
    }
    img.onerror = reject
    img.src = url
  })
}

export function fmt(dt) {
  if (!dt) return '—'
  try {
    const d = new Date(String(dt).replace(' ', 'T'))
    if (isNaN(d.getTime())) return String(dt)
    const p = (n) => String(n).padStart(2, '0')
    return `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`
  } catch { return String(dt) }
}

export function SurveyImg({ url, onLoad }) {
  const [err, setErr] = useState(false)
  useEffect(() => setErr(false), [url])
  if (!url || err) return (
    <div className="w-full h-full flex flex-col items-center justify-center gap-3 text-white/20">
      <FiCamera size={52} />
      <p className="text-xs text-white/30 font-bold uppercase tracking-widest">No Image</p>
    </div>
  )
  return <img src={url} alt="survey" className="w-full h-full object-contain select-none" onLoad={onLoad} onError={() => setErr(true)} draggable={false} />
}

// Image + transparent canvas on top. paintMode=true → user can draw on it.
export function PaintableImg({ url, strokes, paintMode, color, size, onAddStroke }) {
  const boxRef = useRef(null), canvasRef = useRef(null)
  const [nat, setNat]   = useState(null)
  const [box, setBox]   = useState({ w: 0, h: 0 })
  const [live, setLive] = useState(null)

  useEffect(() => { setNat(null) }, [url])
  useEffect(() => {
    const el = boxRef.current; if (!el) return
    const ro = new ResizeObserver(() => setBox({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el); setBox({ w: el.clientWidth, h: el.clientHeight })
    return () => ro.disconnect()
  }, [])

  // where the picture really is inside the box (object-contain letterboxing)
  const rect = useMemo(() => {
    if (!nat || !box.w || !box.h) return null
    const s = Math.min(box.w / nat.w, box.h / nat.h)
    const w = nat.w * s, h = nat.h * s
    return { x: (box.w - w) / 2, y: (box.h - h) / 2, w, h }
  }, [nat, box])

  useEffect(() => {
    const cv = canvasRef.current; if (!cv || !rect) return
    const dpr = window.devicePixelRatio || 1
    cv.width = box.w * dpr; cv.height = box.h * dpr
    const ctx = cv.getContext('2d')
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    drawStrokes(ctx, live ? [...(strokes || []), live] : strokes, rect.x, rect.y, rect.w, rect.h)
  }, [strokes, live, rect, box])

  const pt = (e) => {
    const b = canvasRef.current.getBoundingClientRect()
    const x = (e.clientX - b.left - rect.x) / rect.w, y = (e.clientY - b.top - rect.y) / rect.h
    return [Math.min(1, Math.max(0, x)), Math.min(1, Math.max(0, y))]
  }
  const down = (e) => {
    if (!paintMode || !rect) return
    e.stopPropagation(); e.currentTarget.setPointerCapture(e.pointerId)
    setLive({ color, size, pts: [pt(e)] })
  }
  const move = (e) => { if (live) setLive(l => ({ ...l, pts: [...l.pts, pt(e)] })) }
  const up   = () => { if (live) { onAddStroke(live); setLive(null) } }

  return (
    <div ref={boxRef} className="relative w-full h-full">
      <SurveyImg url={url} onLoad={(e) => setNat({ w: e.target.naturalWidth, h: e.target.naturalHeight })} />
      <canvas ref={canvasRef} style={{ width: '100%', height: '100%', touchAction: 'none', cursor: paintMode ? 'crosshair' : 'default' }}
        className={`absolute inset-0 ${paintMode ? '' : 'pointer-events-none'}`}
        onMouseDown={(e) => paintMode && e.stopPropagation()}
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} />
    </div>
  )
}


// Floating toolbar: Paint toggle + colours / sizes / undo / clear
export function PaintToolbar({ paintMode, setPaintMode, color, setColor, size, setSize, onUndo, onClear }) {
  return (
    <div className="absolute top-3 left-1/2 -translate-x-1/2 z-10 flex items-center gap-2 bg-black/70 backdrop-blur border border-white/20 rounded-full px-2 py-1.5">
      <button type="button" onClick={() => setPaintMode(m => !m)}
        className={`flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-extrabold uppercase tracking-wider transition-all ${paintMode ? 'bg-emerald-500 text-white' : 'bg-white/10 text-white hover:bg-white/20'}`}>
        <FiEdit3 size={13} /> Paint
      </button>
      {paintMode && (<>
        {PAINT_COLORS.map(c => (
          <button key={c} type="button" onClick={() => setColor(c)} style={{ background: c }}
            className={`w-5 h-5 rounded-full border-2 transition-transform ${color === c ? 'border-emerald-400 scale-125' : 'border-white/40'}`} />
        ))}
        <span className="w-px h-4 bg-white/20" />
        {PAINT_SIZES.map(s => (
          <button key={s.label} type="button" onClick={() => setSize(s.v)}
            className={`w-6 h-6 rounded-full text-[10px] font-black ${size === s.v ? 'bg-white text-slate-900' : 'bg-white/10 text-white'}`}>{s.label}</button>
        ))}
        <span className="w-px h-4 bg-white/20" />
        <button type="button" title="Undo" onClick={onUndo} className="w-6 h-6 rounded-full bg-white/10 hover:bg-white/20 text-white flex items-center justify-center"><FiRotateCcw size={12} /></button>
        <button type="button" title="Clear all" onClick={onClear} className="w-6 h-6 rounded-full bg-white/10 hover:bg-red-500/60 text-white flex items-center justify-center"><FiTrash2 size={12} /></button>
      </>)}
    </div>
  )
}
