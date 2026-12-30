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
    description: "Độ ẩm tương đối theo hiệu chuẩn hai điểm ADC",
    color: "#38bdf8",
    digits: 2,
  },
  {
    key: "predictedPorePressureKpa",
    title: "Áp lực nước lỗ rỗng dự đoán (AI)",
    unit: "kPa",
    description: "Giá trị ước lượng từ cảm biến ảo AI",
    color: "#a78bfa",
    digits: 4,
  },
  {
    key: "landslideClass",
    title: "Trạng thái sạt lở dự đoán (AI2)",
    unit: "",
    description: "Phân loại Normal / Warning / Critical",
    color: "#f97316",
    digits: 0,
  },
  {
    key: "acc_magnitude_mean_g",
    title: "Độ lớn gia tốc trung bình",
    unit: "g",
    description: "Trung bình độ lớn gia tốc",
    color: "#34d399",
    digits: 5,
  },
  {
    key: "dynamic_rms_g",
    title: "RMS gia tốc dao động",
    unit: "g",
    description: "RMS thành phần gia tốc động",
    color: "#fbbf24",
    digits: 5,
  },
  {
    key: "dynamic_variance_m_s4",
    title: "Phương sai gia tốc dao động",
    unit: "m/s⁴",
    description: "Mức phân tán gia tốc động",
    color: "#fb7185",
    digits: 6,
  },
  {
    key: "gyro_rms_deg_s",
    title: "RMS vận tốc góc con quay",
    unit: "°/s",
    description: "RMS dữ liệu con quay hồi chuyển",
    color: "#22d3ee",
    digits: 5,
  },
  {
    key: "tilt_reference_mean_deg",
    title: "Góc nghiêng trung bình",
    unit: "°",
    description: "Góc nghiêng tham chiếu trung bình",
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

const classText = (value) => {
  if (value === "Normal") return "Bình thường"
  if (value === "Warning") return "Cảnh báo"
  if (value === "Critical") return "Nguy cơ cao"
  return "--"
}

const classTone = (value) => {
  if (value === "Normal") return "class-normal"
  if (value === "Warning") return "class-warning"
  if (value === "Critical") return "class-critical"
  return "class-unavailable"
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
  item?._id || `${item?.schema || item?.dataType || "sensor"}-${item?.packetSeq}-${item?.windowStartMillis ?? ""}`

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
  const ai2Status = latest?.landslidePredictionStatus || "unavailable"
  const ai2Class = latest?.landslideClass || null
  const ai2Ok = ai2Status === "success" && Boolean(ai2Class)
  const forecastResult = latest?.flumeForecast || null
  const forecastOk = forecastResult?.status === "success"
  const forecastHasSignal = forecastOk && forecastResult.source !== "NONE"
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
            <h1>{activePage === "dashboard" ? "Giám sát mô hình sạt lở đất" : "Lịch sử đo đạc cảm biến"}</h1>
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
              <div className="overview-item">
                <span className="overview-label">AI LANDSLIDE CLASSIFIER</span>
                <strong className={ai2Ok ? classTone(ai2Class) : "text-warning"}>
                  {ai2Ok ? classText(ai2Class) : ai2Status.toUpperCase()}
                </strong>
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
                          {metric.key === "landslideClass"
                            ? (ai2Ok ? classText(ai2Class) : "--")
                            : formatValue(latest?.[metric.key], metric.digits)}
                          {metric.unit && <span>{metric.unit}</span>}
                        </div>
                        <div className="metric-bottom">
                          <span>{metric.key === "predictedPorePressureKpa" ? "AI ESTIMATION" : "SENSOR FEATURE"}</span>
                          {metric.key === "landslideClass" && (
                            <span className={`mini-state ${ai2Ok ? "good" : "pending"}`}>{ai2Ok ? "AI2 OK" : "NO RESULT"}</span>
                          )}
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
                      <p>Độ ẩm đã hiệu chuẩn, được gửi sang AI để dự đoán PWP.</p>
                    </div>
                    <div className="soil-divider" />
                    <div>
                      <span className="panel-label">PREDICTED PORE PRESSURE</span>
                      <strong>{formatValue(latest?.predictedPorePressureKpa, 4)} <small>kPa</small></strong>
                      <p>Ước lượng từ mô hình AI; không phải số đo trực tiếp bằng cảm biến PWP.</p>
                    </div>
                  </div>
                </section>

                <section className="section-block">
                  <div className="section-heading">
                    <div>
                      <div className="eyebrow">AI LANDSLIDE CLASSIFICATION</div>
                      <h2>Đánh giá trạng thái mô hình</h2>
                    </div>
                    <span className="section-note">AI2 · Random Forest</span>
                  </div>
                  <div className="classification-panel">
                    <div className="classification-main">
                      <span className="panel-label">TRẠNG THÁI DỰ ĐOÁN</span>
                      <strong className={classTone(ai2Class)}>
                        {ai2Ok ? classText(ai2Class) : "--"}
                      </strong>
                      <p>
                        {ai2Class === "Normal" && "Các đặc trưng hiện tại được mô hình xếp vào trạng thái bình thường."}
                        {ai2Class === "Warning" && "Mô hình phát hiện trạng thái cảnh báo; cần tiếp tục theo dõi các biến động cảm biến."}
                        {ai2Class === "Critical" && "Mô hình xếp trạng thái vào mức nguy cơ cao; cần kiểm tra thực nghiệm và hệ thống cảnh báo."}
                        {!ai2Ok && (latest?.landslideError || "Chưa có kết quả phân loại AI2.")}
                      </p>
                    </div>
                    <div className="classification-meta">
                      <div><span>Độ tin cậy lớp dự đoán</span><strong>{ai2Ok ? formatValue((latest.landslideConfidence ?? 0) * 100, 2) + "%" : "--"}</strong></div>
                      <div><span>Model</span><strong>{latest?.landslideModelName || "--"}</strong></div>
                      <div><span>Thời điểm dự đoán</span><strong>{formatTime(latest?.landslidePredictedAt)}</strong></div>
                      <div><span>AI2 status</span><strong>{ai2Status}</strong></div>
                    </div>
                    <div className="probability-list">
                      {["Normal", "Warning", "Critical"].map((label) => {
                        const probability = numberValue(latest?.landslideProbabilities?.[label])
                        return (
                          <div className="probability-row" key={label}>
                            <span>{classText(label)}</span>
                            <div className="probability-track"><div className={`probability-fill ${classTone(label)}`} style={{ width: `${Math.max(0, Math.min(100, (probability ?? 0) * 100))}%` }} /></div>
                            <strong>{probability === null ? "--" : formatValue(probability * 100, 1) + "%"}</strong>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                  <p className="ai-disclaimer">
                    Kết quả AI2 là phân loại dựa trên dữ liệu và mô hình đã huấn luyện, không phải kết luận địa kỹ thuật hoặc cảnh báo an toàn đã được kiểm chứng ngoài thực địa.
                  </p>
                </section>

                <section className="section-block">
                  <div className="section-heading">
                    <div>
                      <div className="eyebrow">MODULE 3 · FLUME FORECAST</div>
                      <h2>Dự báo sạt trong 120 giây tới</h2>
                    </div>
                    <span className="section-note">Đánh giá riêng cho gói mới nhất</span>
                  </div>
                  <div className="forecast-panel">
                    <div className="forecast-main">
                      <span className="panel-label">MỨC DỰ BÁO MODULE 3</span>
                      <strong className={forecastHasSignal ? classTone(forecastResult.level) : "class-unavailable"}>
                        {forecastHasSignal ? classText(forecastResult.level) : forecastResult?.status === "error" ? "Lỗi dịch vụ" : forecastOk ? "Chưa đủ dữ liệu" : "Chưa có kết quả"}
                      </strong>
                      <p>
                        {forecastHasSignal
                          ? (forecastResult.alarm === true
                            ? "Mô hình hoặc luật nghiêng đang báo dấu hiệu cần theo dõi."
                            : forecastResult.alarm === false
                              ? "Chưa có cảnh báo theo mô hình hoặc luật nghiêng cho gói này."
                              : "Chưa đủ dữ liệu để kết luận có cảnh báo hay không.")
                          : forecastResult?.status === "error"
                            ? `Không lấy được kết quả: ${forecastResult.error || "lỗi không xác định"}`
                            : forecastOk
                              ? "Chưa đủ dữ liệu để chạy mô hình hoặc luật nghiêng."
                              : "Kiểm tra FORECAST_SERVICE_URL và dịch vụ dự báo cổng 8003."}
                      </p>
                    </div>
                    <div className="forecast-meta">
                      <div>
                        <span>Xác suất sạt trong 120 giây</span>
                        <strong>{forecastOk && numberValue(forecastResult.p) !== null ? `${formatValue(forecastResult.p * 100, 1)}%` : "--"}</strong>
                      </div>
                      <div>
                        <span>Xác suất Critical</span>
                        <strong>
                          {forecastOk
                            ? forecastResult.critical_available && numberValue(forecastResult.p_critical) !== null
                              ? `${formatValue(forecastResult.p_critical * 100, 1)}%`
                              : "Không khả dụng"
                            : "--"}
                        </strong>
                      </div>
                      <div>
                        <span>Nguồn đánh giá</span>
                        <strong>
                          {forecastOk
                            ? forecastResult.source === "AI" ? "Mô hình AI" : forecastResult.source === "RULE" ? "Luật nghiêng" : "Chưa đủ dữ liệu"
                            : "--"}
                        </strong>
                      </div>
                      <div>
                        <span>Luật nghiêng (≥ 0,3° / 20 giây)</span>
                        <strong>
                          {forecastOk
                            ? forecastResult.rule_alarm === null ? "Chưa đủ dữ liệu" : forecastResult.rule_alarm ? "Có dấu hiệu" : "Không có dấu hiệu"
                            : "--"}
                        </strong>
                      </div>
                      {forecastOk && forecastResult.reason && (
                        <div>
                          <span>Ghi chú dữ liệu</span>
                          <strong>{forecastResult.reason}</strong>
                        </div>
                      )}
                    </div>
                  </div>
                  <p className="ai-disclaimer">
                    Module 3 là mô hình thử nghiệm trong phòng, chưa được kiểm chứng ngoài thực địa; kết quả không phải cảnh báo an toàn. Mức Critical của Module 3 khác với lớp Critical của AI2.
                  </p>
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
                      <div className="chart-card-heading"><h3>Áp lực nước lỗ rỗng dự đoán</h3><span>kPa</span></div>
                      <div className="chart-area"><Line data={chartData("predictedPorePressureKpa", "#a78bfa", "PWP AI dự đoán")} options={chartOptions("kPa")} /></div>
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
                    <div><span>AI1 predicted at</span><strong>{formatTime(latest?.aiPredictedAt)}</strong></div>
                    <div><span>AI2 classification</span><strong>{ai2Class ? classText(ai2Class) : "--"}</strong></div>
                    <div><span>AI2 predicted at</span><strong>{formatTime(latest?.landslidePredictedAt)}</strong></div>
                    {latest?.landslideError && <div className="packet-error"><span>AI2 error</span><strong>{latest.landslideError}</strong></div>}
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
                        <th>PWP AI (kPa)</th>
                        <th>Acc mean (g)</th>
                        <th>Dynamic RMS (g)</th>
                        <th>Variance (m/s⁴)</th>
                        <th>Gyro RMS (°/s)</th>
                        <th>Tilt (°)</th>
                        <th>AI1 PWP status</th>
                        <th>AI2 class</th>
                        <th>AI2 status</th>
                        <th>Module 3 level</th>
                        <th>Module 3 status</th>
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
                            <td><span className={`table-status ${classTone(item.landslideClass)}`}>{classText(item.landslideClass)}</span></td>
                            <td><span className={`table-status ${item.landslidePredictionStatus === "success" ? "good" : "pending"}`}>{item.landslidePredictionStatus || "unavailable"}</span></td>
                            <td><span className={`table-status ${item.flumeForecast?.status === "success" && item.flumeForecast.source !== "NONE" ? classTone(item.flumeForecast.level) : "class-unavailable"}`}>{item.flumeForecast?.status === "success" ? item.flumeForecast.source === "NONE" ? "Thiếu dữ liệu" : classText(item.flumeForecast.level) : "--"}</span></td>
                            <td><span className={`table-status ${item.flumeForecast?.status === "success" ? "good" : "pending"}`}>{item.flumeForecast?.status || "unavailable"}</span></td>
                          </tr>
                        )
                      })}
                      {data.length === 0 && <tr><td colSpan="14" className="empty-row">Chưa có dữ liệu cảm biến.</td></tr>}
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
