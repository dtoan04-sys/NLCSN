"""Real SQL Server integration & concurrency tests against DESKTOP-KTO6D9A\\SQLEXPRESS (CayKiengLa).

Verifies:
1. Concurrent order creation uses dbo.SEQ_DON_HANG & dbo.SEQ_CHI_TIET_DON_HANG (unique IDs + exact stock).
2. Concurrent voucher redemption enforces SOLUONGPHIEU atomically (SOLUONGDADUNG <= SOLUONGPHIEU).
3. Concurrent review creation uses dbo.SEQ_DANH_GIA_SAN_PHAM (unique MaDanhGia).
4. Strict cleanup leaves ZERO leftover test rows in CayKiengLa.

Skips cleanly ONLY if pyodbc is unavailable or SQL Server itself is unreachable.

Run with:
    python -m unittest -v ai-service/tests/test_sqlserver_concurrency.py
"""

import concurrent.futures
import os
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

AI_SERVICE_DIR = Path(__file__).resolve().parent.parent
if str(AI_SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(AI_SERVICE_DIR))

TRACKED_TABLES = (
    "SAN_PHAM",
    "CHUONG_TRINH_GIAM_GIA",
    "DON_HANG",
    "CHI_TIET_DON_HANG",
    "DANH_GIA_SAN_PHAM",
    "NGUOI_DUNG",
)


def _probe_direct_sqlserver(server_name: str, database_name: str):
    """Probe live SQL Server directly to distinguish unreachable DB from driver/config bugs."""
    try:
        import pyodbc
    except ImportError:
        return False, "pyodbc is not installed"

    candidates = [
        ("{SQL Server}", ""),
        ("{ODBC Driver 17 for SQL Server}", "TrustServerCertificate=yes;"),
        ("{ODBC Driver 18 for SQL Server}", "TrustServerCertificate=yes;"),
    ]
    last_err = None
    for driver, extra in candidates:
        try:
            conn_str = (
                f"DRIVER={driver};"
                f"SERVER={server_name};"
                f"DATABASE={database_name};"
                f"Trusted_Connection=yes;"
                f"{extra}"
            )
            conn = pyodbc.connect(conn_str, autocommit=True, timeout=3)
            conn.close()
            return True, f"Connected via {driver}"
        except Exception as exc:
            last_err = exc
    return False, f"SQL Server unreachable: {last_err}"


class SqlServerConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._prev_env = {
            k: os.environ.get(k)
            for k in ("SKIP_AI_LOAD", "USE_SQLITE", "SQLITE_DB_PATH")
        }
        os.environ["SKIP_AI_LOAD"] = "1"
        os.environ.pop("USE_SQLITE", None)
        os.environ.pop("SQLITE_DB_PATH", None)

        import main  # noqa: E402

        cls.main = main

        reachable, reason = _probe_direct_sqlserver(main.SERVER_NAME, main.DATABASE_NAME)
        if not reachable:
            cls._restore_env()
            raise unittest.SkipTest(f"Skipping real SQL Server concurrency tests ({reason})")

        conn = main.get_db_connection()
        try:
            if hasattr(conn, "_conn"):
                cls._restore_env()
                raise RuntimeError(
                    f"SQL Server IS reachable ({reason}), but main.get_db_connection() fell back to SQLite!"
                )
        finally:
            conn.close()

        # Ensure all SQL Server sequences exist and are synced
        main._SQLSERVER_SEQ_INITIALIZED = False
        main.ensure_db_schema()

        cls._initial_counts = cls._snapshot_table_counts()
        cls.client = TestClient(main.app)

    @classmethod
    def _restore_env(cls):
        for k, v in cls._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    @classmethod
    def _snapshot_table_counts(cls):
        conn = cls.main.get_db_connection()
        try:
            cur = conn.cursor()
            counts = {}
            for tbl in TRACKED_TABLES:
                cur.execute(f"SELECT COUNT(*) FROM dbo.{tbl}")
                counts[tbl] = int(cur.fetchone()[0])
            return counts
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls):
        try:
            final_counts = cls._snapshot_table_counts()
            if final_counts != cls._initial_counts:
                raise AssertionError(
                    f"Leftover test rows detected in SQL Server! Before={cls._initial_counts}, After={final_counts}"
                )
        finally:
            cls._restore_env()

    def _create_temp_product(self, initial_stock: int, name_tag: str) -> int:
        conn = self.main.get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT ISNULL(MAX(MASANPHAM), 0) + 1 FROM dbo.SAN_PHAM")
            sp_id = int(cur.fetchone()[0])
            cur.execute(
                """
                INSERT INTO dbo.SAN_PHAM (MASANPHAM, MALOAICAY, TENSANPHAM, SOLUONGTONKHO, KICHTHUOCCAY, TINHTRANGCAY, NGAYNHAP)
                VALUES (?, 1, ?, ?, N'Test 20cm', N'Khỏe mạnh', GETDATE())
                """,
                (sp_id, name_tag, initial_stock),
            )
            conn.commit()
            return sp_id
        finally:
            conn.close()

    def _cleanup_orders_and_items(self, order_ids):
        if not order_ids:
            return
        conn = self.main.get_db_connection()
        try:
            cur = conn.cursor()
            placeholders = ",".join("?" for _ in order_ids)
            cur.execute(
                f"DELETE FROM dbo.CHI_TIET_DON_HANG WHERE MADONHANG IN ({placeholders})",
                tuple(order_ids),
            )
            cur.execute(
                f"DELETE FROM dbo.DON_HANG WHERE MADONHANG IN ({placeholders})",
                tuple(order_ids),
            )
            conn.commit()
        finally:
            conn.close()

    def _delete_temp_product(self, sp_id: int):
        if sp_id is None:
            return
        conn = self.main.get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM dbo.SAN_PHAM WHERE MASANPHAM = ?", (sp_id,))
            conn.commit()
        finally:
            conn.close()

    def test_sqlserver_concurrent_order_creation_unique_ids_and_stock(self):
        initial_stock = 20
        num_threads = 8
        qty_per_order = 2
        temp_sp_id = self._create_temp_product(initial_stock, "__TEST_SQLSERVER_CONCUR_ORDER__")
        created_order_ids = []

        try:
            def place_order(idx: int):
                with TestClient(self.main.app) as c:
                    return c.post(
                        "/api/don-hang",
                        json={
                            "DiaChiNhanHang": f"SQLServer Concurrent Addr #{idx}",
                            "SdtNhanHang": "0905555555",
                            "PhuongThucThanhToan": "COD",
                            "Items": [{"MaSanPham": temp_sp_id, "SoLuongMua": qty_per_order}],
                        },
                    )

            with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as pool:
                responses = list(pool.map(place_order, range(num_threads)))

            ok_res = [r for r in responses if r.status_code == 200]
            created_order_ids = [r.json()["MaDonHang"] for r in ok_res]

            self.assertEqual(
                len(ok_res),
                num_threads,
                f"Expected {num_threads} succeeded orders, got {[(r.status_code, r.text) for r in responses]}",
            )
            self.assertEqual(
                len(set(created_order_ids)),
                num_threads,
                f"Duplicate MaDonHang on SQL Server: {created_order_ids}",
            )

            conn = self.main.get_db_connection()
            try:
                cur = conn.cursor()
                placeholders = ",".join("?" for _ in created_order_ids)
                cur.execute(
                    f"SELECT MACHITIETDONHANG, MADONHANG FROM dbo.CHI_TIET_DON_HANG WHERE MADONHANG IN ({placeholders})",
                    tuple(created_order_ids),
                )
                detail_rows = cur.fetchall()
                cur.execute("SELECT SOLUONGTONKHO FROM dbo.SAN_PHAM WHERE MASANPHAM = ?", (temp_sp_id,))
                stock_after = int(cur.fetchone()[0])
            finally:
                conn.close()

            detail_ids = [int(r[0]) for r in detail_rows]
            self.assertEqual(len(detail_rows), num_threads)
            self.assertEqual(len(set(detail_ids)), num_threads, f"Duplicate MaChiTietDonHang: {detail_ids}")
            self.assertEqual(stock_after, initial_stock - num_threads * qty_per_order)
        finally:
            self._cleanup_orders_and_items(created_order_ids)
            self._delete_temp_product(temp_sp_id)

    def test_sqlserver_concurrent_voucher_redemption_respects_limit(self):
        voucher_limit = 2
        num_threads = 6
        temp_sp_id = self._create_temp_product(50, "__TEST_SQLSERVER_CONCUR_VOUCHER__")
        temp_vid = None
        created_order_ids = []

        try:
            conn = self.main.get_db_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT ISNULL(MAX(MACHUONGTRINHGIAMGIA), 0) + 1 FROM dbo.CHUONG_TRINH_GIAM_GIA")
                temp_vid = int(cur.fetchone()[0])
                cur.execute(
                    """
                    INSERT INTO dbo.CHUONG_TRINH_GIAM_GIA (
                        MACHUONGTRINHGIAMGIA, TENMAGIAMGIA, TENCHUONGTRINHGIAMGIA,
                        LOAIGIAMGIA, GIATRIGIAM, TOIDA, TOITHIEU, SOLUONGPHIEU,
                        SOLUONGDADUNG, MOTA, NGAYBATDAU, NGAYKETTHUC
                    )
                    VALUES (?, ?, N'SQLServer Concurrent Voucher Test', 'GIAM_TIEN', 10000, 10000, 0, ?, 0, N'Temp test', '2020-01-01', '2099-12-31')
                    """,
                    (temp_vid, f"SQLTEST{temp_vid}", voucher_limit),
                )
                conn.commit()
            finally:
                conn.close()

            def redeem(idx: int):
                with TestClient(self.main.app) as c:
                    return c.post(
                        "/api/don-hang",
                        json={
                            "DiaChiNhanHang": f"SQLServer Voucher Addr #{idx}",
                            "SdtNhanHang": "0906666666",
                            "PhuongThucThanhToan": "COD",
                            "MaChuongTrinhGiamGia": temp_vid,
                            "Items": [{"MaSanPham": temp_sp_id, "SoLuongMua": 1}],
                        },
                    )

            with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as pool:
                responses = list(pool.map(redeem, range(num_threads)))

            ok_res = [r for r in responses if r.status_code == 200]
            err_res = [r for r in responses if r.status_code == 400]
            created_order_ids = [r.json()["MaDonHang"] for r in ok_res]

            self.assertEqual(
                len(ok_res),
                voucher_limit,
                f"Expected exact {voucher_limit} voucher wins, got {[(r.status_code, r.text) for r in responses]}",
            )
            self.assertEqual(len(err_res), num_threads - voucher_limit)

            conn = self.main.get_db_connection()
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT SOLUONGDADUNG FROM dbo.CHUONG_TRINH_GIAM_GIA WHERE MACHUONGTRINHGIAMGIA = ?",
                    (temp_vid,),
                )
                used_count = int(cur.fetchone()[0])
                cur.execute("SELECT SOLUONGTONKHO FROM dbo.SAN_PHAM WHERE MASANPHAM = ?", (temp_sp_id,))
                stock_after = int(cur.fetchone()[0])
            finally:
                conn.close()

            self.assertEqual(used_count, voucher_limit)
            self.assertEqual(stock_after, 50 - voucher_limit)
        finally:
            self._cleanup_orders_and_items(created_order_ids)
            if temp_vid is not None:
                conn = self.main.get_db_connection()
                try:
                    cur = conn.cursor()
                    cur.execute("DELETE FROM dbo.CHUONG_TRINH_GIAM_GIA WHERE MACHUONGTRINHGIAMGIA = ?", (temp_vid,))
                    conn.commit()
                finally:
                    conn.close()
            self._delete_temp_product(temp_sp_id)

    def test_sqlserver_concurrent_review_creation_unique_ids(self):
        num_threads = 8
        temp_sp_id = self._create_temp_product(5, "__TEST_SQLSERVER_CONCUR_REVIEW__")
        temp_uid = None
        created_review_ids = []

        try:
            conn = self.main.get_db_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT ISNULL(MAX(MANGUOIDUNG), 0) + 1 FROM dbo.NGUOI_DUNG")
                temp_uid = int(cur.fetchone()[0])
                cur.execute(
                    """
                    INSERT INTO dbo.NGUOI_DUNG (MANGUOIDUNG, TAIKHOAN, MATKHAU, HOTEN, EMAIL, VAITRO, NGAYDANGKY, TRANGTHAITAIKHOAN)
                    VALUES (?, ?, 'temp_pw_unused', N'SQLServer Test User', ?, 'KhachHang', GETDATE(), 'HoatDong')
                    """,
                    (temp_uid, f"__sqltest_user_{temp_uid}__", f"sqltest_{temp_uid}@example.com"),
                )
                conn.commit()
            finally:
                conn.close()

            token = self.main.create_access_token(temp_uid, f"__sqltest_user_{temp_uid}__", "USER")

            def submit_review(idx: int):
                with TestClient(self.main.app) as c:
                    return c.post(
                        "/api/danh-gia",
                        headers={"Authorization": f"Bearer {token}"},
                        json={
                            "MaSanPham": temp_sp_id,
                            "SoSao": 5,
                            "NoiDungBinhLuan": f"SQLServer concurrent review #{idx}",
                        },
                    )

            with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as pool:
                responses = list(pool.map(submit_review, range(num_threads)))

            ok_res = [r for r in responses if r.status_code == 200]
            created_review_ids = [r.json()["MaDanhGia"] for r in ok_res]

            self.assertEqual(
                len(ok_res),
                num_threads,
                f"Expected {num_threads} succeeded reviews, got {[(r.status_code, r.text) for r in responses]}",
            )
            self.assertEqual(
                len(set(created_review_ids)),
                num_threads,
                f"Duplicate MaDanhGia on SQL Server: {created_review_ids}",
            )

            conn = self.main.get_db_connection()
            try:
                cur = conn.cursor()
                placeholders = ",".join("?" for _ in created_review_ids)
                cur.execute(
                    f"SELECT MADANHGIA FROM dbo.DANH_GIA_SAN_PHAM WHERE MADANHGIA IN ({placeholders})",
                    tuple(created_review_ids),
                )
                rows = cur.fetchall()
            finally:
                conn.close()
            self.assertEqual(len(rows), num_threads)
        finally:
            if created_review_ids:
                conn = self.main.get_db_connection()
                try:
                    cur = conn.cursor()
                    placeholders = ",".join("?" for _ in created_review_ids)
                    cur.execute(
                        f"DELETE FROM dbo.DANH_GIA_SAN_PHAM WHERE MADANHGIA IN ({placeholders})",
                        tuple(created_review_ids),
                    )
                    conn.commit()
                finally:
                    conn.close()
            if temp_uid is not None:
                conn = self.main.get_db_connection()
                try:
                    cur = conn.cursor()
                    cur.execute("DELETE FROM dbo.NGUOI_DUNG WHERE MANGUOIDUNG = ?", (temp_uid,))
                    conn.commit()
                finally:
                    conn.close()
            self._delete_temp_product(temp_sp_id)

    def test_concurrent_cancel_and_terminal_transitions_sqlserver(self):
        initial_stock = 10
        temp_sp_id = self._create_temp_product(initial_stock=initial_stock, name_tag="__sqltest_cancel_sp__")
        temp_voucher_id = None
        created_order_ids = []
        token_admin = self.main.create_access_token(999, "admin", "ADMIN")

        try:
            conn = self.main.get_db_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT ISNULL(MAX(MACHUONGTRINHGIAMGIA), 0) + 1 FROM dbo.CHUONG_TRINH_GIAM_GIA")
                temp_voucher_id = int(cur.fetchone()[0])
                cur.execute(
                    """
                    INSERT INTO dbo.CHUONG_TRINH_GIAM_GIA (
                        MACHUONGTRINHGIAMGIA, TENMAGIAMGIA, TENCHUONGTRINHGIAMGIA,
                        LOAIGIAMGIA, GIATRIGIAM, TOIDA, TOITHIEU, SOLUONGPHIEU, SOLUONGDADUNG,
                        MOTA, NGAYBATDAU, NGAYKETTHUC
                    )
                    VALUES (?, ?, N'SQLServer Cancel Test', 'SoTien', 10000, 10000, 0, 5, 0, N'Test', NULL, NULL)
                    """,
                    (temp_voucher_id, f"__SQLTEST_CANCEL_{temp_voucher_id}__"),
                )
                conn.commit()
            finally:
                conn.close()

            # 1. Order A: concurrent cancel by admin vs admin -> only 1 succeeds, stock & voucher restored once
            r_ord = self.client.post(
                "/api/don-hang",
                json={
                    "DiaChiNhanHang": "SQLServer Concurrent Cancel",
                    "SdtNhanHang": "0901234567",
                    "PhuongThucThanhToan": "COD",
                    "MaChuongTrinhGiamGia": temp_voucher_id,
                    "Items": [{"MaSanPham": temp_sp_id, "SoLuongMua": 3}],
                },
            )
            self.assertEqual(r_ord.status_code, 200, r_ord.text)
            oid_a = r_ord.json()["MaDonHang"]
            created_order_ids.append(oid_a)

            def _admin_cancel(_idx: int):
                with TestClient(self.main.app) as c:
                    return c.put(
                        f"/api/admin/don-hang/{oid_a}/trang-thai",
                        headers={"Authorization": f"Bearer {token_admin}"},
                        json={"TrangThaiDonHang": "Đã hủy"},
                    )

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                responses = list(pool.map(_admin_cancel, range(6)))

            codes = [r.status_code for r in responses]
            self.assertEqual(codes.count(200), 1, f"Expected 1 success, got {codes}")
            self.assertEqual(codes.count(409), 5, f"Expected 5 409s, got {codes}")

            # Verify Đã hủy -> Đã giao hàng returns 409 and keeps stock & status intact
            r_reopen = self.client.put(
                f"/api/admin/don-hang/{oid_a}/trang-thai",
                headers={"Authorization": f"Bearer {token_admin}"},
                json={"TrangThaiDonHang": "Đã giao hàng"},
            )
            self.assertEqual(r_reopen.status_code, 409)

            conn = self.main.get_db_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT SOLUONGTONKHO FROM dbo.SAN_PHAM WHERE MASANPHAM = ?", (temp_sp_id,))
                self.assertEqual(int(cur.fetchone()[0]), initial_stock)
                cur.execute("SELECT SOLUONGDADUNG FROM dbo.CHUONG_TRINH_GIAM_GIA WHERE MACHUONGTRINHGIAMGIA = ?", (temp_voucher_id,))
                self.assertEqual(int(cur.fetchone()[0]), 0)
                cur.execute("SELECT TRANGTHAIDONHANG FROM dbo.DON_HANG WHERE MADONHANG = ?", (oid_a,))
                self.assertEqual(cur.fetchone()[0], "Đã hủy")
            finally:
                conn.close()

            # 2. Order B: deliver -> Đã giao hàng -> Đã hủy must return 409 and keep stock unchanged
            r_ord_b = self.client.post(
                "/api/don-hang",
                json={
                    "DiaChiNhanHang": "SQLServer Delivered Terminal",
                    "SdtNhanHang": "0901234567",
                    "PhuongThucThanhToan": "COD",
                    "Items": [{"MaSanPham": temp_sp_id, "SoLuongMua": 2}],
                },
            )
            self.assertEqual(r_ord_b.status_code, 200, r_ord_b.text)
            oid_b = r_ord_b.json()["MaDonHang"]
            created_order_ids.append(oid_b)

            for next_st in ("Đã xác nhận", "Đang giao", "Đã giao hàng"):
                r_step = self.client.put(
                    f"/api/admin/don-hang/{oid_b}/trang-thai",
                    headers={"Authorization": f"Bearer {token_admin}"},
                    json={"TrangThaiDonHang": next_st},
                )
                self.assertEqual(r_step.status_code, 200, r_step.text)

            r_cancel_deliv = self.client.put(
                f"/api/admin/don-hang/{oid_b}/trang-thai",
                headers={"Authorization": f"Bearer {token_admin}"},
                json={"TrangThaiDonHang": "Đã hủy"},
            )
            self.assertEqual(r_cancel_deliv.status_code, 409)

            conn = self.main.get_db_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT SOLUONGTONKHO FROM dbo.SAN_PHAM WHERE MASANPHAM = ?", (temp_sp_id,))
                self.assertEqual(int(cur.fetchone()[0]), initial_stock - 2)
                cur.execute("SELECT TRANGTHAIDONHANG FROM dbo.DON_HANG WHERE MADONHANG = ?", (oid_b,))
                self.assertEqual(cur.fetchone()[0], "Đã giao hàng")
            finally:
                conn.close()
        finally:
            self._cleanup_orders_and_items(created_order_ids)
            if temp_voucher_id is not None:
                conn = self.main.get_db_connection()
                try:
                    cur = conn.cursor()
                    cur.execute("DELETE FROM dbo.CHUONG_TRINH_GIAM_GIA WHERE MACHUONGTRINHGIAMGIA = ?", (temp_voucher_id,))
                    conn.commit()
                finally:
                    conn.close()
            self._delete_temp_product(temp_sp_id)


if __name__ == "__main__":
    unittest.main()
