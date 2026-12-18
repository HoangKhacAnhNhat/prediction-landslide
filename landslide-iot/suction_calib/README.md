# suction_calib: ước lượng suction của đất hộp từ cảm biến ẩm điện dung

Gói nhỏ, chạy độc lập (Python 3.10+, numpy; scipy khi fit), thay model hồi quy tuyến tính `module_07` mà
`landslide-iot/src/ai_service.py` dùng trước đây. Model cũ học 71 dòng mô phỏng với VWC 20–21,7 %, bị cắt về 0 dưới
khoảng 18 %, nên với đất thật gần như luôn trả 0 kPa. Lần chạy máng ngày 18/12/2026 cho thấy thêm: bảng ADC → %
trong firmware chưa hiệu chỉnh với đất, đất đã ngập mà dashboard vẫn đọc 3,5–8 %. Vì vậy dịch vụ mới đổi thẳng ADC
thô ra VWC bằng hiệu chỉnh sấy mẫu (bước 1) và mặc định từ chối % của firmware.

**Kết quả của gói là ước lượng suction từ đường cong giữ nước (SWCC) của đất, không phải áp lực nước lỗ rỗng đo
được.** Gói không suy ra được áp lực nước dương (đất bão hòa trả 0 kèm cờ); muốn có áp lực dương phải đo bằng
piezometer hoặc cảm biến áp lực.

Chuỗi xử lý:

```
ADC thô ──(bước 1: sấy mẫu)──> VWC thật ──(bước 2: SWCC giấy lọc, van Genuchten)──> suction (kPa)
                                                          └─(tùy chọn: offset R(7,3,60) khi có tensiometer)
```

## Cài đặt

```bash
cd suction_calib
python -m venv .venv && .venv/Scripts/activate      # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q tests                           # 26 test
```

Mọi lệnh dưới đây chạy từ thư mục `suction_calib/` (thư mục có `README.md` này).

## Chạy thử với dữ liệu giả

`vi_du_gia/tao_vi_du_gia.py` (seed 17) sinh ba file `GIA_*.csv` vào `vi_du_gia/ra/` (không commit) từ một
"đất giả" chọn tay. **Đây không phải số đo của đất nào.** Các JSON sinh với `--vi-du` mang `"is_example": true`, và dịch vụ gắn cờ
`HIEU_CHINH_VI_DU_GIA_KHONG_DUNG_CHO_DO_THAT` vào mọi kết quả.

```bash
python vi_du_gia/tao_vi_du_gia.py
python -m suction_calib adc-vwc vi_du_gia/ra/GIA_1_say_mau.csv -o vi_du_gia/ra/hc/adc_vwc.json --vi-du --plot vi_du_gia/ra/hc/adc_vwc.png
python -m suction_calib swcc vi_du_gia/ra/GIA_2_giay_loc.csv --theta-s 0.45 -o vi_du_gia/ra/hc/swcc.json --vi-du --plot vi_du_gia/ra/hc/swcc.png
python -m suction_calib recal vi_du_gia/ra/GIA_3_cap_tensiometer.csv --dir vi_du_gia/ra/hc -o vi_du_gia/ra/hc/offset.json --vi-du
python -m suction_calib predict --dir vi_du_gia/ra/hc --adc 1300
```

## Bước 1. Hiệu chỉnh cảm biến ẩm: ADC → VWC (sấy mẫu)

Bảng 8 điểm trong firmware (`calibrateSoilMoistureRelative`) cho "% tương đối 0–35 %", chưa hiệu chỉnh với đất.
Bước này thay nó bằng VWC thật (m³/m³). Firmware không cần sửa: gói `soilRawMean` đã có ADC thô.

Kiểm tra nhanh trước khi làm: ghi ADC khi cảm biến trong không khí, trong cốc nước, và trong đất ngập của máng. Nếu
ADC trong đất ngập gần với ADC trong không khí thì lỗi ở lắp đặt (cảm biến không tiếp xúc đất, cắm sai độ sâu, dây,
nguồn), không phải ở hiệu chỉnh.

1. Lấy đất của hộp, chuẩn bị 6–10 mẫu với độ ẩm trải từ gần khô gió đến gần bão hòa (trộn thêm nước, ủ kín 24 h cho
   đều ẩm).
2. Nén từng mẫu vào vòng dao có thể tích biết trước (ví dụ 100 cm³), **cùng dung trọng khô như đất trong hộp**:
   cảm biến điện dung nhạy với độ chặt.
3. Cắm cảm biến vào mẫu đúng như cắm trong hộp (cùng độ sâu cắm, cùng hướng), cùng mạch ESP32, cùng nguồn và cùng
   `ADC_11db`. Ghi ADC trung bình (ví dụ `soilRawMean` của một cửa sổ 100 mẫu, hoặc trung bình dòng RAW).
4. Cân mẫu ướt, sấy 105–110 °C đến khối lượng không đổi (thường 24 h), cân khô.
5. Ghi vào bản sao của `mau_csv/1_say_mau.csv`:

| cột | ý nghĩa |
|---|---|
| `ma_mau` | mã mẫu |
| `adc_trung_binh` | ADC trung bình (0–4095) |
| `khoi_luong_dat_uot_g`, `khoi_luong_dat_kho_g` | cân trước/sau sấy, g (cân cả hộp cũng được: khối lượng hộp tự triệt tiêu) |
| `the_tich_vong_cm3` | thể tích vòng dao, cm³ |

VWC = (m_ướt − m_khô) / (1 g/cm³ × V).

```bash
python -m suction_calib adc-vwc du_lieu/1_say_mau.csv -o hieu_chinh/adc_vwc.json --plot hieu_chinh/adc_vwc.png
```

Mặc định `--model linear` (cần ≥ 4 mẫu). Lệnh in RMSE leave-one-out của cả `linear`, `quadratic` (≥ 6 mẫu) và
`inverse` để so; chọn model **trước** khi nhìn kết quả bước 2, và chỉ đổi khi LOO chênh rõ. Khi chạy, ADC ra ngoài
khoảng đã hiệu chỉnh bị gắn cờ `ADC_NGOAI_KHOANG_HIEU_CHINH`. Thay cảm biến, thay mạch hoặc đổi nguồn thì làm lại bước 1.

## Bước 2. Đường cong giữ nước (SWCC) bằng giấy lọc

Phương pháp giấy lọc tiếp xúc (đo suction mao dẫn) theo ASTM D5298, giấy Whatman No. 42.

1. Chuẩn bị 6–10 mẫu đất cùng dung trọng khô như hộp, độ ẩm khác nhau. Nên đi **một nhánh**: làm khô (bão hòa rồi để
   bay hơi dần) hoặc làm ướt. Ghi nhánh vào cột `nhanh` (`lam_kho` / `lam_uot`).
2. Sấy giấy lọc trước (110 ± 5 °C), để nguội trong bình hút ẩm. Kẹp tờ giấy đo giữa hai tờ giấy bảo vệ, đặt tiếp xúc
   chặt giữa hai nửa mẫu đất, quấn kín, cho vào hộp kín, để **7 ngày** ở nhiệt độ ổn định.
3. Gắp tờ giấy giữa bằng nhíp, cân ngay (cân 0,0001 g, vài giây), sấy 110 °C, cân khô. Cân và sấy mẫu đất để có VWC.
4. **Đo θs**: bão hòa một mẫu vòng dao từ dưới lên 24 h, cân, sấy, cân → θs = (m_bão hòa − m_khô)/V.
5. Ghi vào bản sao của `mau_csv/2_giay_loc.csv`:

| cột | ý nghĩa |
|---|---|
| `ma_mau`, `nhanh` | mã mẫu, nhánh làm khô/làm ướt |
| `khoi_luong_dat_uot_g`, `khoi_luong_dat_kho_g`, `the_tich_mau_cm3` | để tính VWC của mẫu đất |
| `khoi_luong_giay_uot_g`, `khoi_luong_giay_kho_g` | giấy lọc trước/sau sấy, g |
| `suction_kpa` | để trống; chỉ điền nếu suction đo bằng cách khác (khi đó bỏ qua cột giấy) |

```bash
python -m suction_calib swcc du_lieu/2_giay_loc.csv --theta-s 0.43 -o hieu_chinh/swcc.json --plot hieu_chinh/swcc.png
```

Độ ẩm giấy w_f (%) đổi ra suction bằng đường ASTM D5298 cho Whatman 42: log₁₀ s = 5,327 − 0,0779 w_f (w_f < 45,3 %),
log₁₀ s = 2,412 − 0,0135 w_f (w_f ≥ 45,3 %), s tính bằng kPa, khoảng tin dùng 10–100 000 kPa. Điểm gãy 45,3 % đã
đối chiếu với ASTM D5298-10 mục 7.2; hệ số hai nhánh lấy từ tài liệu trích dẫn ASTM (hai nhánh gặp nhau đúng tại 45,3 %).
**Đối chiếu với bản ASTM D5298 mà lab có trước khi dùng**; muốn dùng đường khác thì thêm vào
`FILTER_PAPER_CURVES` trong `suction_calib/swcc.py`.

Fit van Genuchten (1980): θ(s) = θr + (θs − θr) / [1 + (α s)ⁿ]^(1 − 1/n), α theo 1/kPa, bình phương tối thiểu trên θ.
Kèm 200 lần bootstrap (seed 17) để có dải 90 % thô cho mỗi kết quả (`band_90_kpa`). Dưới 6 điểm thì θr cố định = 0.
Lệnh sẽ cảnh báo khi: θs không cố định hoặc chạm biên, suction đo trải dưới 100 lần, không có điểm nào dưới 10 kPa.

### Dự phòng: chưa làm được giấy lọc

Từ thành phần hạt (% cát, bụi, sét; tùy chọn dung trọng khô):

```bash
pip install rosetta-soil      # tùy chọn
python -m suction_calib texture --sand 40 --silt 40 --clay 20 --bd 1.4 -o hieu_chinh/swcc.json
```

Có gói `rosetta-soil` thì dùng Rosetta 3, không có thì dùng trung bình lớp đất USDA của Carsel & Parrish (1988).
Kết quả ghi rõ `swcc_method` = `ROSETTA3` hoặc `CARSEL_PARRISH_1988_TRUNG_BINH_LOP`: đây là ước lượng chung cho
một loại đất, sai số có thể gấp nhiều lần, chỉ dùng tạm cho chạy hệ thống, không dùng cho kết luận.

## Bước 3. Chạy dịch vụ `landslide-iot/src/ai_service.py`

Đặt kết quả bước 1–2 vào `landslide-iot/suction_calib/hieu_chinh/` (`adc_vwc.json`, `swcc.json`, tùy chọn
`offset.json`; thư mục này không commit), rồi từ `landslide-iot/`:

```bash
python src/ai_service.py          # thư mục khác: set SUCTION_CALIB_DIR=... (Linux/macOS: export)
```

Dịch vụ giữ API cũ (cổng 8001, `GET /health`, `POST /predict`). `POST /predict` nhận:

- `{"soil_raw_adc": 1532}`: ưu tiên, dùng hiệu chỉnh bước 1 (`server.js` gửi `soilRawMean`);
- `{"soil_moisture_percent": 27.4}`: % của firmware. Khi chưa có `adc_vwc.json` thì bị từ chối (HTTP 422, server
  lưu `aiPredictionStatus = "failed"` kèm lý do) thay vì trả một số sai. `SUCTION_ALLOW_UNCALIBRATED=1` cho phép
  dùng tạm để thử đường truyền, kèm cờ `VWC_CHUA_HIEU_CHINH`.

Trả về (rút gọn):

```json
{
  "predicted_pore_pressure_kpa": -28.5,
  "matric_potential_kpa": -28.5,
  "suction_kpa": 28.5,
  "band_90_kpa": [-31.5, -24.7],
  "vwc_percent": 30.0,
  "vwc_source": "ADC_HIEU_CHINH_SAY_MAU",
  "swcc_method": "FIT_GIAY_LOC",
  "estimate_label": "Ước lượng suction từ độ ẩm qua đường cong giữ nước (SWCC); không phải áp lực nước lỗ rỗng đo được.",
  "flags": []
}
```

`predicted_pore_pressure_kpa` giữ tên cũ để `server.js` đọc được; giá trị bây giờ ≤ 0 (âm = đất đang hút nước).
`server.js` không còn coi số âm là lỗi, gửi thêm `soil_raw_adc` và lưu thêm `suctionKpa`, `vwcEstimatedPct`,
`vwcSource`, `estimateLabel`, `estimateFlags`, `estimateBand90Kpa`.

Các cờ (`flags`):

| cờ | nghĩa |
|---|---|
| `VWC_CHUA_HIEU_CHINH` | dùng % firmware, chưa có bước 1 |
| `ADC_NGOAI_KHOANG_HIEU_CHINH` | ADC ngoài khoảng các mẫu sấy |
| `NGOAI_SUY_NGOAI_KHOANG_DIEM_DO_SWCC` | VWC ngoài khoảng các điểm giấy lọc |
| `VWC_DAT_HOAC_VUOT_THETA_S_BAO_HOA` | đất bão hòa theo SWCC: trả 0, không suy ra áp dương |
| `VWC_DUOI_THETA_R_KHONG_TINH_DUOC` | khô hơn θr: không trả số (HTTP 422) |
| `HIEU_CHINH_TENSIOMETER_QUA_HAN` | offset tensiometer cũ hơn T + r ngày |
| `HIEU_CHINH_VI_DU_GIA_KHONG_DUNG_CHO_DO_THAT` | đang dùng file ví dụ giả |

## Tùy chọn: khi mượn được tensiometer, R(7, 3, 60)

Giao thức hiệu chỉnh offset định kỳ: cắm tensiometer **7 ngày đầu** để tính offset ban đầu, sau đó **cứ 60 ngày cắm
lại 3 ngày**; mỗi đợt thay offset bằng trung bình (tensiometer − ước lượng SWCC) của đợt đó. Cặp có tensiometer
≤ −85 kPa (xâm thực) bị bỏ. Ghi cặp vào bản sao `mau_csv/3_cap_tensiometer.csv` (`thoi_gian` ISO có múi giờ, ví dụ
`2027-01-04T08:00:00+07:00`; `adc` hoặc `vwc_percent`; `tensiometer_kpa` âm = hút):

```bash
python -m suction_calib recal du_lieu/3_cap_tensiometer.csv --dir hieu_chinh -o hieu_chinh/offset.json
```

Dịch vụ tự đọc `offset.json` nếu có. Bằng chứng cho giao thức này (dự án LEWS, pwp3): trên ba bộ dữ liệu hiện trường
độc lập (D2, Mukilteo, BALT1), R(7,3,60) cùng chiều tốt hơn hiệu chỉnh một lần 14 ngày; **chưa xác nhận thống kê**
(D2: chênh −6,1 kPa, khoảng tin cậy [−12,5; +0,03] chạm 0). Ở đó dự đoán gốc là hồi quy tuyến tính học từ các sườn
khác, còn ở đây là SWCC, và đó là sườn dốc nhiều tháng chứ không phải hộp đất. Thí nghiệm hộp chỉ kéo dài vài giờ đến
vài ngày thì chỉ cửa sổ 7 ngày đầu (hoặc một cửa sổ ngắn trước thí nghiệm) có tác dụng. Đổi `--k --r --T` là một giao
thức khác, chưa thử.

## Giới hạn cần ghi khi dùng số

- Giấy lọc kém chính xác dưới khoảng 10 kPa, đúng vùng ướt quan trọng nhất cho mất ổn định. Ở vùng này đường cong chủ
  yếu do θs đo được và dạng van Genuchten quyết định; `band_90_kpa` chỉ phản ánh bất định của fit, không gồm sai số
  của cảm biến, của đường ASTM, hay của offset.
- Trễ thủy lực: mưa làm ẩm đất đi theo nhánh làm ướt; nếu SWCC đo theo nhánh làm khô thì suction ước lượng thường cao
  hơn thực tế khi đất đang thấm ướt.
- Cảm biến điện dung nhạy nhiệt độ, độ chặt và độ mặn; ADC của ESP32 phi tuyến ở hai đầu thang.
- Một cảm biến đo một điểm; suction trong hộp khác nhau theo độ sâu.
- Không có áp lực dương: sau khi bão hòa, mực nước ngầm tạm trong hộp không nhìn thấy từ VWC.

## Nguồn gốc và ghi công

- Gói do Quynh (GitHub `TQanh23`) soạn với trợ giúp của Claude (Anthropic), cho nút đo và repo
  `HoangKhacAnhNhat/prediction-landslide` của **Hoàng Khắc Anh Nhật** (phần cứng ESP32 + cảm biến ẩm + MPU6050 + LoRa,
  server, dashboard).
- Giao thức R(k, r, T) chuyển từ hàm `periodic` trong `experiments/pwp/pwp3_1b/ar.py` (repo LEWS của Quynh, các
  bước pwp3_1b, pwp3_2, pwp3_4).
- Phương pháp: van Genuchten, M. Th. (1980), Soil Sci. Soc. Am. J. 44:892–898; ASTM D5298 (giấy lọc); Carsel, R. F.
  & Parrish, R. S. (1988), Water Resour. Res. 24(5):755–769; Rosetta 3: Zhang, Y. & Schaap, M. G. (2017), J. Hydrol.
  547:39–53, gói Python `rosetta-soil`.
- Giấy phép: chưa gắn. Hỏi tác giả trước khi phân phối lại.
