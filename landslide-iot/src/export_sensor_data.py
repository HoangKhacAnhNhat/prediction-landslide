
from pymongo import MongoClient
import pandas as pd

# 1. Kết nối MongoDB
client = MongoClient("mongodb://127.0.0.1:27017/")

# 2. Chọn database và collection
db = client["landslide_3012_1"]
collection = db["sensor_data4"]

# 3. Lấy dữ liệu
cursor = collection.find({}, {"_id": 0})

data = list(cursor)

# 4. Chuyển sang DataFrame
df = pd.DataFrame(data)

# 5. Xuất CSV
df.to_csv(
    "landslide_sensors_data2.csv",
    index=False,
    encoding="utf-8-sig"
)

print("Đã xuất dữ liệu thành công!")
print("Số lượng bản ghi:", len(df))

client.close()
