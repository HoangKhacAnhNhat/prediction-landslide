import { useEffect, useState } from "react"
import { Line } from "react-chartjs-2"
import io from "socket.io-client"
import "chart.js/auto"
import "./App.css"

const socket = io("http://localhost:5000")
const UPDATE_INTERVAL = 1000

function App() {
  const [data, setData] = useState([])
  const [isLoading, setIsLoading] = useState(true)
  const [activePage, setActivePage] = useState("dashboard")
  const [lastUpdated, setLastUpdated] = useState(null)
  const [sensorOnline, setSensorOnline] = useState(false)
  const [lastSensorSeen, setLastSensorSeen] = useState(null)

  useEffect(() => {
    const loadHistory = async () => {
      try {
        setIsLoading(true)
        const response = await fetch("http://localhost:5000/api/sensor/history?limit=50")
        if (!response.ok) throw new Error("Failed to load history")
        const history = await response.json()
        setData(history.reverse())
        setLastUpdated(new Date())
      } catch (err) {
        console.error("Lỗi tải lịch sử:", err)
      } finally {
        setIsLoading(false)
      }
    }

    loadHistory()

    const loadStatus = async () => {
      try {
        const response = await fetch("http://localhost:5000/api/sensor/status")
        if (!response.ok) throw new Error("Failed to load sensor status")
        const status = await response.json()
        setSensorOnline(status.online)
        setLastSensorSeen(status.lastSeen)
      } catch (err) {
        setSensorOnline(false)
        console.error("Loi tai trang thai cam bien:", err)
      }
    }

    const loadLatest = async () => {
      try {
        const response = await fetch("http://localhost:5000/api/sensor/latest")
        if (!response.ok) throw new Error("Failed to load latest sensor data")
        const latest = await response.json()
        if (!latest?._id) return
        setData(prev => {
          if (prev.some(item => item._id === latest._id)) return prev
          return [latest, ...prev].slice(0, 50)
        })
        setLastUpdated(new Date())
      } catch (err) {
        console.error("Lỗi tải dữ liệu mới nhất:", err)
      }
    }

    const refreshTimer = setInterval(loadLatest, UPDATE_INTERVAL)
    const statusTimer = setInterval(loadStatus, UPDATE_INTERVAL)
    loadStatus()

    const handleSensorData = (newData) => {
      setData(prev => {
        if (prev.some(item => item._id === newData._id)) return prev
        return [newData, ...prev].slice(0, 50)
      })
      setLastUpdated(new Date())
      setSensorOnline(true)
      setLastSensorSeen(
        newData.measurementTime || newData.time
      )
    }

    const handleSensorStatus = (status) => {
      setSensorOnline(status.online)
      setLastSensorSeen(status.lastSeen)
    }

    const handleConnect = () => {
      console.log("✅ Connected to server")
    }

    const handleDisconnect = () => {
      console.log("❌ Disconnected from server")
    }

    socket.on("connect", handleConnect)
    socket.on("disconnect", handleDisconnect)
    socket.on("sensor-data", handleSensorData)
    socket.on("sensor-status", handleSensorStatus)

    return () => {
      socket.off("connect", handleConnect)
      socket.off("disconnect", handleDisconnect)
      socket.off("sensor-data", handleSensorData)
      socket.off("sensor-status", handleSensorStatus)
      clearInterval(refreshTimer)
      clearInterval(statusTimer)
    }
  }, [])

  const chronologicalData = [...data].reverse()
  const formatSensorTime = (item) => item.timeLocal
    ? item.timeLocal.slice(11, 19)
    : new Date(item.time).toLocaleTimeString("vi-VN", {
      timeZone: "Asia/Ho_Chi_Minh",
      hour12: false
    })
  const labels = chronologicalData.map(formatSensorTime)

  const relativeValues = (field) => {
    const values = chronologicalData.map(item => Number(item[field]) || 0)
    const baseline = values[0] || 0
    return values.map(value => value - baseline)
  }

  const createChart = (values, color = "#00bbdd") => ({
    labels,
    datasets: [{
      data: values,
      borderColor: color,
      backgroundColor: "rgba(0, 0, 0, 0)",
      borderWidth: 2,
      tension: 0.3,
      pointRadius: 0,
      pointHoverRadius: 5
    }]
  })

  const chartOptions = {
    responsive: true,
    maintainAspectRatio: true,
    plugins: {
      legend: { display: false }
    },
    scales: {
      x: {
        display: false,
        grid: { display: false }
      },
      y: {
        display: false,
        grid: { display: false }
      }
    }
  }

  return (
    <div className="app-container">
      {/* Sidebar */}
      <aside className="sidebar">
        <div className="logo-section">
          <h2>ORCHESTRATED ENGINE</h2>
          <p>Landslide Monitor</p>
          <span className="version">AI-IOT NODE ALPHA</span>
        </div>

        <nav className="nav-menu">
          <button 
            className={`nav-item ${activePage === "dashboard" ? "active" : ""}`}
            onClick={() => setActivePage("dashboard")}
          >
            <span className="icon">📊</span>
            Dashboard
          </button>
          <button 
            className={`nav-item ${activePage === "history" ? "active" : ""}`}
            onClick={() => setActivePage("history")}
          >
            <span className="icon">📈</span>
            History
          </button>
        </nav>

        <div className="sidebar-footer">
          <button className="nav-item">
            <span className="icon">💬</span>
            Support
          </button>
          <button className="nav-item">
            <span className="icon">📋</span>
            Logs
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <main className="main-content">
        {isLoading ? (
          <div className="loading">Loading data...</div>
        ) : (
          <>
            {/* Header */}
            <div className="header">
              <div>
                <h1>RAW SENSOR TELEMETRY</h1>
                <p className="updated-time">
                  <span className={sensorOnline ? "status-online" : "status-offline"}>
                    {sensorOnline ? "● ONLINE" : "● OFFLINE"}
                  </span>
                  {lastSensorSeen
                    ? ` Last sensor data: ${new Date(lastSensorSeen).toLocaleTimeString("vi-VN", {
                      timeZone: "Asia/Ho_Chi_Minh",
                      hour12: false
                    })}`
                    : " Waiting for sensor data..."}
                  {lastUpdated && ` | Dashboard: ${lastUpdated.toLocaleTimeString()}`}
                </p>
              </div>
            </div>

            {/* Data Cards */}
            <div className="cards-grid">
              {data[0] && (
                <>
                  {/* Temperature Card */}
                  <div className="data-card">
                    <div className="card-header">
                      <span className="sensor-label">SENSOR: DHT30</span>
                      <span className="card-icon">🌡️</span>
                    </div>
                    <div className="card-title">Temperature</div>
                    <div className="card-value">{data[0].temp?.toFixed(1)}<span className="unit">°C</span></div>
                    <div className="card-status">
                      <span>COLLECTED VALUE</span>
                      <span className="status-badge">RAW</span>
                    </div>
                    <div className="mini-chart">
                      {data.length > 1 && (
                        <Line data={createChart(chronologicalData.map(d => d.temp), "#00ddaa")} options={chartOptions} />
                      )}
                    </div>
                  </div>

                  {/* Air Pressure Card */}
                  <div className="data-card">
                    <div className="card-header">
                      <span className="sensor-label">SENSOR: BMP380</span>
                      <span className="card-icon">🔵</span>
                    </div>
                    <div className="card-title">Air Pressure</div>
                    <div className="card-value">{data[0].pressure?.toFixed(1) || "1013.2"}<span className="unit">hPa</span></div>
                    <div className="card-status">
                      <span>COLLECTED VALUE</span>
                      <span className="status-badge">RAW</span>
                    </div>
                    <div className="mini-chart">
                      {data.length > 1 && (
                        <Line data={createChart(chronologicalData.map(d => d.pressure || 1013), "#00bbdd")} options={chartOptions} />
                      )}
                    </div>
                  </div>

                  {/* Humidity Card */}
                  <div className="data-card">
                    <div className="card-header">
                      <span className="sensor-label">SENSOR: DHT30</span>
                      <span className="card-icon">💧</span>
                    </div>
                    <div className="card-title">Air Humidity</div>
                    <div className="card-value">{data[0].hum?.toFixed(1) ?? "-"}<span className="unit">%</span></div>
                    <div className="card-status">
                      <span>COLLECTED VALUE</span>
                      <span className="status-badge">RAW</span>
                    </div>
                    <div className="mini-chart">
                      {data.length > 1 && (
                        <Line data={createChart(chronologicalData.map(d => d.hum), "#bb77ff")} options={chartOptions} />
                      )}
                    </div>
                  </div>

                  {/* Soil Saturation Card */}
                  <div className="data-card">
                    <div className="card-header">
                      <span className="sensor-label">MOISTURE PROBE</span>
                      <span className="card-icon">💧</span>
                    </div>

                    <div className="card-title">Soil Moisture Raw</div>

                    <div className="card-value">
                      {data[0].soilRaw?.toFixed(0) ?? "-"}
                      <span className="unit">ADC</span>
                    </div>

                    <div className="card-status">
                      <span>COLLECTED VALUE</span>
                      <span className="status-badge">RAW</span>
                    </div>

                    <div className="mini-chart">
                      {data.length > 1 && (
                        <Line
                          data={createChart(
                            chronologicalData.map(d => d.soilRaw ?? 0),
                            "#ff9900"
                          )}
                          options={chartOptions}
                        />
                      )}
                    </div>
                  </div>
                </>
              )}
            </div>

            {/* Raw accelerometer and gyroscope data */}
            <div className="analysis-section">
              <div className="section-header">
                <h2>Motion Sensor Data</h2>
                <span className="live-indicator">
                  <span className="pulse"></span> LIVE DATA STREAM
                  <span className="steady-icon">⚙️</span>
                </span>
              </div>
              
              <h3 className="sensor-group-title">Accelerometer (ax, ay, az)</h3>
              <div className="vibration-data">
                {data[0] && (
                  <>
                    <div className="vibration-axis">
                      <span className="axis-label">AX</span>
                      <span className="axis-value">{data[0].ax?.toFixed(2) ?? "-"}</span>
                    </div>
                    <div className="vibration-axis">
                      <span className="axis-label">AY</span>
                      <span className="axis-value">{data[0].ay?.toFixed(2) ?? "-"}</span>
                    </div>
                    <div className="vibration-axis">
                      <span className="axis-label">AZ</span>
                      <span className="axis-value">{data[0].az?.toFixed(2) ?? "-"}</span>
                    </div>
                  </>
                )}
              </div>

              <h3 className="sensor-group-title">Gyroscope (gx, gy, gz)</h3>
              <div className="vibration-data">
                {data[0] && (
                  <>
                    <div className="vibration-axis">
                      <span className="axis-label">GX</span>
                      <span className="axis-value">{data[0].gx?.toFixed(2) ?? "-"}</span>
                    </div>
                    <div className="vibration-axis">
                      <span className="axis-label">GY</span>
                      <span className="axis-value">{data[0].gy?.toFixed(2) ?? "-"}</span>
                    </div>
                    <div className="vibration-axis">
                      <span className="axis-label">GZ</span>
                      <span className="axis-value">{data[0].gz?.toFixed(2) ?? "-"}</span>
                    </div>
                  </>
                )}
              </div>

              <div className="chart-block">
                <div className="chart-title">Accelerometer variation from first sample</div>
                {data.length > 1 && (
                  <Line 
                    data={{
                      labels,
                      datasets: [
                        {
                          label: "AX",
                          data: relativeValues("ax"),
                          borderColor: "#00ddff",
                          backgroundColor: "rgba(0, 0, 0, 0)",
                          borderWidth: 2,
                          tension: 0.3,
                          pointRadius: 0
                        },
                        {
                          label: "AY",
                          data: relativeValues("ay"),
                          borderColor: "#00dd88",
                          backgroundColor: "rgba(0, 0, 0, 0)",
                          borderWidth: 2,
                          tension: 0.3,
                          pointRadius: 0
                        },
                        {
                          label: "AZ",
                          data: relativeValues("az"),
                          borderColor: "#ff99ff",
                          backgroundColor: "rgba(0, 0, 0, 0)",
                          borderWidth: 2,
                          tension: 0.3,
                          pointRadius: 0
                        },
                      ]
                    }}
                    options={{
                      responsive: true,
                      maintainAspectRatio: true,
                      plugins: {
                        legend: {
                          display: true,
                          labels: { color: "#e0e0e0", boxWidth: 12 }
                        }
                      },
                      scales: {
                        x: {
                          display: false,
                          grid: { display: false }
                        },
                        y: {
                          display: true,
                          ticks: { color: "#8f9bbd" },
                          grid: { color: "rgba(143, 155, 189, 0.12)" }
                        }
                      }
                    }}
                  />
                )}
              </div>

              <div className="chart-block">
                <div className="chart-title">Gyroscope variation from first sample</div>
                {data.length > 1 && (
                  <Line
                    data={{
                      labels,
                      datasets: [
                        {
                          label: "GX",
                          data: relativeValues("gx"),
                          borderColor: "#ff9900",
                          backgroundColor: "rgba(0, 0, 0, 0)",
                          borderWidth: 2,
                          tension: 0.3,
                          pointRadius: 0
                        },
                        {
                          label: "GY",
                          data: relativeValues("gy"),
                          borderColor: "#ff5577",
                          backgroundColor: "rgba(0, 0, 0, 0)",
                          borderWidth: 2,
                          tension: 0.3,
                          pointRadius: 0
                        },
                        {
                          label: "GZ",
                          data: relativeValues("gz"),
                          borderColor: "#bb77ff",
                          backgroundColor: "rgba(0, 0, 0, 0)",
                          borderWidth: 2,
                          tension: 0.3,
                          pointRadius: 0
                        }
                      ]
                    }}
                    options={{
                      responsive: true,
                      maintainAspectRatio: true,
                      plugins: {
                        legend: {
                          display: true,
                          labels: { color: "#e0e0e0", boxWidth: 12 }
                        }
                      },
                      scales: {
                        x: {
                          display: false,
                          grid: { display: false }
                        },
                        y: {
                          display: true,
                          ticks: { color: "#8f9bbd" },
                          grid: { color: "rgba(143, 155, 189, 0.12)" }
                        }
                      }
                    }}
                  />
                )}
              </div>
            </div>

            {/* Export Report Button */}
            {/* <button className="export-btn">EXPORT REPORT</button> */}
          </>
        )}
      </main>
    </div>
  )
}

export default App