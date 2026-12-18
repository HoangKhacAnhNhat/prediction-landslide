"""Đọc CSV nhập tay (Excel tiếng Việt hay lưu dấu ';' và dấu phẩy thập phân)."""
import csv
import hashlib
import io
from pathlib import Path


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _num(s, decimal_comma):
    s = (s or "").strip()
    if s == "":
        return None
    if decimal_comma:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return s


def read_rows(path):
    """Trả về list[dict] (cột -> số hoặc chuỗi). Bỏ dòng trống và dòng bắt đầu bằng '#'.
    Dấu phân cách ',' hoặc ';'. Với ';' thì dấu phẩy được hiểu là dấu thập phân."""
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise ValueError(f"{path}: không có dữ liệu")
    delim = ";" if lines[0].count(";") > lines[0].count(",") else ","
    rdr = csv.DictReader(io.StringIO("\n".join(lines)), delimiter=delim)
    rows = []
    for r in rdr:
        rows.append({(k or "").strip(): _num(v, delim == ";") for k, v in r.items()})
    return rows


def require(rows, cols, path):
    missing = [c for c in cols if c not in rows[0]]
    if missing:
        raise ValueError(f"{path}: thiếu cột {missing}. Xem mau_csv/.")
