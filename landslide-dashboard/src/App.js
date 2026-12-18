import { useEffect, useMemo, useState } from "react"
import { Line } from "react-chartjs-2"
import io from "socket.io-client"
import "chart.js/auto"
import "./App.css"

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:5000"
const socket = io(API_BASE, { autoConnect: true })
const UPDATE_INTERVAL = 5000
const MAX_POINTS = 100

const METRICS = [
  {
    key: "soilMoistureRelativePct",
    title: "Độ ẩm đất",
    unit: "%",
    description: "% tương đối của firmware (bảng ADC chưa hiệu chỉnh với đất)",
    color: "#38bdf8",
    digits: 2,
  },
  {
    key: "predictedPorePressureKpa",
    title: "Áp lực mao dẫn ước lượng",
    unit: "kPa",
    description: "Từ đường cong giữ nước (SWCC); âm = đất đang hút; không phải số đo",
    color: "#a78bfa",
    digits: 4,
  },
  {
    key: "acc_magnitude_mean_g",
    title: "Gia tốc tổng hợp trung bình",
    unit: "g",
    description: "Mean acceleration magnitude",
    color: "#34d399",
    digits: 5,
  },
  {
    key: "dynamic_rms_g",
    title: "RMS gia tốc động",
    unit: "g",
    description: "Dynamic acceleration RMS",
    color: "#fbbf24",
    digits: 5,
  },
  {
    key: "dynamic_variance_m_s4",
    title: "Phương sai gia tốc động",
    unit: "m/s⁴",
    description: "Dynamic acceleration variance",
    color: "#fb7185",
    digits: 6,
  },
  {
    key: "gyro_rms_deg_s",
    title: "RMS vận tốc góc",
    unit: "°/s",
    description: "Gyroscope RMS",
    color: "#22d3ee",
    digits: 5,
  },
  {
    key: "tilt_reference_mean_deg",
    title: "Góc nghiêng tham chiếu",
    unit: "°",
    description: "Mean reference tilt",
    color: "#c084fc",
    digits: 3,
  },
]

const numberValue = (value) => {
  if (value === null || value === undefined || value === "") return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

const formatValue = (value, digits = 2) => {
  const parsed = numberValue(value)
  return parsed === null
    ? "--"
    : parsed.toLocaleString("vi-VN", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      })
}

const getTimestamp = (item) =>
  item?.measurementTime || item?.receivedAt || item?.time || item?.createdAt || null

const formatTime = (value) => {
  if (!value) return "--"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleString("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    hour12: false,
  })
}

const getId = (item) =>
  item?._id || `${item?.schema || "sensor"}-${item?.packetSeq}-${item?.windowStartMillis}`

function App() {
  const [data, setData] = useState([])
  const [isLoading, setIsLoading] = useState(true)
  const [loadError, setLoadError] = useState("")
  const [activePage, setActivePage] = useState("dashboard")
  const [sensorOnline, setSensorOnline] = useState(false)
  const [lastSensorSeen, setLastSensorSeen] = useState(null)
  const [serverConnected, setServerConnected] = useState(socket.connected)

  const addReading = (reading) => {
    if (!reading) return
    setData((previous) => {
      const id = getId(reading)
      if (previous.some((item) => getId(item) === id)) return previous
      return [reading, ...previous].slice(0, MAX_POINTS)
    })
    setLastSensorSeen(getTimestamp(reading))
    setSensorOnline(true)
  }

  useEffect(() => {
    let mounted = true

    const loadHistory = async () => {
      try {
        const response = await fetch(`${API_BASE}/api/sensor/history?limit=${MAX_POINTS}`)
        if (!response.ok) throw new Error(`History API trả về HTTP ${response.status}`)
        const result = await response.json()
        const history = Array.isArray(result) ? result : result?.data || result?.history || []
        if (mounted) {
          setData([...history].reverse())
          setLoadError("")
        }
      } catch (error) {
        console.error("Không tải được lịch sử cảm biến:", error)
        if (mounted) setLoadError(error.message || "Không thể tải lịch sử dữ liệu")
      } finally {
        if (mounted) setIsLoading(false)
      }
    }

    const loadStatus = async () => {
      try {
        const response = await fetch(`${API_BASE}/api/sensor/status`)
        if (!response.ok) throw new Error(`Status API trả về HTTP ${response.status}`)
        const status = await response.json()
        if (!mounted) return
        setSensorOnline(Boolean(status.online))
        setLastSensorSeen(status.lastSeen || null)
      } catch (error) {
        if (mounted) setSensorOnline(false)
        console.error("Không tải được trạng thái cảm biến:", error)
      }
    }

    const loadLatest = async () => {
      try {
        const response = await fetch(`${API_BASE}/api/sensor/latest`)
        if (!response.ok) throw new Error(`Latest API trả về HTTP ${response.status}`)
        const latest = await response.json()
        if (mounted && latest && (latest._id || latest.packetSeq !== undefined)) addReading(latest)
      } catch (error) {
        console.error("Không tải được dữ liệu mới nhất:", error)
      }
    }

    const onConnect = () => setServerConnected(true)
    const onDisconnect = () => setServerConnected(false)
    const onSensorData = (reading) => addReading(reading)
    const onSensorStatus = (status) => {
      setSensorOnline(Boolean(status.online))
      setLastSensorSeen(status.lastSeen || null)
    }

    socket.on("connect", onConnect)
    socket.on("disconnect", onDisconnect)
    socket.on("sensor-data", onSensorData)
    socket.on("sensor-status", onSensorStatus)

    loadHistory()
    loadStatus()
    loadLatest()
    const timer = window.setInterval(() => {
      loadLatest()
      loadStatus()
    }, UPDATE_INTERVAL)

    return () => {
      mounted = false
      window.clearInterval(timer)
      socket.off("connect", onConnect)
      socket.off("disconnect", onDisconnect)
      socket.off("sensor-data", onSensorData)
      socket.off("sensor-status", onSensorStatus)
    }
  }, [])

  const latest = data[0] || null
  const chronologicalData = useMemo(() => [...data].reverse(), [data])
  const labels = chronologicalData.map((item) => {
    const timestamp = getTimestamp(item)
    if (!timestamp) return `#${item.packetSeq ?? ""}`
    const date = new Date(timestamp)
    return Number.isNaN(date.getTime())
      ? String(timestamp)
      : date.toLocaleTimeString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", hour12: false })
  })

  const chartData = (field, color, label) => ({
    labels,
    datasets: [{
      label,
      data: chronologicalData.map((item) => numberValue(item[field])),
      borderColor: color,
      backgroundColor: `${color}22`,
      borderWidth: 2,
      pointRadius: 2,
      pointHoverRadius: 5,
      tension: 0.25,
      spanGaps: true,
      fill: false,
    }],
  })

  const chartOptions = (unit) => ({
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: {
        callbacks: {
          label: (context) => `${formatValue(context.parsed.y, 5)} ${unit}`,
        },
      },
    },
    scales: {
      x: {
        ticks: { color: "#8fa3bd", maxTicksLimit: 7 },
        grid: { color: "rgba(148,163,184,0.08)" },
      },
      y: {
        title: { display: true, text: unit, color: "#8fa3bd" },
        ticks: { color: "#8fa3bd" },
        grid: { color: "rgba(148,163,184,0.10)" },
      },
    },
  })

  const aiStatus = latest?.aiPredictionStatus || (numberValue(latest?.predictedPorePressureKpa) !== null ? "success" : "unavailable")
  const aiOk = aiStatus === "success" || aiStatus === "ok" || aiStatus === "predicted"
  const rawSoil = latest?.soilRawMean ?? latest?.soilRaw
  const sampleCount = latest?.sampleCount
  const packetTime = getTimestamp(latest)

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">LS</div>
          <div>
            <h2>LANDSLIDE</h2>
            <p>IoT Monitoring System</p>
          </div>
        </div>

        <div className="sidebar-caption">WORKSPACE</div>
        <nav className="nav-menu">
          <button className={`nav-item ${activePage === "dashboard" ? "active" : ""}`} onClick={() => setActivePage("dashboard")}>
            <span>▦</span> Tổng quan
          </button>
          <button className={`nav-item ${activePage === "history" ? "active" : ""}`} onClick={() => setActivePage("history")}>
            <span>▤</span> Lịch sử dữ liệu
          </button>
        </nav>

        <div className="sidebar-bottom">
          <div className="connection-card">
            <span className={`connection-dot ${serverConnected ? "online" : "offline"}`} />
            <div>
              <strong>{serverConnected ? "Backend connected" : "Backend disconnected"}</strong>
              <small>{API_BASE}</small>
            </div>
          </div>
          <p className="sidebar-footnote">Landslide early-warning research prototype</p>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div>
            <div className="eyebrow">MONITORING / LIVE TELEMETRY</div>
            <h1>{activePage === "dashboard" ? "Giám sát sạt lở đất" : "Lịch sử dữ liệu cảm biến"}</h1>
            <p className="page-subtitle">Theo dõi độ ẩm đất, chuyển động và áp lực nước lỗ rỗng dự đoán.</p>
          </div>
          <div className={`device-status ${sensorOnline ? "is-online" : "is-offline"}`}>
            <span className="status-pulse" />
            {sensorOnline ? "SENSOR ONLINE" : "SENSOR OFFLINE"}
          </div>
        </header>

        {loadError && <div className="notice warning">Không tải được lịch sử ban đầu: {loadError}. Dashboard vẫn tiếp tục nhận dữ liệu realtime nếu Backend hoạt động.</div>}

        {isLoading ? (
          <div className="loading-panel">Đang tải dữ liệu cảm biến...</div>
        ) : (
          <>
            <section className="overview-strip">
              <div className="overview-item">
                <span className="overview-label">BẢN GHI MỚI NHẤT</span>
                <strong>{latest ? `#${latest.packetSeq ?? "--"}` : "--"}</strong>
              </div>
              <div className="overview-item">
                <span className="overview-label">THỜI GIAN ĐO</span>
                <strong className="overview-time">{formatTime(packetTime)}</strong>
              </div>
              <div className="overview-item">
                <span className="overview-label">SỐ MẪU / CỬA SỔ</span>
                <strong>{sampleCount ?? "--"} <small>samples</small></strong>
              </div>
              <div className="overview-item">
                <span className="overview-label">AI VIRTUAL SENSOR</span>
                <strong className={aiOk ? "text-success" : "text-warning"}>{aiOk ? "PREDICTED" : aiStatus.toUpperCase()}</strong>
              </div>
            </section>

            {activePage === "dashboard" ? (
              <>
                <section className="section-block">
                  <div className="section-heading">
                    <div>
                      <div className="eyebrow">KEY PARAMETERS</div>
                      <h2>Chỉ số hiện tại</h2>
                    </div>
                    <span className="section-note">Giá trị từ bản ghi mới nhất</span>
                  </div>

                  <div className="metric-grid">
                    {METRICS.map((metric) => (
                      <article className="metric-card" key={metric.key} style={{ "--metric-color": metric.color }}>
                        <div className="metric-topline">
                          <span className="metric-dot" />
                          <span className="metric-description">{metric.description}</span>
                        </div>
                        <div className="metric-title">{metric.title}</div>
                        <div className="metric-value">
                          {formatValue(latest?.[metric.key], metric.digits)}
                          <span>{metric.unit}</span>
                        </div>
                        <div className="metric-bottom">
                          <span>{metric.key === "predictedPorePressureKpa" ? "ƯỚC LƯỢNG" : "SENSOR FEATURE"}</span>
                          {metric.key === "predictedPorePressureKpa" && (
                            <span className={`mini-state ${aiOk ? "good" : "pending"}`}>{aiOk ? "AI OK" : "NO RESULT"}</span>
                          )}
                        </div>
                      </article>
                    ))}
                  </div>
                </section>

                <section className="section-block">
                  <div className="section-heading">
                    <div>
                      <div className="eyebrow">SOIL CONDITION</div>
                      <h2>Dữ liệu cảm biến độ ẩm</h2>
                    </div>
                  </div>
                  <div className="soil-panel">
                    <div>
                      <span className="panel-label">SOIL RAW MEAN</span>
                      <strong>{formatValue(rawSoil, 0)} <small>ADC</small></strong>
                      <p>Giá trị ADC trung bình đọc từ cảm biến độ ẩm điện dung.</p>
                    </div>
                    <div className="soil-divider" />
                    <div>
                      <span className="panel-label">CALIBRATED SOIL MOISTURE</span>
                      <strong>{formatValue(latest?.soilMoistureRelativePct, 2)} <small>%</small></strong>
                      <p>% của firmware, chưa hiệu chỉnh; dịch vụ ước lượng dùng ADC thô đã hiệu chỉnh sấy mẫu.</p>
                    </div>
                    <div className="soil-divider" />
                    <div>
                      <span className="panel-label">ESTIMATED MATRIC POTENTIAL</span>
                      <strong>{formatValue(latest?.predictedPorePressureKpa, 4)} <small>kPa</small></strong>
                      <p>Ước lượng từ độ ẩm qua đường cong giữ nước (âm = hút); không phải áp lực nước lỗ rỗng đo được.</p>
                    </div>
                  </div>
                </section>

                <section className="section-block">
                  <div className="section-heading">
                    <div>
                      <div className="eyebrow">TIME SERIES</div>
                      <h2>Diễn biến theo thời gian</h2>
                    </div>
                    <span className="section-note">Tối đa {MAX_POINTS} bản ghi gần nhất</span>
                  </div>
                  <div className="chart-grid">
                    <article className="chart-card">
                      <div className="chart-card-heading"><h3>Độ ẩm đất</h3><span>%</span></div>
                      <div className="chart-area"><Line data={chartData("soilMoistureRelativePct", "#38bdf8", "Độ ẩm đất")} options={chartOptions("%")} /></div>
                    </article>
                    <article className="chart-card">
                      <div className="chart-card-heading"><h3>Áp lực mao dẫn ước lượng (âm = hút)</h3><span>kPa</span></div>
                      <div className="chart-area"><Line data={chartData("predictedPorePressureKpa", "#a78bfa", "Áp lực mao dẫn ước lượng")} options={chartOptions("kPa")} /></div>
                    </article>
                    <article className="chart-card">
                      <div className="chart-card-heading"><h3>RMS gia tốc động</h3><span>g</span></div>
                      <div className="chart-area"><Line data={chartData("dynamic_rms_g", "#fbbf24", "Dynamic RMS")} options={chartOptions("g")} /></div>
                    </article>
                    <article className="chart-card">
                      <div className="chart-card-heading"><h3>RMS vận tốc góc</h3><span>°/s</span></div>
                      <div className="chart-area"><Line data={chartData("gyro_rms_deg_s", "#22d3ee", "Gyro RMS")} options={chartOptions("°/s")} /></div>
                    </article>
                  </div>
                </section>

                <section className="section-block">
                  <div className="section-heading">
                    <div><div className="eyebrow">LATEST PACKET</div><h2>Thông tin gói dữ liệu</h2></div>
                  </div>
                  <div className="packet-panel">
                    <div><span>Schema</span><strong>{latest?.schema || "--"}</strong></div>
                    <div><span>Packet sequence</span><strong>{latest?.packetSeq ?? "--"}</strong></div>
                    <div><span>Window start (ms)</span><strong>{latest?.windowStartMillis ?? "--"}</strong></div>
                    <div><span>Window end (ms)</span><strong>{latest?.windowEndMillis ?? "--"}</strong></div>
                    <div><span>AI model</span><strong>{latest?.aiModelName || "--"}</strong></div>
                    <div><span>AI predicted at</span><strong>{formatTime(latest?.aiPredictedAt)}</strong></div>
                    {latest?.aiError && <div className="packet-error"><span>AI error</span><strong>{latest.aiError}</strong></div>}
                  </div>
                </section>
              </>
            ) : (
              <section className="section-block">
                <div className="section-heading">
                  <div><div className="eyebrow">DATA LOG</div><h2>Các bản ghi gần đây</h2></div>
                  <span className="section-note">{data.length} bản ghi đang hiển thị</span>
                </div>
                <div className="table-wrap">
                  <table className="history-table">
                    <thead>
                      <tr>
                        <th>Thời gian</th>
                        <th>Seq</th>
                        <th>Độ ẩm (%)</th>
                        <th>Mao dẫn ước lượng (kPa)</th>
                        <th>Acc mean (g)</th>
                        <th>Dynamic RMS (g)</th>
                        <th>Variance (m/s⁴)</th>
                        <th>Gyro RMS (°/s)</th>
                        <th>Tilt (°)</th>
                        <th>AI status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.map((item) => {
                        const status = item.aiPredictionStatus || (numberValue(item.predictedPorePressureKpa) !== null ? "success" : "unavailable")
                        return (
                          <tr key={getId(item)}>
                            <td>{formatTime(getTimestamp(item))}</td>
                            <td>{item.packetSeq ?? "--"}</td>
                            <td>{formatValue(item.soilMoistureRelativePct, 2)}</td>
                            <td>{formatValue(item.predictedPorePressureKpa, 4)}</td>
                            <td>{formatValue(item.acc_magnitude_mean_g, 5)}</td>
                            <td>{formatValue(item.dynamic_rms_g, 5)}</td>
                            <td>{formatValue(item.dynamic_variance_m_s4, 6)}</td>
                            <td>{formatValue(item.gyro_rms_deg_s, 5)}</td>
                            <td>{formatValue(item.tilt_reference_mean_deg, 3)}</td>
                            <td><span className={`table-status ${status === "success" ? "good" : "pending"}`}>{status}</span></td>
                          </tr>
                        )
                      })}
                      {data.length === 0 && <tr><td colSpan="10" className="empty-row">Chưa có dữ liệu cảm biến.</td></tr>}
                    </tbody>
                  </table>
                </div>
              </section>
            )}
            <footer className="page-footer">
              <span>Last sensor packet: {formatTime(lastSensorSeen)}</span>
              <span>Backend: {serverConnected ? "Connected" : "Disconnected"}</span>
            </footer>
          </>
        )}
      </main>
    </div>
  )
}

export default App
