# Dự báo sạt trên máng đất (nút thật)

Một mô hình nhỏ nhận các gói 10 giây của nút cảm biến và trả về xác suất đất sạt trong 2 phút tới. Đây là thử nghiệm trong phòng, học từ 8 lần đo, chưa kiểm chứng ngoài thực địa. **Không dùng để cảnh báo an toàn.**

| Phần | Ai làm |
|---|---|
| Nút cảm biến, firmware, `server.js`, phép đo, AI1, AI2 | Hoàng Khắc Anh Nhật |
| Nhãn thời điểm sạt, mô hình này | TQanh23, có Claude hỗ trợ |

## Mô hình

Hồi quy logistic, 7 đầu vào, báo khi p ≥ 0,5. Hệ số nằm trong `model/m17_7_flume_model_ai2.json` và đã khóa; code từ chối file có SHA256 khác.

| Đầu vào | Cách tính |
|---|---|
| `dtilt20`, `dtilt60` | Góc nghiêng đổi bao nhiêu so với 2 gói và 6 gói trước |
| `tilt_abs` | Góc nghiêng lệch bao nhiêu so với mức nghỉ |
| `vib_log` | log10 của rung chia mức nghỉ |
| `gyro_ex` | Tốc độ quay trừ mức nghỉ |
| `ai2_warning`, `ai2_critical` | Xác suất Warning và Critical của AI2 |

Mức nghỉ là trung vị 6 gói đầu của lần bật nguồn. Vì vậy cần bật nút ít nhất 2 phút 10 giây trước khi tưới (gói thứ sáu tới sau khoảng 2 phút).

**Khi không tính được p**, gói đó dùng luật nghiêng: góc đổi từ 0,3° trong 20 giây. Các trường hợp: chưa đủ 6 gói trước, mất gói cách 2 hoặc 6 gói, AI2 không trả lời, hoặc các gói đầu của lần bật nguồn không được lưu nên không có mức nghỉ.

## Kết quả

Bỏ từng lần đo ra khỏi phần học rồi chấm trên lần đó, cửa sổ 120 giây (`python train.py --ai2 <file> --evaluate`):

| | Bắt được | Báo quá sớm hoặc sai |
|---|---|---|
| Mô hình | 6/7 lần sạt | 3/8 lần đo |
| Luật nghiêng 0,3° | 7/7 | 4/8 |
| Đồng hồ: báo sau khi mở nước 90 giây | 5/7 | 2/8 |

Bốn lần đo không tưới ngày 28/12 không nằm trong phần học: mô hình không báo lần nào (p lớn nhất 0,204).

**Giới hạn**
- 8 lần đo là quá ít để nói mô hình hơn luật nghiêng. Đừng viết như vậy.
- AI2 và các bản dữ liệu biến đổi không làm mô hình tốt hơn bản chỉ dùng 5 đầu vào nghiêng và rung.
- Chưa có lần đo nào "có tưới, cảm biến đứng yên, không sạt". Mô hình có thể đang nhầm rung do tưới với dấu hiệu sạt.
- Ở lần phủ nilon có tưới (run12), mô hình báo cùng gói với luật nghiêng. Không biết đất có sạt không, nên không tính là đúng hay sai.
- Mô hình và luật chỉ thấy cảm biến nghiêng. Chúng không phân biệt đất trượt với cảm biến bị kéo hoặc xoay.

## Chạy

Cần Python 3.10 trở lên, không cần cài thêm gì:

```
cd landslide-iot/flume_forecast
python -m unittest discover -s tests
python forecast_service.py
```

Dịch vụ nghe ở `http://127.0.0.1:8003` (`FORECAST_HOST`, `FORECAST_PORT` để đổi). `GET /health` cho biết đang chạy bản nào. `POST /predict` nhận 6 gói đầu và 7 gói cuối của lần bật nguồn này, kèm xác suất AI2 của gói mới nhất; xem ví dụ trong `tests/test_forecast.py`. Dịch vụ không lưu gì.

Trả về: `p`, `alarm`, `source` (`AI`, `RULE`, hoặc `NONE` khi cả luật cũng chưa tính được), `reason`, `tilt_change_20s_deg`, `rule_alarm`, `rest_from_packet` (gói đầu tiên của mức nghỉ).

Mô hình học cùng đúng một file AI2, SHA256 `77f9dbf2…6a82` (đủ trong `model/model_manifest.json`). Dùng file AI2 khác thì p không còn đúng nghĩa.

## Học lại

`train.py` học lại từ `data/flume_packets_labeled.csv` và so với file đã khóa (lệch 0 với các bản thư viện ghi trong file). Nó không ghi đè mô hình. Dữ liệu và cách gán nhãn: `data/README.md`.

## Nối vào `server.js`

Mặc định tắt. Bật bằng biến môi trường, sau khi AI1, AI2 và dịch vụ dự báo đã chạy:

```
set FORECAST_SERVICE_URL=http://127.0.0.1:8003
node src/server.js
```

(PowerShell: `$env:FORECAST_SERVICE_URL="http://127.0.0.1:8003"`.) Mỗi gói mới được lưu thêm trường `flumeForecast`: kết quả ở trên kèm `status: "success"`, hoặc `status: "error"` và lý do. Dịch vụ tắt, lỗi hay chậm quá 2 giây (`FORECAST_TIMEOUT_MS`) thì gói vẫn được lưu như cũ. Kết quả tính một lần lúc gói tới, không tính lại. Không gửi tin nhắn hay còi báo nào.

**Mỗi lần bật nguồn cần một database mới** (đổi tên trong `MONGODB_URI`). `server.js` hiện bỏ gói có `packetSeq` đã gặp, mà nút đếm lại từ 0 khi bật nguồn, nên các gói đầu của lần bật thứ hai bị mất. Khi đó dịch vụ trả `reason: "FIRST_PACKETS_NOT_STORED"` và chỉ dùng luật nghiêng.

Kiểm phần này: `node --test test/forecast_client.test.js` trong `landslide-iot/`.
