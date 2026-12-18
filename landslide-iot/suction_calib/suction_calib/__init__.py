"""suction_calib: hiệu chỉnh cảm biến ẩm điện dung (ADC -> VWC) và ước lượng suction từ đường cong giữ nước (SWCC).

Kết quả là ƯỚC LƯỢNG từ đường cong giữ nước của đất, không phải áp lực nước lỗ rỗng đo được.
Xem README.md.
"""
__version__ = "0.1.0"

ESTIMATE_LABEL = ("Ước lượng suction từ độ ẩm qua đường cong giữ nước (SWCC); "
                  "không phải áp lực nước lỗ rỗng đo được.")
