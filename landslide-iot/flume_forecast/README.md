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

## Ba mức: Normal, Warning, Critical

Mỗi gói có một mức trong trường `level`, xét từ trên xuống:

| Mức | Khi nào | Nên hiện cho người xem |
|---|---|---|
| `Critical` | mô hình thứ hai cho `p_critical` ≥ 0,5 | Đất đã dịch nhiều |
| `Warning` | p ≥ 0,5; hoặc không tính được p và luật nghiêng báo | Có thể sạt trong 2 phút tới |
| `Normal` | còn lại | Chưa thấy dấu hiệu. Không viết "an toàn" |

- Mô hình thứ hai (`model/m17_7_a5_sim_only_model.json`) dùng cùng 7 đầu vào, học từ nhãn `Critical` của bộ dữ liệu mô phỏng trong repo `landside` của Hoàng Khắc Anh Nhật. Nó chưa học lần đo thật nào. Trên máng, nó gần như là "góc đã lệch khoảng 3°", **không có nghĩa là chắc chắn sạt**.
- Đây không phải lớp của AI2 (`landslideClass`). Trên 7 lần đo có tưới từ run3 đến run9, AI2 ra Warning ngay sau khi mở nước, tức là nó báo nước chảy.
- `critical_available: false` nghĩa là gói đó không xét được Critical: không tính được p, hoặc file của mô hình thứ hai hỏng hay thiếu. Khi đó mức chỉ có thể là Warning hoặc Normal, và nên nói rõ cho người xem.
- `alarm` giữ nghĩa cũ (có thể sạt trong 2 phút tới). Critical có thể đi kèm `alarm: false`, như một gói ở run5.
- **Mức là của riêng từng gói và có thể xuống lại.** Ở run6, 13 gói cuối về Normal dù đất đã sạt. Ai làm còi hay màn hình cần tự giữ mức cao nhất đã tới, cho tới khi có người xác nhận.
- Khi mức là Normal, nếu `rule_alarm` đang bật thì nên ghi "Góc đang đổi nhanh, nhưng AI chưa báo có thể sạt"; nếu lần đo đã từng lên mức cao hơn thì ghi "Chưa thấy dấu hiệu mới" kèm mức đó và giờ của nó.

Trong 7 lần đo có mốc sạt rõ, Critical tới trước lúc sạt 51 đến 120 giây ở 5 lần; ở hai lần sạt nhanh (run7, run9) chỉ còn 6 và 2 giây. Ba lần sạt nhỏ của run2 không lên Critical. Mô hình Warning đã học 7 lần đo này, nên mốc của Warning khi phát lại đẹp hơn thực tế.

Xem lại từng gói của 14 lần đo: `python show_levels.py`, thêm `--no-ai2` để xem lúc AI2 không trả lời.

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

Dịch vụ nghe ở `http://127.0.0.1:8003` (`FORECAST_HOST`, `FORECAST_PORT` để đổi). `GET /health` cho biết đang chạy bản nào; `critical_model_id: null` là không có mức Critical. `POST /predict` nhận 6 gói đầu và 7 gói cuối của lần bật nguồn này, kèm xác suất AI2 của gói mới nhất; xem ví dụ trong `tests/test_forecast.py`. Dịch vụ không lưu gì.

Trả về: `level`, `critical_available`, `p`, `p_critical`, `alarm`, `source` (`AI`, `RULE`, hoặc `NONE` khi cả luật cũng chưa tính được), `reason`, `tilt_change_20s_deg`, `rule_alarm`, `rest_from_packet` (gói đầu tiên của mức nghỉ).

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
