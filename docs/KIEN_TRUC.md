# Thiết kế kiến trúc – Dairy Data Platform

Nền tảng dữ liệu mẫu theo mô hình medallion (Bronze / Silver / Gold) cho một công ty sữa giả định tại Việt Nam, chạy trên **Databricks Free Edition** (chỉ serverless, catalog `workspace`) và triển khai bằng **Databricks Asset Bundle**.

Sơ đồ trực quan: `docs/architecture.html`.

---

## 1. Mục tiêu thiết kế

| Mục tiêu | Cách thực hiện |
|---|---|
| Tái sử dụng framework ETL "LightHouse" từ dự án Fabric cũ | Giữ bảng metadata `etl_job` + bộ điều phối Python, port sang Databricks |
| Dữ liệu nhất quán giữa các hệ thống nguồn | Một bộ sinh dữ liệu giả lập duy nhất (deterministic), mọi nguồn dùng chung mã khóa |
| Lớp Gold dùng được cho báo cáo BI | Mô hình star schema, mỗi dimension có thành viên `Unspecified` (-1) |
| Chạy được trên bản miễn phí | Chỉ dùng serverless, không cluster riêng, không gửi email cảnh báo |
| Triển khai lặp lại được | Toàn bộ job, schema, volume khai báo trong bundle |

---

## 2. Tổng quan kiến trúc

```
 NGUỒN DỮ LIỆU                 DATABRICKS (Unity Catalog: workspace)                 SỬ DỤNG
 ─────────────      ┌────────────────────────────────────────────────────────┐     ─────────
 Aiven Postgres ──► │ INGEST        LANDING      BRONZE     SILVER    GOLD   │     (kế hoạch)
  (JDBC, tăng dần)  │ JDBC          Volume raw   brz (14)   sil (14)  gld(18)│ ──► AI/BI dashboard
 Aiven Kafka    ──► │ Streaming     + system     append-    SCD2,     star   │ ──► Power BI
  (check-in)        │ File feeds    (checkpoint) only       merge     schema │ ──► Genie
 File HRM/ERP/  ──► │ REST API                                               │
  WMS/DMS (CSV)     │                                                        │
 API ngày lễ    ──► │ ĐIỀU PHỐI: Lakeflow Jobs + orchestrator (thread pool)  │
                    │ KIỂM SOÁT: schema etl (etl_job, etl_log, etl_batch,    │
                    │            etl_dq_result)  ·  DQ gate                  │
                    └────────────────────────────────────────────────────────┘
 Triển khai: thư mục cục bộ / GitHub ──► databricks bundle deploy (target dev)
```

---

## 3. Nguồn dữ liệu

| Nguồn | Nội dung | Cách nạp |
|---|---|---|
| Aiven Postgres | `outlet`, `sales_order` (DMS vận hành) | JDBC tăng dần: `DATE_COLUMN > LAST_EXTRACT_DATE - 10 phút`, múi giờ +07 |
| Aiven Kafka | Topic `visit.checkin` (check-in của nhân viên thị trường) | Structured Streaming, `Trigger.AvailableNow`, SASL_SSL SCRAM-SHA-256 |
| File (HRM, ERP, WMS, DMS) | Nhân viên, sản phẩm, tài khoản kế toán, chi phí, chỉ tiêu, kho, tồn kho, nhà phân phối, địa lý, kế hoạch viếng thăm | CSV đặt trong Volume `landing.raw` |
| API ngày lễ | Ngày nghỉ lễ Việt Nam | Gói `holidays` (có lịch âm/Tết) làm nền, bổ sung từ Nager.Date |

Quy mô dữ liệu giả lập: 3 RSM / 9 ASM / 27 SS / 108 SM, 12 nhà phân phối, 15 kho, 39 SKU, khoảng 1.171 outlet.

---

## 4. Các lớp dữ liệu

### 4.1 Landing
- Volume `raw` chứa file nguồn theo thư mục `hr/`, `erp/`, `wms/`, `dms/`, `api/`.
- Volume `system` chứa checkpoint của Kafka.

### 4.2 Bronze (schema `brz`, 14 bảng)
- Giữ nguyên dữ liệu nguồn, CSV đọc toàn bộ dạng chuỗi, JSON đọc `multiLine`.
- Bảng từ Postgres và Kafka chỉ **append** (giữ lịch sử thay đổi).

### 4.3 Silver (schema `sil`, 14 bảng)
- Làm sạch, ép kiểu, chuẩn hóa khóa.
- **SCD2** cho `sil_m_employee` và `sil_m_outlet`; phiên bản đầu bắt đầu từ `1900-01-01` để phép join theo thời điểm (as-of) khớp với lịch sử.
- Bảng từ Postgres lấy bản ghi mới nhất theo khóa.
- `sil_f_visit_checkin` chỉ giữ check-in khớp với một lượt viếng thăm đã lên kế hoạch.

### 4.4 Gold (schema `gld`, 18 bảng)

| Nhóm | Bảng |
|---|---|
| Dimension (10) | `d_date`, `d_product`, `d_employee`, `d_sales_hierarchy`, `d_outlet`, `d_distributor`, `d_warehouse`, `d_geography`, `d_channel`, `d_account` |
| Fact (5) | `f_sales`, `f_visit`, `f_stock_snapshot`, `f_sales_target`, `f_pnl_monthly` |
| Tổng hợp (3) | `a_sales_achievement`, `a_stock_cover`, `a_pnl_summary` |

Nguyên tắc:
- Khóa thay thế `*_key`, mỗi dimension có dòng `-1 = Unspecified`.
- Fact join dimension theo thời điểm (as-of) với các dimension SCD2, nên outlet chuyển vùng vẫn giữ doanh số cũ dưới nhân viên cũ.
- `d_sales_hierarchy` làm phẳng chuỗi **SM → SS → ASM → RSM**, dùng cho bộ lọc và phân quyền theo cấp quản lý.
- `f_pnl_monthly` được tính từ `f_sales` (doanh thu, giá vốn) kết hợp chi phí ERP, nên báo cáo lãi lỗ luôn khớp doanh số.
- Khóa thay thế được sinh bằng `ROW_NUMBER` mỗi lần build; mô hình BI cần làm mới toàn bộ sau mỗi lần nạp.

---

## 5. Framework ETL điều khiển bằng metadata

**Schema `etl`**

| Bảng | Vai trò |
|---|---|
| `etl_job` | Danh sách 46 job: lớp, bảng đích, kiểu nạp, phụ thuộc. File `metadata/etl_job.csv` là nguồn chuẩn, `load_metadata` đồng bộ toàn bộ |
| `etl_log` | Nhật ký từng job |
| `etl_batch` | Nhật ký từng lần chạy |
| `etl_dq_result` | Kết quả kiểm tra chất lượng |

**Kiểu nạp:** `overwrite`, `append`, `merge`, `period`, `scd2`.

**Luồng chạy**
1. `job_daily_etl` chạy tuần tự các task: `ingest_api` → bronze → silver → gold → `dq_checks` → `end_batch`.
2. Mỗi lớp do `orch_master` điều phối: chia job theo mức phụ thuộc (`DEPENDENCY_JOB`), mỗi mức chạy song song bằng thread pool (6 luồng), ngay trong tiến trình (`lighthouse/job_runner.py`), nên không phải khởi động notebook cho từng job.
3. Mức nào lỗi thì dừng các mức sau. `end_batch` chạy kể cả khi có lỗi (`run_if ALL_DONE`).
4. **Batch ID** = `{{job.run_id}}`, nhóm batch = `DAILY`.
5. Mã SQL (`src/sql`) dùng các biến `@CATALOG`, `@BATCH_ID`, `@LAST_EXTRACT_DATE`, `@PRUNE_DAY`.

**Thêm nguồn mới** = thêm một dòng vào `etl_job.csv` (và file SQL nếu cần), chạy lại `job_setup`.

---

## 6. Kiểm soát chất lượng dữ liệu

Task `dq_checks` chạy sau gold, ghi kết quả vào `etl_dq_result`:
- 36 kiểm tra: 33 **HARD** (làm job thất bại), 3 **SOFT** (chỉ báo cáo).
- Nội dung: khóa duy nhất và không rỗng, mọi khóa ngoại của fact tìm thấy dimension, chuỗi phân cấp SM→SS→ASM→RSM đầy đủ, tồn kho `đóng = đầu + nhập - xuất`, doanh thu thuần trong P&L khớp tổng `f_sales`.
- Kiểm tra SOFT "xuất kho = doanh số (kho nhà phân phối)" có thể báo lệch sau lần demo cập nhật, vì đơn hàng mới thêm chưa có trong file tồn kho. Đây là hành vi dự kiến.

---

## 7. Điều phối và tính toán

| Job | Mục đích |
|---|---|
| `dp_setup` | Khởi tạo bảng, sinh dữ liệu mẫu, nạp ngày lễ 1999–2027, nạp metadata |
| `dp_daily_etl` | Chạy ETL hằng ngày (chưa gắn lịch) |
| `dp_pg_demo` | Tham số `MODE=seed` hoặc `update`: gieo / cập nhật dữ liệu Postgres để demo nạp tăng dần và SCD2 |
| `dp_hr_change` | Sinh thay đổi nhân sự (điều chuyển SM) để demo SCD2 |
| `dp_kafka_checkin` | Sinh check-in lên Kafka rồi nạp vào bronze (`produce_checkins` → `ingest_kafka`) |

Tính toán: chỉ serverless. Một SQL Serverless Starter Warehouse (2X-Small) dùng để kiểm tra và sẵn sàng cho BI.

---

## 8. Bảo mật và quản trị

- **Unity Catalog:** catalog `workspace`, các schema `landing`, `brz`, `sil`, `gld`, `etl`.
- **Secret scope `aiven`:** `pg_host`, `pg_port`, `pg_user`, `pg_password`, `pg_db`, `kafka_bootstrap`, `kafka_user`, `kafka_password`, `kafka_ca_pem`. Mật khẩu không nằm trong repo; `secret/ca.pem` chỉ là chứng chỉ CA công khai.
- **Xác thực:** OAuth qua Databricks CLI (profile `y`).
- **Seeder Postgres** chỉ động vào các bảng gắn thẻ `dp_demo`.
- Lưu ý kỹ thuật: dùng `pg8000` (thuần Python) vì `psycopg2` làm sập tiến trình Python trên serverless.

---

## 9. Triển khai

```
databricks bundle validate -p y
databricks bundle deploy   -p y -t dev
databricks bundle run job_setup -p y          # lần đầu
databricks bundle run job_pg_demo -p y --params MODE=seed
databricks bundle run job_kafka_checkin -p y
databricks bundle run job_daily_etl -p y
```

Mã nguồn lưu trên GitHub và được clone vào Databricks bằng Git folder (`/Workspace/Repos/DBX_Data_Platfom`). Git folder chỉ để xem và đồng bộ mã; job vẫn được tạo bởi `bundle deploy`. Không sửa file trực tiếp trong Git folder, hãy sửa trên máy rồi push và pull.

---

## 10. Cấu trúc thư mục

```
databricks.yml        Khai báo bundle, biến catalog / batch_group
resources/            schemas.yml, jobs.yml
metadata/etl_job.csv  46 job (nguồn chuẩn)
src/lighthouse/       controller, data_ops (Writer), job_runner, kafka_utils, synth/
src/orchestrator/     orch_master, end_batch
src/runner/           run_job (chạy tay một job)
src/setup/            init_tables, load_metadata, generate_sample_data, seed_postgres, simulate_checkins
src/ingest/           ingest_holidays_api, ingest_kafka
src/quality/          dq_checks
src/sql/              SQL cho silver và gold
docs/                 architecture.html, KIEN_TRUC.md
_ETL, _BRZ            Notebook Fabric cũ để tham khảo
```

---

## 11. Giới hạn và hướng phát triển

So với kiến trúc doanh nghiệp tham chiếu, hệ thống hiện còn thiếu:

| Hạng mục | Tình trạng | Bước tiếp theo |
|---|---|---|
| Lớp phục vụ (AI/BI dashboard, Power BI, Genie) | Chưa có | Dashboard trên `gld_a_*` |
| Row filter theo RSM/ASM, column mask | Chưa có | Dùng `gld_d_sales_hierarchy` làm cơ sở |
| Nhiều môi trường (uat, prod) | Chỉ có dev | Thêm target trong `databricks.yml` khi có workspace trả phí |
| CI/CD | Mới có Git, chưa có pipeline | Workflow chạy `bundle validate` và `deploy` |
| Lịch chạy và cảnh báo | Chưa có | Thêm schedule cho `dp_daily_etl` |
| Auto Loader / DLT | Chưa dùng | Cân nhắc cho file feeds và streaming liên tục |
| `ingest_kafka` | Chưa nằm trong job hằng ngày | Thêm vào `dp_daily_etl` |
| Tối ưu Delta (liquid clustering, OPTIMIZE) | Chưa có | Áp dụng cho `f_sales`, `f_stock_snapshot` |

Giới hạn của bản miễn phí: không cluster riêng, không gửi email cảnh báo, không SSO/SCIM, không khóa mã hóa do khách hàng quản lý.
