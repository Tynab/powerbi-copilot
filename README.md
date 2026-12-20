# powerbi-copilot · Data Augmented BI Copilot

Kết nối một database PostgreSQL hoặc MySQL, đặt câu hỏi bằng ngôn ngữ tự nhiên (tiếng Việt hay tiếng Anh) và nhận lại dashboard kiểu Power BI: KPI, biểu đồ, bảng, kèm câu SQL đã sinh ra. Mọi truy vấn đều chỉ đọc và đi qua nhiều lớp kiểm tra trước khi chạm vào dữ liệu thật.

![CI](https://github.com/Tynab/powerbi-copilot/actions/workflows/ci.yml/badge.svg)

## Tính năng

- **Kết nối trực tiếp** PostgreSQL / MySQL, tự đọc schema (bảng, view, khóa chính, khóa ngoại).
- **Dashboard tổng quan** chỉ với một nút bấm: số bản ghi, tổng và trung bình chỉ số chính, xu hướng theo tháng, top nhóm, bảng mẫu.
- **Hỏi đáp bằng LangGraph**: kiểm tra câu hỏi có liên quan → sinh SQL → chạy → tự sửa SQL lỗi (tối đa 2 lần) → viết câu trả lời dựa trên kết quả thật.
- **Dashboard theo mục tiêu**: chọn chế độ “Build a dashboard” để mô hình lập kế hoạch 3–6 widget quanh mục tiêu bạn nhập; widget nào lỗi chỉ bị bỏ qua kèm cảnh báo.
- **Chế độ heuristic** khi chưa có `OPENAI_API_KEY`: vẫn dựng được dashboard tổng quan từ schema, không gọi mô hình nào.
- **Biểu đồ ECharts**: KPI, bar, line, area, pie, scatter, table; xem lại SQL của từng widget.

## An toàn dữ liệu

| Lớp | Cách làm |
| --- | --- |
| Bộ chặn SQL (`sql_guard.py`) | Phân tích cây cú pháp bằng sqlglot: chỉ cho một câu `SELECT`/`WITH … SELECT`; chặn ghi dữ liệu, DDL, `SELECT … INTO`, `FOR UPDATE`, các hàm nguy hiểm (`pg_sleep`, `pg_read_file`, `SLEEP`, `LOAD_FILE`, …), bảng ngoài schema đã kết nối và bảng hệ thống (`pg_*`, `information_schema`, `mysql`, …). Tên CTE được xét theo đúng phạm vi, nên không thể dùng CTE trùng tên để che một bảng thật. |
| Giới hạn kết quả | Luôn ép `LIMIT` ≤ `MAX_QUERY_ROWS` (kể cả `LIMIT ALL`, biểu thức hay `FETCH FIRST`); kết quả được đọc dần, dừng khi vượt `MAX_RESULT_BYTES`, ô dài hơn `MAX_CELL_CHARS` bị cắt. |
| Phiên database | Mỗi kết nối được đặt `READ ONLY` và có `statement_timeout` / `max_execution_time`, nên lỡ có câu ghi lọt qua thì database cũng từ chối. |
| Thông tin đăng nhập | Chỉ nằm trong bộ nhớ backend, không lưu vào trình duyệt; tự hết hạn sau `CONNECTION_TTL_MINUTES` không dùng, khi bấm **Disconnect** hoặc khi kết nối database khác. |
| SSL/TLS | `verify-full`: mã hóa và kiểm tra chứng chỉ máy chủ bằng CA hệ thống (nên dùng cho máy chủ từ xa). `require`: luôn mã hóa nhưng không kiểm tra chứng chỉ. `prefer`: dùng TLS nếu máy chủ hỗ trợ (cho máy local và demo). |
| Truy cập backend | Docker Compose chỉ mở cổng trên `127.0.0.1`. Đặt `APP_API_KEY` để mọi API dữ liệu cần header `X-API-Key` (giao diện sẽ hỏi key một lần). Địa chỉ link-local như `169.254.169.254` luôn bị chặn; `BLOCK_PRIVATE_DB_HOSTS=true` chặn thêm mạng nội bộ, `ALLOWED_DB_HOSTS` giới hạn đúng danh sách host. |
| Giới hạn mô hình | Mỗi lời gọi OpenAI có timeout (`LLM_TIMEOUT_SECONDS`), và chỉ `MAX_CONCURRENT_LLM_REQUESTS` yêu cầu chạy cùng lúc; yêu cầu thừa nhận lỗi 429 thay vì làm treo backend. |

Nên dùng một tài khoản database **chỉ có quyền đọc**. Nếu backend có thể bị người khác truy cập, hãy đặt `APP_API_KEY` và `ALLOWED_DB_HOSTS`.

### Dữ liệu gửi cho OpenAI

Khi có `OPENAI_API_KEY`, backend gửi cho OpenAI: câu hỏi của bạn, tên bảng/cột/kiểu dữ liệu, và tối đa khoảng 12 KB dòng kết quả mẫu để viết câu trả lời. Dữ liệu từ database được đặt trong khối `<data>` và mô hình được dặn không làm theo chỉ dẫn nằm trong đó. Đặt `LLM_SEND_ROWS=false` nếu không muốn gửi giá trị dòng nào; khi đó mô hình chỉ thấy tên cột và số dòng. Không có key thì không có gì rời khỏi máy.

## Chạy nhanh bằng Docker

```bash
docker compose up --build
```

Mở <http://localhost:3000>, vào **Data Sources** và nhập database mẫu đi kèm:

| Trường | Giá trị |
| --- | --- |
| Host | `demo-db` |
| Port | `5432` |
| Database | `sales_demo` |
| Username | `copilot_reader` |
| Password | `reader_demo` |
| Schema | `public` |
| SSL/TLS | `prefer` |

Muốn dùng OpenAI thì đặt biến môi trường trước khi chạy: `OPENAI_API_KEY=sk-... docker compose up --build`.

## Chạy khi phát triển

Yêu cầu: Python 3.12+, Node.js 20.9+.

```bash
# Backend
cd powerbi-copilot-be
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # điền OPENAI_API_KEY nếu có
uvicorn app.main:app --reload --port 8000
```

```bash
# Frontend
cd powerbi-copilot-fe
npm ci
cp .env.example .env.local
npm run dev                   # http://localhost:3000
```

## Cấu hình backend

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `OPENAI_API_KEY` | trống | Để trống là chế độ heuristic. |
| `OPENAI_MODEL` | `gpt-5-mini` | Mô hình dùng cho LangGraph và lập kế hoạch dashboard. |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | `60` / `1` | Thời gian chờ và số lần thử lại mỗi lời gọi OpenAI. |
| `MAX_CONCURRENT_LLM_REQUESTS` | `4` | Số yêu cầu dùng mô hình chạy cùng lúc; vượt thì trả 429. |
| `LLM_SEND_ROWS` | `true` | `false` để không gửi giá trị dòng cho mô hình. |
| `APP_API_KEY` | trống | Đặt để bắt buộc header `X-API-Key` cho mọi API dữ liệu. |
| `FRONTEND_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Danh sách origin cho CORS, cách nhau bằng dấu phẩy. |
| `ALLOWED_DB_HOSTS` | trống | Danh sách host database được phép; trống là cho mọi host. |
| `BLOCK_PRIVATE_DB_HOSTS` | `false` | `true` để chặn host thuộc mạng nội bộ hoặc loopback. |
| `MAX_QUERY_ROWS` | `500` | Số dòng tối đa mỗi truy vấn. |
| `MAX_CELL_CHARS` / `MAX_RESULT_BYTES` | `2000` / `5000000` | Cắt ô quá dài và dừng đọc khi kết quả quá lớn. |
| `QUERY_TIMEOUT_SECONDS` | `20` | Thời gian chờ kết nối và thời gian chạy tối đa mỗi câu SQL. |
| `MAX_CONNECTIONS` | `20` | Số kết nối giữ cùng lúc; đầy thì bỏ kết nối cũ nhất. |
| `CONNECTION_TTL_MINUTES` | `120` | Kết nối không dùng quá thời gian này sẽ bị xóa. |
| `MAX_SCHEMA_TABLES` | `80` | Số bảng/view tối đa đọc vào schema. |

Frontend chỉ cần `NEXT_PUBLIC_API_BASE_URL` (mặc định `http://localhost:8000`). Biến này được gắn vào lúc build.

Danh sách kết nối nằm trong bộ nhớ của một tiến trình, nên hãy chạy backend với **một worker** (mặc định của Dockerfile). Chạy nhiều worker thì mỗi worker có danh sách riêng và `connection_id` sẽ “biến mất” ngẫu nhiên.

Với MySQL, database chính là schema: để trống ô Schema (giao diện tự ẩn ô này).

## API

| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| `GET` | `/health` | Kiểm tra backend còn chạy. |
| `GET` | `/api/meta` | Tên ứng dụng, mô hình, chế độ `openai`/`heuristic`. |
| `POST` | `/api/datasources/connect` | Kết nối, đọc schema, trả về `connection_id` và gợi ý câu hỏi. |
| `GET` | `/api/datasources/{id}` | Kiểm tra một kết nối còn sống. |
| `DELETE` | `/api/datasources/{id}` | Ngắt kết nối và xóa thông tin đăng nhập khỏi bộ nhớ. |
| `POST` | `/api/dashboard/generate` | Dashboard nhiều widget, theo `objective` nếu có. |
| `POST` | `/api/copilot/query` | Trả lời một câu hỏi bằng LangGraph. |

Tài liệu tương tác có ở <http://localhost:8000/docs>.

## Kiểm thử

```bash
cd powerbi-copilot-be && pytest            # test tích hợp tự bỏ qua nếu thiếu DB
cd powerbi-copilot-fe && npm run lint && npm run typecheck && npm test
```

Test tích hợp với PostgreSQL và MySQL thật chạy khi có `POSTGRES_TEST_URL` / `MYSQL_TEST_URL` (CI tự dựng cả hai). CI trên GitHub Actions còn build Docker Compose, kết nối database mẫu và dựng thử một dashboard.

## Cấu trúc thư mục

```text
powerbi-copilot-be/   FastAPI: kết nối DB, bộ chặn SQL, LangGraph, heuristic
powerbi-copilot-fe/   Next.js 16 + ECharts: dashboard, form kết nối, schema explorer
demo/init.sql         Dữ liệu bán hàng mẫu và tài khoản chỉ đọc
docker-compose.yml    Backend + frontend + PostgreSQL mẫu
```
