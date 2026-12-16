import { useState, useMemo, useEffect, useRef, useCallback } from 'react'
import { motion } from 'framer-motion'
import * as XLSX from 'xlsx'
import { writeXlsx } from '../../../utils/excelDates'
import jsPDF from 'jspdf'
import {
  FiSearch, FiRefreshCw, FiChevronUp, FiChevronDown, FiX,
  FiMessageSquare, FiArrowLeft, FiArrowRight,
  FiCalendar, FiCheckCircle, FiAlertTriangle,
  FiEye, FiFileText, FiShield,
} from 'react-icons/fi'
import { MdQrCodeScanner } from 'react-icons/md'
import Navbar from '../../../components/layout/Navbar'
import Footer from '../../../components/layout/Footer'
import { useLazyGetWbinSurveyQuery } from '../../../store/api/ymsApi'
import { FilterExportBtn } from '../../../components/ui/FilterBar'
import { buildAssetUrl } from '../../../config/api'
import { useSelector } from 'react-redux'
import { selectAuthUser } from '../../../store/slices/authSlice'
import {
  PaintableImg, PaintToolbar, PAINT_COLORS, PAINT_SIZES, loadImageForPdf, fmt,
} from '../../../components/ui/PaintableImg'

// E-Survey (WB IN) — same flow as E-Survey, data comes from the
// Gate → WB In Survey API (/v1/container/wbin-survey).

const COMPANY = {
  name:  'GATEWAY DISTRIPARKS PVT LTD. - SAHNEWAL',
  addr1: 'Gateway Distriparks (Sahnewal), Sahnewal,',
  addr2: 'Ludhiana - 141 120, Punjab.',
  email: 'esurvey@gdlsahnewal.com',
}

// 6 images from the WB IN API
const SIDES = [
  { key: 'left',        imgKey: 'Left1',  name: 'Left Side',    short: 'L',  remarkKey: 'leftRemark'        },
  { key: 'right',       imgKey: 'Right1', name: 'Right Side',   short: 'R',  remarkKey: 'rightRemark'       },
  { key: 'top',         imgKey: 'Top1',   name: 'Top View',     short: 'T',  remarkKey: 'topRemark'         },
  { key: 'leftDamage',  imgKey: 'Left2',  name: 'Left Damage',  short: 'LD', remarkKey: 'leftDamageRemark',  damage: true },
  { key: 'rightDamage', imgKey: 'Right2', name: 'Right Damage', short: 'RD', remarkKey: 'rightDamageRemark', damage: true },
  { key: 'topDamage',   imgKey: 'Top2',   name: 'Top Damage',   short: 'TD', remarkKey: 'topDamageRemark',   damage: true },
]
const STEPS = [
  ...SIDES.map((s, i) => ({ id: i + 1, label: s.name.replace(' Side', '').replace(' View', '').replace('Damage', 'Dmg') })),
  { id: SIDES.length + 1, label: 'Report' },
]
const REPORT_STEP = STEPS.length

function getImageUrl(row, key) {
  const raw = row?.[key]
  if (!raw) return null
  const rel = String(raw).replace(/^\/?stitching_outputs\//, '')
  return rel ? buildAssetUrl(`/v1/container/img?p=${rel}`) : null
}

const todayStr = () => {
  const d = new Date(), p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

// DB me path ho sakta hai par server pe file nahi, isliye image load karke check karte hain.
const okImages = new Set()

function probeImage(url) {
  if (!url) return Promise.resolve(false)
  if (okImages.has(url)) return Promise.resolve(true)
  return new Promise((resolve) => {
    const img = new Image()
    img.onload  = () => { okImages.add(url); resolve(true) }
    img.onerror = () => resolve(false)
    img.src = url
  })
}

// Sirf wahi buttons dikhte hain jinki image sach me available hai.
// Check tabhi hota hai jab row screen par aaye.
function RowImages({ row }) {
  const ref = useRef(null)
  const [found, setFound] = useState(null) // null = checking

  useEffect(() => {
    let cancelled = false
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return
      observer.disconnect()
      const items = SIDES.map(s => ({ ...s, url: getImageUrl(row, s.imgKey) }))
      Promise.all(items.map(i => probeImage(i.url))).then(ok => {
        if (!cancelled) setFound(items.filter((_, n) => ok[n]))
      })
    })
    observer.observe(ref.current)
    return () => { cancelled = true; observer.disconnect() }
  }, [row])

  return (
    <div ref={ref} className="flex items-center gap-1 min-h-[28px]">
      {found === null && <span className="text-slate-300 text-xs animate-pulse">…</span>}
      {found?.length === 0 && <span className="text-slate-300 text-xs">—</span>}
      {found?.map(s => (
        <a key={s.key} href={s.url} target="_blank" rel="noreferrer" title={`View ${s.name}`}
          className={`w-7 h-7 rounded-lg border text-[9px] font-black flex items-center justify-center transition-all ${
            s.damage
              ? 'bg-red-50 text-red-600 border-red-200 hover:bg-red-600 hover:text-white'
              : 'bg-slate-100 text-slate-700 border-slate-300 hover:bg-[#0e4a78] hover:text-white'
          }`}>
          {s.short}
        </a>
      ))}
    </div>
  )
}

function SortIcon({ col, sortField, sortDir }) {
  return (
    <span className="inline-flex flex-col ml-1 align-middle">
      <FiChevronUp   className={`w-3 h-3 ${sortField === col && sortDir === 'asc'  ? 'text-white' : 'text-white/30'}`} />
      <FiChevronDown className={`w-3 h-3 -mt-0.5 ${sortField === col && sortDir === 'desc' ? 'text-white' : 'text-white/30'}`} />
    </span>
  )
}

const emptyForm = {
  leftRemark: '', rightRemark: '', topRemark: '',
  leftDamageRemark: '', rightDamageRemark: '', topDamageRemark: '',
  containerNo: '', vehicleNo: '', containerSize: '', containerType: '',
  transactionType: '', documentNo: '', surveyBy: '',
  overallRemark: '', placeOfInspection: '', inspectionRequestedOf: '',
}

export default function ESurveyWbIn() {
  const authUser = useSelector(selectAuthUser)
  const loggedInName = authUser?.first_name || authUser?.username || authUser?.name || 'Unknown'

  const [fromDate,    setFromDate]    = useState(todayStr)
  const [toDate,      setToDate]      = useState(todayStr)
  const [containerNo, setContainerNo] = useState('')
  const [sortField,   setSortField]   = useState('SurveyTime')
  const [sortDir,     setSortDir]     = useState('desc')
  const [activeSurvey, setActiveSurvey] = useState(null)
  const [step,  setStep]  = useState(1)
  const [zoom,  setZoom]  = useState(1)
  const [form,  setForm]  = useState(emptyForm)
  const [paint, setPaint] = useState({})
  const [paintMode,  setPaintMode]  = useState(false)
  const [paintColor, setPaintColor] = useState(PAINT_COLORS[0])
  const [paintSize,  setPaintSize]  = useState(PAINT_SIZES[1].v)

  const imgRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [drag,     setDrag]     = useState({ x: 0, y: 0, sl: 0, st: 0 })

  const [fetchWbin, { data, isFetching, isError }] = useLazyGetWbinSurveyQuery()

  const fetched = useRef(false)
  useEffect(() => {
    if (fetched.current) return
    fetched.current = true
    fetchWbin({ from_date: fromDate, to_date: toDate })
  }, []) // eslint-disable-line

  const handleSearch = () => fetchWbin({
    ...(fromDate           ? { from_date:    fromDate }           : {}),
    ...(toDate             ? { to_date:      toDate }             : {}),
    ...(containerNo.trim() ? { container_no: containerNo.trim() } : {}),
  })
  const handleClear = () => {
    const t = todayStr()
    setFromDate(t); setToDate(t); setContainerNo('')
    fetchWbin({ from_date: t, to_date: t })
  }

  // pan / zoom
  useEffect(() => {
    const el = imgRef.current; if (!el) return
    const onWheel = (e) => { e.preventDefault(); setZoom(z => e.deltaY < 0 ? Math.min(8, z + 0.2) : Math.max(1, z - 0.2)) }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [step, activeSurvey])
  const startDrag = (e) => { if (!imgRef.current) return; setDragging(true); setDrag({ x: e.clientX, y: e.clientY, sl: imgRef.current.scrollLeft, st: imgRef.current.scrollTop }) }
  const onDrag    = (e) => { if (!dragging || !imgRef.current) return; imgRef.current.scrollLeft = drag.sl - (e.clientX - drag.x); imgRef.current.scrollTop = drag.st - (e.clientY - drag.y) }
  const endDrag   = () => setDragging(false)

  const surveys = useMemo(() => {
    const raw = Array.isArray(data?.data) ? [...data.data] : []
    return raw.sort((a, b) => {
      const av = String(a[sortField] ?? ''), bv = String(b[sortField] ?? '')
      return sortDir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av)
    })
  }, [data, sortField, sortDir])

  const handleSort = (f) => {
    setSortDir(sortField === f ? (sortDir === 'asc' ? 'desc' : 'asc') : 'desc')
    setSortField(f)
  }

  const startSurvey = (sv) => {
    setActiveSurvey(sv); setStep(1); setZoom(1); setPaint({}); setPaintMode(false)
    setForm({
      ...emptyForm,
      containerNo: sv.ContNo || '', containerSize: sv.ContainerSize || '',
      containerType: sv.ContainerType || '', documentNo: sv.DocumentNo || '',
      vehicleNo: sv.TrailerNo || '', transactionType: sv.Process || '',
    })
  }
  const cancelSurvey = () => { setActiveSurvey(null); setZoom(1); setPaint({}); setPaintMode(false) }
  const nextStep = () => { if (step < REPORT_STEP) { setStep(s => s + 1); setZoom(1) } }
  const prevStep = () => { if (step > 1) { setStep(s => s - 1); setZoom(1) } }
  const addStroke  = (key, st) => setPaint(p => ({ ...p, [key]: [...(p[key] || []), st] }))
  const undoStroke = (key) => setPaint(p => ({ ...p, [key]: (p[key] || []).slice(0, -1) }))
  const clearPaint = (key) => setPaint(p => ({ ...p, [key]: [] }))
  const handleChange = (k, v) => setForm(f => ({ ...f, [k]: v }))

  // ── PDF: "SURVEY REPORT CONTAINER CONDITION" (same format as E-Survey) ─────
  const downloadPDF = useCallback(async (sv, f) => {
    const doc = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' })
    const W = doc.internal.pageSize.getWidth()
    const H = doc.internal.pageSize.getHeight()
    const M = 10, CW = W - 2 * M, CX = W / 2

    doc.setDrawColor(0, 0, 0); doc.setTextColor(0, 0, 0)

    // company header
    doc.setFont('helvetica', 'bold'); doc.setFontSize(14)
    doc.text(COMPANY.name, CX, 14, { align: 'center' })
    doc.setFont('helvetica', 'normal'); doc.setFontSize(8)
    doc.text(COMPANY.addr1, CX, 19.5, { align: 'center' })
    doc.text(COMPANY.addr2, CX, 23.5, { align: 'center' })
    doc.setFontSize(8.5)
    doc.text(`E-mail : ${COMPANY.email}`, CX, 29, { align: 'center' })
    doc.setLineWidth(0.4); doc.line(M, 34, W - M, 34)

    // SL NO / DATE
    doc.setFont('helvetica', 'bold'); doc.setFontSize(8.5)
    doc.text(`SL NO : ${sv.SurveyId ?? sv.ContMasterID ?? '—'}`, M, 40.5)
    doc.text(`DATE : ${fmt(sv.SurveyTime || toDate).slice(0, 10)}`, W - M, 40.5, { align: 'right' })

    // title
    const TITLE = 'SURVEY REPORT CONTAINER CONDITION'
    doc.setFontSize(12)
    doc.text(TITLE, CX, 47, { align: 'center' })
    const tw = doc.getTextWidth(TITLE)
    doc.setLineWidth(0.3); doc.line(CX - tw / 2, 48.2, CX + tw / 2, 48.2)

    // requested by
    doc.setFont('helvetica', 'normal'); doc.setFontSize(8.5)
    doc.text('THIS INSPECTION HAS BEEN CARRIED OUT AT THE REQUEST OF', CX, 54, { align: 'center' })
    doc.text('M/S :', M, 60)
    doc.setFont('helvetica', 'bold')
    doc.text(String(f.inspectionRequestedOf || sv.ShippingLine || ''), M + 10, 59.5)
    doc.setLineWidth(0.2); doc.line(M + 9, 60.8, W - M, 60.8)

    // Incoming / Outgoing / Off Hire / On Hire — WB IN is always Incoming
    const opts = ['Incoming', 'Outgoing', 'Off Hire', 'On Hire']
    const activeOpt = 'Incoming'
    const TY = 67
    doc.setFontSize(9)
    const wOf = (t, bold) => { doc.setFont('helvetica', bold ? 'bold' : 'normal'); return doc.getTextWidth(t) }
    const SEP = ' / '
    const sepW = wOf(SEP, false)
    const totalW = opts.reduce((a, o) => a + wOf(o, o === activeOpt), 0) + sepW * (opts.length - 1)
    let ox = CX - totalW / 2
    opts.forEach((o, i) => {
      const b = o === activeOpt, w = wOf(o, b)
      doc.setFont('helvetica', b ? 'bold' : 'normal')
      doc.setTextColor(b ? 0 : 110, b ? 0 : 110, b ? 0 : 110)
      doc.text(o, ox, TY)
      if (b) { doc.setLineWidth(0.3); doc.line(ox, TY + 0.9, ox + w, TY + 0.9) }
      ox += w
      if (i < opts.length - 1) {
        doc.setFont('helvetica', 'normal'); doc.setTextColor(110, 110, 110)
        doc.text(SEP, ox, TY); ox += sepW
      }
    })
    doc.setTextColor(0, 0, 0)

    const lv = (label, value, x, y) => {
      doc.setFont('helvetica', 'bold'); doc.setFontSize(8)
      doc.text(label, x, y)
      const lw = doc.getTextWidth(label) + 1.5
      doc.setFont('helvetica', 'normal')
      doc.text(String(value ?? '—'), x + lw, y)
    }

    // container info box
    const IB_Y = 74, IB_H = 16
    doc.setLineWidth(0.3)
    doc.rect(M, IB_Y, CW, IB_H)
    doc.line(M, IB_Y + IB_H / 2, W - M, IB_Y + IB_H / 2)
    const r1 = IB_Y + 5.2, r2 = IB_Y + IB_H / 2 + 5.2
    lv('Container No:',     f.containerNo   || sv.ContNo        || '—', M + 2,   r1)
    lv('Size:',             f.containerSize || sv.ContainerSize || '—', M + 55,  r1)
    lv('Type:',             f.containerType || sv.ContainerType || '—', M + 85,  r1)
    lv('Document No:',      f.documentNo    || sv.DocumentNo    || '—', M + 115, r1)
    lv('Vehicle No:',       f.vehicleNo     || '—',                     M + 2,   r2)
    lv('Transaction Type:', f.transactionType || '—',                   M + 55,  r2)
    lv('Gate In Date:',     fmt(sv.GateInDate),                         M + 115, r2)

    // remarks table
    const HALF = CW / 2, LH = 3.6
    const remarkRows = [
      [['LeftSide Remark:',      f.leftRemark],        ['RightSide Remark:',        f.rightRemark]],
      [['TopSide Remark:',       f.topRemark],         ['Overall Remark:',          f.overallRemark]],
      [['LeftDamage Remark:',    f.leftDamageRemark],  ['RightDamage Remark:',      f.rightDamageRemark]],
      [['TopDamage Remark:',     f.topDamageRemark],   ['Place of Inspection:',     f.placeOfInspection]],
      [['Survey by/Presence of:', f.surveyBy || loggedInName], ['Shipping Line:',   sv.ShippingLine]],
    ]
    const measured = remarkRows.map(row => {
      const cells = row.map(([label, value]) => {
        doc.setFont('helvetica', 'bold'); doc.setFontSize(8)
        const lw = doc.getTextWidth(label) + 1.5
        doc.setFont('helvetica', 'normal')
        const lines = doc.splitTextToSize(String(value || '—'), HALF - 4 - lw)
        return { label, lw, lines }
      })
      return { cells, h: Math.max(...cells.map(c => c.lines.length)) * LH + 3.6 }
    })
    const RT_Y = IB_Y + IB_H + 6
    const RT_H = measured.reduce((a, r) => a + r.h, 0)
    doc.setLineWidth(0.3)
    doc.rect(M, RT_Y, CW, RT_H)
    doc.line(CX, RT_Y, CX, RT_Y + RT_H)
    let ry = RT_Y
    measured.forEach((row, i) => {
      if (i > 0) doc.line(M, ry, W - M, ry)
      row.cells.forEach((c, ci) => {
        const x = M + ci * HALF + 2
        doc.setFont('helvetica', 'bold'); doc.setFontSize(8)
        doc.text(c.label, x, ry + 5)
        doc.setFont('helvetica', 'normal')
        c.lines.forEach((ln, li) => doc.text(ln, x + c.lw, ry + 5 + li * LH))
      })
      ry += row.h
    })

    // images: [Left | Right] / [Top | Top Dmg] / [Left Dmg | Right Dmg]
    const IMG_TOP = RT_Y + RT_H + 5
    const IMG_BOTTOM = H - 34
    const availH = Math.max(IMG_BOTTOM - IMG_TOP, 90)
    const rh = availH / 3
    const cell = (label, imgKey, key, col, row) => ({
      label, key, url: getImageUrl(sv, imgKey), x: M + col * HALF, y: IMG_TOP + row * rh, w: HALF, h: rh,
    })
    const cells = [
      cell('LEFT SIDE',    'Left1',  'left',        0, 0), cell('RIGHT SIDE',   'Right1', 'right',       1, 0),
      cell('TOP VIEW',     'Top1',   'top',         0, 1), cell('TOP DAMAGE',   'Top2',   'topDamage',   1, 1),
      cell('LEFT DAMAGE',  'Left2',  'leftDamage',  0, 2), cell('RIGHT DAMAGE', 'Right2', 'rightDamage', 1, 2),
    ]
    const LABEL_H = 6
    for (const c of cells) {
      doc.setDrawColor(0, 0, 0); doc.setLineWidth(0.3)
      doc.rect(c.x, c.y, c.w, c.h)
      doc.setTextColor(0, 0, 0); doc.setFont('helvetica', 'bold'); doc.setFontSize(7)
      doc.text(c.label, c.x + 2, c.y + 4)
      const boxX = c.x + 1, boxY = c.y + LABEL_H, boxW = c.w - 2, boxH = c.h - LABEL_H - 1
      let drawn = false
      if (c.url) {
        try {
          const { dataUrl, w, h } = await loadImageForPdf(c.url, paint[c.key])
          const s = Math.min(boxW / w, boxH / h)
          const dw = w * s, dh = h * s
          doc.addImage(dataUrl, 'JPEG', boxX + (boxW - dw) / 2, boxY + (boxH - dh) / 2, dw, dh, undefined, 'FAST')
          drawn = true
        } catch { /* placeholder below */ }
      }
      if (!drawn) {
        doc.setFont('helvetica', 'normal'); doc.setFontSize(8); doc.setTextColor(150, 150, 150)
        doc.text('No Image', c.x + c.w / 2, c.y + c.h / 2 + 2, { align: 'center' })
        doc.setTextColor(0, 0, 0)
      }
    }

    // signature + note
    doc.setLineWidth(0.3)
    doc.line(W - M - 50, H - 24, W - M, H - 24)
    doc.setFont('helvetica', 'bold'); doc.setFontSize(8.5)
    doc.text('GDL SURVEYOR', W - M, H - 19.5, { align: 'right' })
    doc.setFontSize(7)
    const noteLabel = 'Issue without Prejudice Note : '
    doc.text(noteLabel, M, H - 11)
    const noteLabelW = doc.getTextWidth(noteLabel)
    doc.setFont('helvetica', 'normal')
    doc.text('This report will be destroyed after 6 months unless we receive & query from the Applicant for survey', M + noteLabelW, H - 11)

    doc.save(`esurvey-wbin-${sv.ContNo || 'report'}-${String(toDate).slice(0, 10)}.pdf`)
  }, [loggedInName, toDate, paint])

  const handleSubmit = async (e) => {
    e.preventDefault()
    await downloadPDF(activeSurvey, form)
    cancelSurvey()
  }

  const handleExport = () => {
    if (!surveys.length) return
    const ws = XLSX.utils.json_to_sheet(surveys.map(r => ({
      'Container No': r.ContNo, 'Size': r.ContainerSize, 'Type': r.ContainerType, 'Process': r.Process,
      'Shipping Line': r.ShippingLine, 'Document No': r.DocumentNo, 'Status': r.ContainerStatus,
      'Trailer No': r.TrailerNo, 'Survey Time': fmt(r.SurveyTime), 'Gate In': fmt(r.GateInDate),
    })))
    const wb = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(wb, ws, 'E-Survey WB IN')
    writeXlsx(wb, `esurvey-wbin-${fromDate}_${toDate}.xlsx`)
  }

  // ── WIZARD VIEW ────────────────────────────────────────────────────────────
  if (activeSurvey) {
    const side   = step < REPORT_STEP ? SIDES[step - 1] : null
    const imgUrl = side ? getImageUrl(activeSurvey, side.imgKey) : null

    return (
      <div className="h-screen flex flex-col overflow-hidden bg-cover bg-center"
        style={{ backgroundImage: "url('/Images/bgimageold.png')" }}>
        <div className="absolute inset-0 bg-slate-900/85 backdrop-blur-sm" />
        <div className="relative z-10 flex flex-col h-full overflow-hidden">
          <Navbar />
          <div className="flex-1 min-h-0 flex flex-col px-4 sm:px-6 pt-2 pb-2 gap-2 overflow-hidden">

            {/* header bar */}
            <div className="shrink-0 bg-gradient-to-r from-[#0e4a78] via-[#0b3e66] to-[#072c4a] rounded-xl shadow-xl border border-white/10 px-4 py-2.5 flex items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-lg bg-white/15 flex items-center justify-center shrink-0">
                  <MdQrCodeScanner className="text-white text-lg" />
                </div>
                <div>
                  <p className="text-[9px] text-blue-200/70 font-black uppercase tracking-widest leading-none">E-Survey (WB IN) · Container Inspection</p>
                  <p className="text-white font-black text-base tracking-wide leading-tight">{activeSurvey.ContNo}</p>
                  <p className="text-white/50 text-[10px]">{activeSurvey.GateName || 'WB IN'} &nbsp;·&nbsp; {fmt(activeSurvey.SurveyTime)}</p>
                </div>
              </div>
              <div className="hidden sm:flex items-center gap-1.5">
                {STEPS.map((s, i) => {
                  const active = step === s.id, done = step > s.id
                  return (
                    <div key={s.id} className="flex items-center gap-1">
                      <div className={`w-7 h-7 rounded-full flex items-center justify-center font-bold text-xs shadow ring-2 transition-all
                        ${active ? 'bg-emerald-500 text-white ring-emerald-400/30 scale-110' : done ? 'bg-emerald-400/20 text-emerald-400 ring-emerald-400/20' : 'bg-white/10 text-white/30 ring-transparent'}`}>
                        {done ? <FiCheckCircle size={12} /> : s.id}
                      </div>
                      <span className={`text-[9px] font-extrabold uppercase tracking-wider ${active ? 'text-emerald-400' : done ? 'text-emerald-500/50' : 'text-white/25'}`}>{s.label}</span>
                      {i < STEPS.length - 1 && <div className={`w-3 h-px mx-0.5 ${done ? 'bg-emerald-400/50' : 'bg-white/10'}`} />}
                    </div>
                  )
                })}
              </div>
              <button onClick={cancelSurvey} className="w-8 h-8 rounded-lg bg-white/10 hover:bg-red-500/30 border border-white/20 text-white flex items-center justify-center transition-all shrink-0">
                <FiX size={15} />
              </button>
            </div>

            <div className="flex-1 min-h-0 flex flex-col">

              {/* image steps */}
              {step < REPORT_STEP && side && (
                <motion.div key={step} initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.2 }}
                  className="flex-1 min-h-0 flex flex-col gap-2">
                  <div className="flex-1 min-h-0 relative bg-slate-900/80 rounded-xl overflow-hidden ring-1 ring-white/10 shadow-inner group">
                    <div ref={imgRef} onMouseDown={startDrag} onMouseMove={onDrag} onMouseUp={endDrag} onMouseLeave={endDrag}
                      className={`w-full h-full overflow-auto ${dragging ? 'cursor-grabbing' : 'cursor-grab'}`}>
                      <div className="m-auto flex items-center justify-center origin-center transition-transform duration-100"
                        style={{ width: `${zoom * 100}%`, height: `${zoom * 100}%` }}>
                        <PaintableImg url={imgUrl} strokes={paint[side.key]} paintMode={paintMode}
                          color={paintColor} size={paintSize} onAddStroke={(st) => addStroke(side.key, st)} />
                      </div>
                    </div>
                    {imgUrl && (
                      <PaintToolbar paintMode={paintMode} setPaintMode={setPaintMode} color={paintColor} setColor={setPaintColor}
                        size={paintSize} setSize={setPaintSize} onUndo={() => undoStroke(side.key)} onClear={() => clearPaint(side.key)} />
                    )}
                    <div className={`absolute top-3 left-3 backdrop-blur border text-white px-3 py-1.5 rounded-full text-[11px] font-bold tracking-widest uppercase pointer-events-none ${
                      side.damage ? 'bg-red-600/70 border-red-300/40' : 'bg-black/60 border-white/20'
                    }`}>{side.name}</div>
                    {imgUrl && <div className="absolute top-3 right-3 bg-black/60 backdrop-blur border border-white/10 rounded-xl px-3 py-1.5 pointer-events-none"><span className="text-white text-[10px] font-black">{Math.round(zoom * 100)}%</span></div>}
                    <div className="absolute bottom-3 left-1/2 -translate-x-1/2 bg-black/40 backdrop-blur border border-white/10 rounded-full px-3 py-1 opacity-0 group-hover:opacity-100 pointer-events-none transition-opacity">
                      <span className="text-white/50 text-[9px] font-semibold">Scroll to zoom · Drag to pan</span>
                    </div>
                  </div>

                  <div className="shrink-0 bg-white/95 rounded-xl px-3 py-2.5 shadow-xl border border-slate-300 flex items-center gap-2">
                    <div className="relative flex-1">
                      <FiMessageSquare className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={13} />
                      <input value={form[side.remarkKey]} onChange={e => handleChange(side.remarkKey, e.target.value)}
                        placeholder={`${side.name} — damage remarks…`}
                        className="w-full pl-9 pr-3 py-2 rounded-lg border-2 border-slate-200 bg-slate-50 focus:bg-white focus:border-[#0e4a78]/40 focus:ring-2 focus:ring-[#0e4a78]/10 outline-none text-slate-800 text-sm font-semibold transition-all placeholder:text-slate-400 placeholder:font-normal" />
                    </div>
                    <div className="flex gap-2 shrink-0">
                      {step > 1 && (
                        <button onClick={prevStep} className="flex items-center gap-1.5 px-3 py-2 rounded-lg border-2 border-slate-200 bg-white hover:bg-slate-50 font-bold text-sm text-slate-500 transition-all active:scale-95">
                          <FiArrowLeft size={13} /> Back
                        </button>
                      )}
                      <button onClick={nextStep} className="flex items-center gap-1.5 px-5 py-2 rounded-lg bg-gradient-to-r from-emerald-500 to-emerald-600 hover:from-emerald-400 hover:to-emerald-500 text-white text-sm font-extrabold shadow-lg shadow-emerald-500/25 hover:-translate-y-0.5 active:scale-95 transition-all">
                        {step === REPORT_STEP - 1 ? 'View Report' : 'Next'} <FiArrowRight size={13} />
                      </button>
                    </div>
                  </div>
                </motion.div>
              )}

              {/* report step */}
              {step === REPORT_STEP && (
                <motion.div initial={{ opacity: 0, y: 15 }} animate={{ opacity: 1, y: 0 }}
                  className="flex-1 min-h-0 flex flex-col overflow-hidden">
                  <form onSubmit={handleSubmit} className="flex-1 min-h-0 flex gap-2 overflow-hidden">
                    <div className="grid grid-cols-2 grid-rows-3 gap-1.5 w-[50%] shrink-0 min-h-0">
                      {SIDES.map(s => (
                        <div key={s.key} className="min-h-0 flex flex-col bg-slate-900/80 rounded-xl overflow-hidden ring-1 ring-white/10">
                          <div className="flex-1 min-h-0 relative">
                            <PaintableImg url={getImageUrl(activeSurvey, s.imgKey)} strokes={paint[s.key]} />
                            <div className={`absolute top-1.5 left-2 backdrop-blur border text-white px-2 py-0.5 rounded-full text-[9px] font-bold tracking-widest uppercase pointer-events-none ${
                              s.damage ? 'bg-red-600/70 border-red-300/40' : 'bg-black/60 border-white/20'
                            }`}>{s.name}</div>
                          </div>
                          <div className="shrink-0 bg-slate-800/60 px-2 py-1.5 border-t border-white/10">
                            <input value={form[s.remarkKey]} onChange={e => handleChange(s.remarkKey, e.target.value)}
                              placeholder={`${s.name} remarks…`}
                              className="w-full bg-white/10 border border-white/20 rounded-lg px-2.5 py-1 text-[11px] text-white placeholder:text-white/30 outline-none focus:border-blue-400/50 transition-all" />
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="flex-1 min-h-0 flex flex-col bg-white/95 rounded-xl shadow-2xl border border-slate-300 overflow-hidden">
                      <div className="shrink-0 px-4 py-2.5 bg-gradient-to-r from-[#0e4a78] to-[#0a3b61] flex items-center gap-2">
                        <FiFileText className="text-white" size={14} />
                        <h3 className="text-white font-bold text-xs uppercase tracking-widest">Inspection Report</h3>
                        <span className="ml-auto text-blue-200 text-[11px] font-semibold">{activeSurvey.ContNo}</span>
                      </div>
                      <div className="flex-1 min-h-0 p-3 grid grid-cols-2 gap-x-3 gap-y-2 content-start overflow-y-auto">
                        {[
                          { label: 'Container No', key: 'containerNo', required: true, span: 1 },
                          { label: 'Vehicle No',   key: 'vehicleNo',      span: 1 },
                          { label: 'Size',         key: 'containerSize',  span: 1 },
                          { label: 'Type',         key: 'containerType',  span: 1 },
                          { label: 'Transaction',  key: 'transactionType', span: 1 },
                          { label: 'Document No',  key: 'documentNo',     span: 1 },
                          { label: 'Survey By',    key: 'surveyBy',       span: 2 },
                          { label: 'Location',     key: 'placeOfInspection', span: 2 },
                          { label: 'Requested By', key: 'inspectionRequestedOf', span: 2 },
                          { label: 'Final Remark', key: 'overallRemark',  span: 2 },
                        ].map(({ label, key, required, span }) => (
                          <div key={key} className={`flex flex-col gap-0.5 ${span === 2 ? 'col-span-2' : ''}`}>
                            <label className="text-[9px] font-extrabold uppercase tracking-wider text-slate-400">
                              {label}{required && <span className="text-rose-500 ml-0.5">*</span>}
                            </label>
                            <input value={form[key]} onChange={e => handleChange(key, e.target.value)} required={required}
                              className="rounded-lg border-2 border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800 focus:bg-white focus:border-[#0e4a78] focus:ring-2 focus:ring-[#0e4a78]/10 outline-none transition-all" />
                          </div>
                        ))}
                      </div>
                      <div className="shrink-0 px-3 py-2.5 bg-slate-50 border-t border-slate-200 flex justify-between items-center">
                        <button type="button" onClick={prevStep}
                          className="flex items-center gap-1.5 px-4 py-2 rounded-lg border-2 border-slate-200 bg-white text-slate-500 text-xs font-bold hover:bg-slate-50 transition-all active:scale-95">
                          <FiArrowLeft size={12} /> Back
                        </button>
                        <button type="submit"
                          className="flex items-center gap-2 px-6 py-2 rounded-lg bg-gradient-to-r from-[#0e4a78] to-[#0a3b61] hover:from-[#0b3e66] hover:to-[#08304f] text-white text-xs font-extrabold tracking-widest shadow-lg hover:-translate-y-0.5 active:scale-95 transition-all">
                          <FiShield size={13} /> SUBMIT &amp; DOWNLOAD PDF
                        </button>
                      </div>
                    </div>
                  </form>
                </motion.div>
              )}
            </div>
          </div>
        </div>
      </div>
    )
  }

  // ── TABLE VIEW ─────────────────────────────────────────────────────────────
  const COLS = [
    { label: 'Container No',  field: 'ContNo' },
    { label: 'Process',       field: 'Process' },
    { label: 'Shipping Line', field: 'ShippingLine' },
    { label: 'Survey Time',   field: 'SurveyTime' },
    { label: 'Gate In',       field: 'GateInDate' },
    { label: 'Status',        field: 'ContainerStatus' },
    { label: 'Size / Type',   field: 'ContainerSize' },
    { label: 'Images',        field: null },
    { label: 'Survey',        field: null },
  ]
  return (
    <div className="w-full min-h-screen relative overflow-hidden bg-cover bg-center"
      style={{ backgroundImage: "url('/Images/bgimageold.png')" }}>
      <div className="absolute inset-0 bg-white/70 backdrop-blur-[1px]" />
      <div className="relative z-10 flex flex-col min-h-screen">
        <Navbar />
        <main className="flex-1 px-4 sm:px-6 pb-10">

          <header className="flex flex-wrap items-end justify-between gap-4 py-6">
            <div>
              <p className="text-xs uppercase tracking-[0.2em] text-slate-500 font-semibold">Container Management</p>
              <h1 className="text-2xl sm:text-3xl font-bold text-[#0e4a78] flex items-center gap-2 mt-0.5"><MdQrCodeScanner /> E-Survey (WB IN)</h1>
              <p className="text-slate-500 mt-0.5 text-sm">{surveys.length.toLocaleString()} total records</p>
            </div>
            <div className="bg-gradient-to-br from-[#0e4a78] to-[#0a3b61] rounded-xl shadow-lg px-5 py-3 text-white">
              <p className="text-xs uppercase tracking-wider font-semibold text-blue-100">Total</p>
              <p className="text-3xl font-bold">{surveys.length.toLocaleString()}</p>
            </div>
          </header>

          {/* filters */}
          <div className="bg-white/95 rounded-xl shadow-lg border border-slate-300 px-4 py-3 mb-4 flex flex-wrap gap-3 items-end">
            {[['From Date', fromDate, setFromDate], ['To Date', toDate, setToDate]].map(([lbl, val, set]) => (
              <div key={lbl} className="flex flex-col gap-1">
                <label className="text-xs font-semibold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                  <FiCalendar className="text-[#0e4a78]" size={11} /> {lbl}
                </label>
                <input type="date" value={val} onChange={e => set(e.target.value)}
                  className="border-2 border-slate-300 rounded-lg px-3 py-2 text-sm bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-[#0e4a78]/30 focus:border-[#0e4a78] transition-all" />
              </div>
            ))}
            <div className="flex flex-col gap-1 flex-1 min-w-[200px]">
              <label className="text-xs font-semibold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                <FiSearch className="text-[#0e4a78]" size={11} /> Container No
              </label>
              <input value={containerNo} onChange={e => setContainerNo(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && handleSearch()} placeholder="Search container…"
                className="border-2 border-slate-300 rounded-lg px-3 py-2 text-sm bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-[#0e4a78]/30 focus:border-[#0e4a78] transition-all" />
            </div>
            <button onClick={handleClear}
              className="px-4 py-2 rounded-lg border-2 border-slate-300 text-slate-600 text-sm font-semibold hover:bg-slate-50 transition-all">Clear</button>
            <button onClick={handleSearch} disabled={isFetching}
              className="flex items-center gap-2 bg-gradient-to-r from-[#0e4a78] to-[#0a3b61] text-white px-5 py-2 rounded-lg text-sm font-semibold shadow-md disabled:opacity-60">
              <FiRefreshCw className={isFetching ? 'animate-spin' : ''} size={13} />
              {isFetching ? 'Loading…' : 'Search'}
            </button>
          </div>

          <section className="bg-white/95 rounded-2xl shadow-xl border border-slate-300 overflow-hidden">
            <div className="bg-gradient-to-r from-[#0e4a78] via-[#0b3e66] to-[#072c4a] text-white px-4 sm:px-6 py-3 flex items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-lg bg-white/15 flex items-center justify-center"><MdQrCodeScanner className="text-lg" /></div>
                <div>
                  <p className="font-semibold text-base">E-Survey (WB IN) Register</p>
                  <p className="text-xs text-white/60">{surveys.length.toLocaleString()} records</p>
                </div>
              </div>
              <FilterExportBtn onClick={handleExport} disabled={!surveys.length} />
            </div>

            {isFetching && (
              <div className="py-20 flex flex-col items-center gap-3 text-slate-500">
                <div className="w-10 h-10 rounded-full border-4 border-[#0e4a78]/20 border-t-[#0e4a78] animate-spin" />
                <span className="text-sm font-medium">Loading survey records…</span>
              </div>
            )}
            {isError && !isFetching && (
              <div className="py-16 text-center text-red-600 font-medium text-sm">
                <FiAlertTriangle className="mx-auto text-3xl mb-2" />
                Failed to load data. Check backend connection.
              </div>
            )}

            {!isFetching && !isError && (
              <div className="overflow-x-auto">
                <table className="w-full text-sm border-collapse">
                  <thead>
                    <tr className="bg-gradient-to-r from-[#0e4a78] to-[#0a3b61] text-white text-xs">
                      <th className="px-3 py-3 text-left font-semibold uppercase tracking-wider w-10 border-r border-white/10">#</th>
                      {COLS.map(({ label, field }) => (
                        <th key={label} onClick={() => field && handleSort(field)}
                          className={`px-3 py-3 text-left font-semibold uppercase tracking-wider whitespace-nowrap border-r border-white/10 last:border-r-0 ${field ? 'cursor-pointer hover:bg-white/10' : ''}`}>
                          <span className="flex items-center gap-0.5">
                            {label}{field && <SortIcon col={field} sortField={sortField} sortDir={sortDir} />}
                          </span>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {surveys.length === 0 ? (
                      <tr><td colSpan={COLS.length + 1} className="py-16 text-center">
                        <FiSearch className="mx-auto text-4xl text-slate-300 mb-3" />
                        <p className="text-slate-500 font-medium">No records found</p>
                      </td></tr>
                    ) : surveys.map((r, idx) => (
                      <tr key={r.ContMasterID ?? r.ContNo ?? idx}
                        className={`hover:bg-gradient-to-r hover:from-blue-50 hover:to-transparent transition-all ${idx % 2 === 0 ? 'bg-white' : 'bg-slate-50/40'}`}>
                        <td className="px-3 py-3 text-[10px] text-slate-400 font-medium border-r border-slate-100">{idx + 1}</td>
                        <td className="px-3 py-3 border-r border-slate-100">
                          <span className="inline-flex items-center px-2.5 py-1 rounded-full bg-blue-100 text-[#0e4a78] font-black font-mono text-xs">{r.ContNo || '—'}</span>
                          {r.DocumentNo && <div className="text-[10px] text-slate-400 mt-0.5 pl-1">{r.DocumentNo}</div>}
                        </td>
                        <td className="px-3 py-3 text-[11px] text-slate-600 font-medium border-r border-slate-100">{r.Process || '—'}</td>
                        <td className="px-3 py-3 text-[11px] text-slate-600 border-r border-slate-100">{r.ShippingLine || '—'}</td>
                        <td className="px-3 py-3 text-[11px] text-slate-700 border-r border-slate-100 whitespace-nowrap">{fmt(r.SurveyTime)}</td>
                        <td className="px-3 py-3 text-[11px] text-slate-500 border-r border-slate-100 whitespace-nowrap">{fmt(r.GateInDate)}</td>
                        <td className="px-3 py-3 border-r border-slate-100">
                          {r.ContainerStatus
                            ? <span className="inline-block px-2 py-1 rounded-lg text-[10px] font-semibold bg-blue-100 text-blue-700">{r.ContainerStatus}</span>
                            : <span className="text-slate-300 text-xs">—</span>}
                        </td>
                        <td className="px-3 py-3 border-r border-slate-100 text-center">
                          <p className="text-xs font-bold text-slate-700">{r.ContainerSize || '—'}</p>
                          <p className="text-[10px] text-slate-400">{r.ContainerType || ''}</p>
                        </td>
                        <td className="px-3 py-3 border-r border-slate-100">
                          <RowImages row={r} />
                        </td>
                        <td className="px-3 py-3 text-center">
                          <button onClick={() => startSurvey(r)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#0e4a78]/25 text-[#0e4a78] text-[10px] font-bold hover:bg-[#0e4a78] hover:text-white transition-all">
                            <FiEye size={11} /> View
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </main>
        <Footer />
      </div>
    </div>
  )
}