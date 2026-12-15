# 🌿 FloraBotanic AI — Hệ Thống Nhận Diện & Thương Mại Cây Kiểng Lá

Ứng dụng Web & Mobile tích hợp Trí tuệ Nhân tạo (Deep Learning) nhận diện **90 loài cây kiểng lá nhiệt đới** (kèm phát hiện ngoài danh mục **OOD Lớp #91** và phát hiện đa cây **YOLOv8n**), kết hợp thương mại điện tử và quản trị cửa hàng.

---

## 📂 1. Cấu trúc Kho Mã Nguồn

```text
NLCSN/
├── ai-service/                   # Backend FastAPI, AI Vision Service & SQLite runtime
│   ├── main.py                   # API Server chính (nhận diện, sản phẩm, đơn hàng, quản trị)
│   ├── online_learning.py        # Module học tăng cường Human-in-the-Loop
│   ├── sqlite_adapter.py         # Lớp tương thích SQLite cho chạy nhanh không cần SQL Server
│   ├── caykiengla.db             # Cơ sở dữ liệu SQLite mẫu sẵn có (90 loài cây)
│   ├── yolov8n.pt                # Trọng số YOLOv8n phát hiện đa cây
│   ├── model/                    # Trọng số MobileNetV2-TuSo0-Seed999 & bộ nhãn 90 loài
│   ├── dataset_pipeline/         # Script huấn luyện bổ sung từ phản hồi người dùng
│   ├── tests/                    # Bộ kiểm thử bảo mật, đơn hàng & đồng thời
│   ├── requirements.txt          # Thư viện Python cần thiết
│   └── .env.example              # Mẫu cấu hình biến môi trường Backend
├── frontend-kieng-la/            # Mã nguồn Web (React 19 + Vite + Tailwind) & Android (Capacitor)
│   ├── src/                      # Giao diện cửa hàng, camera AI, giỏ hàng, trang quản trị
│   ├── android/                  # Dự án Android Capacitor
│   ├── package.json              # Thư viện Node.js
│   └── .env.example              # Mẫu cấu hình API URL cho Frontend
├── 02_CSDL_SQLServer/            # Script tạo CSDL SQL Server (15 bảng) & dữ liệu mẫu 90 loài cây
├── 03_Ung_Dung_Android_APK/      # File cài đặt ứng dụng Android (KiengLaAI_app-debug.apk)
├── CHAY_TOAN_BO_DO_AN.bat        # Script khởi động nhanh Backend + Frontend trên Windows
├── BUILD_LAI_WEB_VA_APK.bat      # Script build lại Web và đóng gói file Android APK
└── README.md                     # Tài liệu hướng dẫn cài đặt & sử dụng
```

---

## 🛠️ 2. Yêu cầu Môi trường

- **Python 3.10** (khuyến nghị tạo virtualenv hoặc dùng Python 3.10 đã cài `requirements.txt`).
- **Node.js 18+** và **npm**.
- **Cơ sở dữ liệu:**
  - **Cách 1 (Khuyên dùng để chạy thử nhanh):** Dùng trực tiếp file **SQLite** có sẵn tại `ai-service/caykiengla.db` (không cần cài SQL Server).
  - **Cách 2 (Triển khai đầy đủ với SQL Server):** Microsoft SQL Server / SQL Server Express + ODBC Driver 17/18 for SQL Server.

---

## 🚀 3. Hướng dẫn Cài đặt & Chạy Hệ thống

### Bước 1: Tải mã nguồn
```bash
git clone https://github.com/dtoan04-sys/NLCSN.git
cd NLCSN
```

### Bước 2: Cài đặt thư viện Backend (`ai-service`)
```bash
cd ai-service
pip install -r requirements.txt
```
*(Nếu dùng SQL Server thay cho SQLite, cài thêm `pyodbc`: `pip install pyodbc`.)*

### Bước 3: Cài đặt thư viện Frontend (`frontend-kieng-la`)
Mở cửa sổ terminal mới từ thư mục gốc dự án:
```bash
cd frontend-kieng-la
npm install
```

### Bước 4: Khởi động hệ thống

#### Cách A — Chạy nhanh bằng SQLite có sẵn (không cần cài SQL Server)
1. **Khởi động Backend AI Service** (trong thư mục `ai-service`):
   - Trên Windows PowerShell:
     ```powershell
     $env:USE_SQLITE="1"
     python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
     ```
   - Trên Windows CMD:
     ```bat
     set USE_SQLITE=1
     python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
     ```
2. **Khởi động Web Frontend** (trong thư mục `frontend-kieng-la`):
   ```bash
   npm run dev -- --host 0.0.0.0
   ```
3. Mở trình duyệt:
   - **Web Ứng dụng:** `http://localhost:5173`
   - **Backend API & Swagger Docs:** `http://localhost:8000/docs`
   - **Kiểm tra trạng thái:** `http://localhost:8000/health`

#### Cách B — Khởi động tự động trên Windows (có sẵn SQL Server Express)
1. Nạp cơ sở dữ liệu mẫu vào SQL Server bằng các file SQL trong `02_CSDL_SQLServer/KiengLa_90Cay_DuLieuMau_SQLServer/KiengLa_90Cay_Data/` theo thứ tự:
   - `00_TaoBang_TheoPDM_Unicode.sql`
   - `01_ChuyenCotChu_Unicode.sql`
   - `02_DuLieuMau_90Cay.sql`
   - `03_KiemTra_SauNhap.sql`
2. Sao chép `ai-service/.env.example` thành `ai-service/.env` và cập nhật `DB_HOST`, `DB_NAME` phù hợp với máy chủ SQL Server của bạn.
3. Chạy file script ở thư mục gốc:
   ```bat
   CHAY_TOAN_BO_DO_AN.bat
   ```
   *(Hoặc chạy với SQLite bằng cách đặt `set USE_SQLITE=1` trước khi chạy `CHAY_TOAN_BO_DO_AN.bat`.)*

---

## 📱 4. Cài đặt Ứng dụng Android (APK)

File cài đặt đã đóng gói sẵn nằm tại:
```text
03_Ung_Dung_Android_APK/KiengLaAI_app-debug.apk
```

**Các bước cài đặt trên điện thoại Android:**
1. Chép file `KiengLaAI_app-debug.apk` sang điện thoại Android.
2. Mở file APK trên điện thoại và cho phép **Cài đặt ứng dụng từ nguồn không xác định** (*Install unknown apps*) nếu hệ thống yêu cầu.
3. Đảm bảo Backend FastAPI (`ai-service`) đang chạy và điện thoại có thể kết nối tới địa chỉ API (cùng mạng LAN / Tailscale hoặc HTTPS tunnel cấu hình trong `frontend-kieng-la/.env`).

*(Nếu muốn tự build lại APK sau khi sửa giao diện, xem script `BUILD_LAI_WEB_VA_APK.bat`.)*

---

## 🧪 5. Chạy Kiểm thử Tự động (Backend)

Từ thư mục `ai-service`:
```bash
python -m unittest discover -s tests -v
```

---

## 🧠 6. Thông tin Mô hình AI Tích hợp

- **Mô hình nhận diện chính:** `MobileNetV2-TuSo0-Seed999` (`ai-service/model/mobilenetv2_tu_so_0_seed_999.keras`, 9,62 MB) nhận diện **90 loài cây kiểng lá**.
- **Tiền xử lý & suy luận:** 8-Crop Foliage ROI TTA kết hợp bộ lọc ngoài phân phối **OOD Lớp #91** (`conf < 0,55` hoặc `entropy > 0,55`).
- **Phát hiện đa cây:** `YOLOv8n` (`ai-service/yolov8n.pt`) kết hợp phân đoạn lá OpenCV.
- **Học tăng cường (Active Learning):** Hỗ trợ thu thập phản hồi đúng/sai ngay trên Web/App và huấn luyện cập nhật trực tiếp từ trang Quản trị.
