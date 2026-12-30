# Dữ liệu máng đất có nhãn

14 lần đo từ 21/12 đến 28/12/2026, 651 gói, mỗi gói tính trên 10 giây. Nút cảm biến, firmware và phép đo: Hoàng Khắc Anh Nhật. Nhãn thời điểm sạt: TQanh23, đọc từ video của từng lần đo.

Đây là số liệu trong phòng thí nghiệm (`PHYSICAL_SENSOR_LAB`), quy mô vài phút, chưa kiểm chứng ngoài thực địa.

## File

- `runs.csv`: mỗi dòng một lần đo, gồm giờ mở nước, giờ nứt đầu tiên, giờ sạt, sai số đọc video (giây), kết quả, SHA256 của file xuất từ MongoDB. Giờ là giờ Việt Nam.
- `flume_packets_labeled.csv`: mỗi dòng một gói. Số đo giữ nguyên từng chữ số như file gốc.
- `../make_labels.py`: quy tắc gán nhãn. `python make_labels.py --check` tính lại nhãn từ `runs.csv` rồi so với file.

## Nhãn

`label` trả lời câu: đất có sạt trong 120 giây tới không?

| `label` | Khi nào |
|---|---|
| 1 | Còn 0 đến 120 giây tới lúc sạt |
| 0 | Còn hơn 120 giây, hoặc lần đo không có sạt |
| trống | Không biết, hoặc gói tới sau lúc sạt |

Lúc sạt là khung hình đầu tiên thấy vách sụt mở ra, sai số 5 đến 10 giây. Vì vậy vài gói sát mốc 120 giây có thể mang nhãn ngược.

Cột đi kèm: `seconds_from_water_on`, `seconds_to_slide`, `power_on` (lần bật nguồn thứ mấy trong file), `in_locked_training` (1 nếu gói này được dùng để học mô hình đã khóa) và `why_not_in_training`:

| Giá trị | Nghĩa |
|---|---|
| `run_not_used` | Cả lần đo không dùng để học |
| `after_slide` | Gói tới sau lúc sạt |
| `packets_missing` | Nằm ngoài đoạn dài nhất có `packetSeq` liên tục |
| `first_6_packets` | Sáu gói đầu chỉ dùng làm mức nghỉ |

Mô hình học từ 141 gói của 8 lần đo: 76 gói nhãn 1, 65 gói nhãn 0.

| Lần đo | Gói | Kết quả | Dùng để học |
|---|---|---|---|
| run1 | 62 | không sạt, đáy phẳng | có (17 gói) |
| run2 | 89 | 3 đợt sạt, chỉ biết giờ tới phút | không, nhãn để trống |
| run3 đến run9 | 264 | sạt, có tưới, đáy 40° | có (124 gói) |
| run10, 11, 13, 14 | 205 | không tưới, không sạt | không |
| run12 | 31 | phủ nilon, có tưới: không xác định | không, nhãn để trống |

## Cần biết trước khi dùng

- Các gói trong một lần đo không độc lập với nhau. Số mẫu thật là số **lần đo**, không phải 651.
- run10, 11, 13 và 14 đo trên cùng một khối đất.
- Mọi lần có tưới và có nhãn đều kết thúc bằng sạt. Chưa có lần nào "có tưới, cảm biến đứng yên, không sạt", nên mô hình học từ đây có thể nhầm rung do tưới với dấu hiệu sạt.
- `soilMoistureRelativePct` là độ ẩm tương đối theo hai mốc ADC, không phải độ ẩm thể tích. Ở run10 nó tăng từ 41 % lên 79 % dù không tưới.
- `predictedPorePressureKpa` là kết quả của AI1, không phải số đo.
- `ai2_p_warning` và `ai2_p_critical` là xác suất của AI2 (`best_landslide_classifier.joblib`, SHA256 `77f9dbf2719519e29d47ef125d0e760381800b1eb65a521a114917fa1f2d6a82`), tính lại sau khi đo. AI2 học từ mô phỏng có nhãn gán theo thời gian, nên đây không phải nhãn thật.
