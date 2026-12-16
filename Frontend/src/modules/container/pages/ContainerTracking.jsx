import React, { useState, useRef, useMemo } from 'react'
import Navbar from '../../../components/layout/Navbar'
import Footer from '../../../components/layout/Footer'
import { FiX, FiSearch, FiRefreshCw, FiUploadCloud, FiDownload } from 'react-icons/fi'
import { MdGpsFixed } from 'react-icons/md'
import * as XLSX from 'xlsx'
import { writeXlsx } from '../../../utils/excelDates'
import {
  useLazyGetContainerTrackingDataQuery,
  useGetContainerListQuery,
  useContainerTrackingUploadMutation,
} from '../../../store/api/ymsApi'
import { FilterExportBtn } from '../../../components/ui/FilterBar'

const COLUMNS = [
  { key: 'ContNo',        label: 'Container No' },
  { key: 'ContSize',      label: 'Size' },
  { key: 'ContTypeName',  label: 'Type' },
  { key: 'GateInDate',    label: 'Gate In Date',  isDate: true },
  { key: 'GateOutDate',   label: 'Gate Out Date', isDate: true },
  { key: 'ProcessName',   label: 'Process' },
  { key: 'Location',      label: 'Location' },
]

const PROCESS_COLORS = {
  Empty:    'text-emerald-600',
  Domestic: 'text-amber-600',
  Import:   'text-blue-600',
  Export:   'text-purple-600',
}

// "2026-12-14T12:59:00" -> "14-12-2026 12:59"
const formatDateTime = (value) => {
  if (!value) return ''
  const [date, time = ''] = String(value).split('T')
  const [y, m, d] = date.split('-')
  return `${d}-${m}-${y} ${time.slice(0, 5)}`.trim()
}

// Space / comma / semicolon / new line se alag karke, extra space hata kar container numbers ki list banata hai
const splitContainers = (text) =>
  String(text ?? '').toUpperCase().split(/[\s,;]+/).filter(Boolean)

const ContainerTracking = () => {
  const [fetchTracking, { data, isFetching }] = useLazyGetContainerTrackingDataQuery()
  const { data: containerListApi } = useGetContainerListQuery()
  const [uploadTracking, { isLoading: isUploading }] = useContainerTrackingUploadMutation()

  const [containers, setContainers]   = useState([])
  const [inputValue, setInputValue]   = useState('')
  const [error, setError]             = useState(null)
  const [hasQueried, setHasQueried]   = useState(false)
  const [dragActive, setDragActive]   = useState(false)
  const [showSuggestions, setShowSuggestions] = useState(false)
  const [activeSuggestion, setActiveSuggestion] = useState(-1)
  const [uploadRows, setUploadRows]   = useState(null)
  const fileInputRef = useRef(null)

  const rows = uploadRows ?? (Array.isArray(data?.data) ? data.data : [])
  const isLoadingResults = isFetching || isUploading

  const allContainerNos = useMemo(() => {
    const list = Array.isArray(containerListApi?.data) ? containerListApi.data : []
    return list.map((r) => String(r?.ContNo ?? '').trim().toUpperCase()).filter(Boolean)
  }, [containerListApi])

  const suggestions = useMemo(() => {
    const q = inputValue.trim().toUpperCase()
    if (!q) return []
    return allContainerNos
      .filter((no) => no.includes(q) && !containers.includes(no))
      .slice(0, 5)
  }, [inputValue, allContainerNos, containers])

  const addContainer = (val) => {
    const nos = splitContainers(val)
    if (nos.length) {
      setContainers((prev) => Array.from(new Set([...prev, ...nos])))
    }
    setInputValue('')
    setShowSuggestions(false)
    setActiveSuggestion(-1)
  }

  const handleInputKeyDown = (e) => {
    if (showSuggestions && suggestions.length && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      e.preventDefault()
      setActiveSuggestion((prev) => {
        const dir = e.key === 'ArrowDown' ? 1 : -1
        const next = prev + dir
        if (next < 0) return suggestions.length - 1
        if (next >= suggestions.length) return 0
        return next
      })
      return
    }
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault()
      if (showSuggestions && activeSuggestion >= 0 && suggestions[activeSuggestion]) {
        addContainer(suggestions[activeSuggestion])
      } else {
        addContainer(inputValue)
      }
    } else if (e.key === 'Escape') {
      setShowSuggestions(false)
      setActiveSuggestion(-1)
    } else if (e.key === 'Backspace' && !inputValue && containers.length) {
      setContainers((prev) => prev.slice(0, -1))
    }
  }

  const handleInputChange = (e) => {
    // Shuru ka space / comma turant hata do
    const value = e.target.value.toUpperCase().replace(/^[\s,;]+/, '')
    // Number ke baad space aaye to use alag container bana do
    if (/[\s,;]/.test(value)) {
      addContainer(value)
      return
    }
    setInputValue(value)
    setShowSuggestions(true)
    setActiveSuggestion(-1)
  }

  // Paste alag se handle: input box new line hata deta hai, jisse Excel ke numbers aapas me jud jaate hain
  const handlePaste = (e) => {
    const text = e.clipboardData.getData('text')
    if (!/[\s,;]/.test(text)) return
    e.preventDefault()
    addContainer(`${inputValue} ${text}`)
  }

  const removeContainer = (val) => {
    setContainers((prev) => prev.filter((c) => c !== val))
  }

  const handleShowContainer = async () => {
    setError(null)
    setHasQueried(true)
    setUploadRows(null)
    const list = Array.from(new Set([...containers, ...splitContainers(inputValue)]))
    if (!list.length) {
      setError('Enter at least one container number.')
      return
    }
    setContainers(list)
    setInputValue('')
    try {
      await fetchTracking(list.join(',')).unwrap()
    } catch (err) {
      setError(err?.data?.detail || err?.data?.message || err?.error || 'Failed to fetch container data.')
    }
  }

  const handleExport = () => {
    if (!rows.length) return
    const exportRows = rows.map((r) => {
      const out = {}
      COLUMNS.forEach(({ key, label, isDate }) => {
        out[label] = isDate ? formatDateTime(r[key]) : r[key] ?? ''
      })
      return out
    })
    const ws = XLSX.utils.json_to_sheet(exportRows)
    const wb = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(wb, ws, 'ContainerTracking')
    writeXlsx(wb, `ContainerTracking_${new Date().toISOString().split('T')[0]}.xlsx`)
  }

  const handleDownloadFormat = () => {
    const ws = XLSX.utils.aoa_to_sheet([['Container No']])
    const wb = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(wb, ws, 'Format')
    writeXlsx(wb, 'ContainerTracking_UploadFormat.xlsx')
  }

  const readFile = (file) => {
    if (!file) return
    const reader = new FileReader()
    reader.onload = async (evt) => {
      try {
        const wb = XLSX.read(evt.target.result, { type: 'binary' })
        const ws = wb.Sheets[wb.SheetNames[0]]
        const rowsFromFile = XLSX.utils.sheet_to_json(ws, { header: 1 })
        const nos = Array.from(new Set(
          rowsFromFile
            .flat()
            .map((v) => String(v ?? '').trim().toUpperCase())
            .filter((v) => v && v !== 'CONTAINER NO')
        ))
        if (!nos.length) {
          setError('No container numbers found in the uploaded file.')
          return
        }
        setError(null)
        setHasQueried(true)
        try {
          const res = await uploadTracking(nos).unwrap()
          setUploadRows(Array.isArray(res?.data) ? res.data : [])
        } catch (err) {
          setError(err?.data?.detail || err?.data?.message || err?.error || 'Failed to fetch data for uploaded containers.')
          setUploadRows([])
        }
      } catch {
        setError('Could not read the uploaded file.')
      }
    }
    reader.readAsBinaryString(file)
  }

  const handleFileInput = (e) => {
    readFile(e.target.files?.[0])
    e.target.value = ''
  }

  const handleDrop = (e) => {
    e.preventDefault()
    setDragActive(false)
    readFile(e.dataTransfer.files?.[0])
  }

  return (
    <div
      className="w-full min-h-screen relative overflow-hidden bg-cover bg-center"
      style={{ backgroundImage: "url('/Images/bgimageold.png')" }}
    >
      <div className="absolute inset-0 bg-white/70 backdrop-blur-[1px]" />

      <div className="relative z-10 flex flex-col min-h-screen">
        <Navbar />

        <main className="flex-1 px-4 sm:px-6 lg:px-8 py-8">
          <div className="w-full space-y-6">

            {/* Page Title */}
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-[#0e4a78] flex items-center justify-center shadow">
                <MdGpsFixed className="text-white text-xl" />
              </div>
              <div>
                <h1 className="text-2xl font-bold text-[#0e4a78]">Container Tracking</h1>
                <p className="text-slate-500 text-sm">Search containers to view their current status and location</p>
              </div>
            </div>

            {/* Search Card */}
            <div className="bg-white rounded-2xl shadow-lg border border-slate-200 overflow-visible">
              <div className="bg-gradient-to-r from-[#0e4a78] to-[#0a3b61] px-6 py-4 flex items-center gap-2 rounded-t-2xl">
                <FiSearch className="text-white text-base" />
                <h2 className="text-white font-bold text-base tracking-wide">Container Tracking</h2>
              </div>

              <div className="p-6 rounded-b-2xl">
                <div className="flex flex-col md:flex-row md:items-end gap-4">
                  <div className="flex-1 flex flex-col gap-1.5 relative">
                    <label className="text-xs font-bold text-slate-600 uppercase tracking-[0.12em]">
                      Cont No
                    </label>
                    <div className="flex flex-wrap items-center gap-2 w-full px-3 py-2 min-h-[46px] rounded-lg border border-slate-300 bg-white focus-within:ring-2 focus-within:ring-[#0e4a78] focus-within:border-[#0e4a78] shadow-sm transition-colors">
                      {containers.map((c) => (
                        <span
                          key={c}
                          className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-[#eaf1f7] border border-[#c9dbe9] text-[#0e4a78] text-sm font-semibold"
                        >
                          {c}
                          <button
                            type="button"
                            onClick={() => removeContainer(c)}
                            className="text-red-500 hover:text-red-700"
                          >
                            <FiX className="text-xs" />
                          </button>
                        </span>
                      ))}
                      <input
                        type="text"
                        value={inputValue}
                        onChange={handleInputChange}
                        onPaste={handlePaste}
                        onFocus={() => inputValue.trim() && setShowSuggestions(true)}
                        onKeyDown={handleInputKeyDown}
                        onBlur={() => {
                          setTimeout(() => setShowSuggestions(false), 120)
                          if (inputValue.trim()) addContainer(inputValue)
                        }}
                        placeholder={containers.length ? '' : 'Enter container no. and press Enter'}
                        className="flex-1 min-w-[160px] py-1 text-sm text-slate-800 placeholder-slate-400 focus:outline-none"
                      />
                    </div>

                    {showSuggestions && suggestions.length > 0 && (
                      <ul className="absolute top-full left-0 right-0 mt-1 z-20 bg-white rounded-lg border border-slate-200 shadow-lg max-h-56 overflow-y-auto">
                        {suggestions.map((no, idx) => (
                          <li
                            key={no}
                            onMouseDown={(e) => {
                              e.preventDefault()
                              addContainer(no)
                            }}
                            className={`px-3 py-2 text-sm cursor-pointer transition-colors ${
                              idx === activeSuggestion
                                ? 'bg-[#0e4a78] text-white'
                                : 'text-slate-700 hover:bg-[#eaf1f7]'
                            }`}
                          >
                            {no}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <button
                    onClick={handleShowContainer}
                    disabled={isFetching}
                    className="flex items-center gap-2 px-8 py-2.5 rounded-lg bg-[#0e4a78] text-white text-sm font-bold hover:bg-[#0a3b61] transition-colors shadow-md disabled:opacity-60 uppercase tracking-wide whitespace-nowrap"
                  >
                    {isFetching
                      ? <FiRefreshCw className="animate-spin text-base" />
                      : <FiSearch className="text-base" />
                    }
                    {isFetching ? 'Loading…' : 'Show Container'}
                  </button>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">

              {/* File Upload Card */}
              <div className="lg:col-span-1 bg-white rounded-2xl shadow-lg border border-slate-200 overflow-hidden h-fit">
                <div className="bg-gradient-to-r from-[#0e4a78] to-[#0a3b61] px-6 py-4 flex items-center gap-2">
                  <FiUploadCloud className="text-white text-base" />
                  <h2 className="text-white font-bold text-base tracking-wide">File Upload</h2>
                </div>

                <div className="p-5 space-y-3">
                  <button
                    onClick={handleDownloadFormat}
                    className="flex items-center gap-2 text-sm font-semibold text-[#0e4a78] hover:underline"
                  >
                    <FiDownload className="text-base" />
                    Download Excel Format
                  </button>

                  <div
                    onDragOver={(e) => { e.preventDefault(); setDragActive(true) }}
                    onDragLeave={() => setDragActive(false)}
                    onDrop={handleDrop}
                    onClick={() => fileInputRef.current?.click()}
                    className={`flex items-center justify-center text-center px-4 py-10 rounded-lg border-2 border-dashed cursor-pointer transition-colors
                      ${dragActive ? 'border-[#0e4a78] bg-[#eaf1f7]' : 'border-slate-300 bg-slate-50 hover:border-slate-400'}`}
                  >
                    <p className="text-slate-500 text-sm font-medium">
                      {isUploading ? 'Uploading…' : 'Drop files here to upload'}
                    </p>
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".xls,.xlsx"
                      className="hidden"
                      onChange={handleFileInput}
                    />
                  </div>

                  <p className="text-xs font-bold text-red-500">UPLOAD ONLY XLS/XLSX FILE</p>
                </div>
              </div>

              {/* Results Card */}
              <div className="lg:col-span-3 bg-white rounded-2xl shadow-lg border border-slate-200 overflow-hidden">
                <div className="bg-gradient-to-r from-[#0e4a78] to-[#0a3b61] px-6 py-4 flex items-center justify-between gap-3">
                  <h2 className="text-white font-bold text-base tracking-wide">View Container Detail</h2>
                  <div className="flex items-center gap-2">
                    <FilterExportBtn onClick={handleExport} disabled={!rows.length} />
                  </div>
                </div>

                <div className="overflow-x-auto">
                  {error ? (
                    <div className="px-8 py-12 text-center">
                      <div className="text-red-500 font-semibold text-sm">{error}</div>
                    </div>
                  ) : isLoadingResults ? (
                    <div className="px-8 py-12 flex flex-col items-center gap-3 text-slate-400">
                      <div className="w-10 h-10 border-2 border-slate-200 border-t-[#0e4a78] rounded-full animate-spin" />
                      <p className="text-sm font-medium">Loading container data…</p>
                    </div>
                  ) : !hasQueried ? (
                    <div className="px-8 py-14 text-center">
                      <div className="w-12 h-12 mx-auto mb-3 rounded-full bg-slate-100 flex items-center justify-center">
                        <MdGpsFixed className="text-slate-400 text-xl" />
                      </div>
                      <p className="text-slate-400 text-sm font-medium">
                        Enter container numbers above and click <strong className="text-slate-600">Show Container</strong> to view details.
                      </p>
                    </div>
                  ) : rows.length === 0 ? (
                    <div className="px-8 py-12 text-center text-slate-400 text-sm">
                      No records found for the given container(s).
                    </div>
                  ) : (
                    <table className="min-w-full text-sm">
                      <thead>
                        <tr className="bg-slate-50 border-b border-slate-200">
                          {COLUMNS.map((col) => (
                            <th
                              key={col.key}
                              className="px-4 py-3 text-left text-xs font-bold text-slate-500 uppercase tracking-wider whitespace-nowrap"
                            >
                              {col.label}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {rows.map((row, index) => (
                          <tr
                            key={index}
                            className={`transition-colors ${index % 2 === 0 ? 'bg-white' : 'bg-slate-50/50'} hover:bg-blue-50/50`}
                          >
                            {COLUMNS.map((col) => {
                              const raw = row[col.key]
                              const value = col.isDate ? formatDateTime(raw) : raw
                              const display = value != null && value !== '' ? String(value) : <span className="text-slate-300">—</span>
                              const isProcess = col.key === 'ProcessName'
                              return (
                                <td
                                  key={col.key}
                                  className={`px-4 py-3 whitespace-nowrap ${
                                    col.key === 'ContNo'
                                      ? 'text-slate-800 font-semibold'
                                      : isProcess
                                      ? `font-semibold ${PROCESS_COLORS[raw] || 'text-slate-600'}`
                                      : 'text-slate-600'
                                  }`}
                                >
                                  {display}
                                </td>
                              )
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>

                {rows.length > 0 && !isLoadingResults && (
                  <div className="px-6 py-3 bg-slate-50 border-t border-slate-100 text-xs text-slate-500">
                    <span>Showing <strong className="text-slate-700">{rows.length}</strong> records</span>
                  </div>
                )}
              </div>

            </div>

          </div>
        </main>

        <Footer />
      </div>
    </div>
  )
}

export default ContainerTracking