"""Integration tests for authentication, ownership, concurrency, uploads, online learning, and CORS.

Run with:
    python -m unittest -v ai-service/tests/test_security_and_orders.py
"""

import concurrent.futures
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from PIL import Image

AI_SERVICE_DIR = Path(__file__).resolve().parent.parent
if str(AI_SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(AI_SERVICE_DIR))


class SecurityAndOrdersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._prev_env = {
            k: os.environ.get(k)
            for k in ("SKIP_AI_LOAD", "USE_SQLITE", "SQLITE_DB_PATH")
        }
        cls.tmp_dir = Path(tempfile.mkdtemp(prefix="florabotanic_test_"))
        cls.db_copy = cls.tmp_dir / "test_caykiengla.db"
        shutil.copy2(AI_SERVICE_DIR / "caykiengla.db", cls.db_copy)

        os.environ["SKIP_AI_LOAD"] = "1"
        os.environ["USE_SQLITE"] = "1"
        os.environ["SQLITE_DB_PATH"] = str(cls.db_copy)

        import main  # noqa: E402

        cls.main = main
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Existing 5 tests (kept intact)
    # ------------------------------------------------------------------
    def test_auth_secret_not_hardcoded(self):
        self.assertGreaterEqual(len(self.main.AUTH_SECRET_KEY), 32)
        self.assertNotIn(b"florabotanic-kieng-la-hmac-secret-2026", self.main.AUTH_SECRET_KEY)

    def test_orders_endpoint_requires_auth_and_owner(self):
        self.assertEqual(self.client.get("/api/nguoi-dung/1/don-hang").status_code, 401)

        token_user_2 = self.main.create_access_token(2, "user2", "USER")
        res_other = self.client.get(
            "/api/nguoi-dung/1/don-hang",
            headers={"Authorization": f"Bearer {token_user_2}"},
        )
        self.assertEqual(res_other.status_code, 403)

        token_admin = self.main.create_access_token(999, "admin", "ADMIN")
        res_admin = self.client.get(
            "/api/nguoi-dung/1/don-hang",
            headers={"Authorization": f"Bearer {token_admin}"},
        )
        self.assertEqual(res_admin.status_code, 200)

    def test_guest_order_cannot_spoof_user_id_or_shipping(self):
        res = self.client.post(
            "/api/don-hang",
            json={
                "MaNguoiDung": 1,
                "DiaChiNhanHang": "Guest Test Address",
                "SdtNhanHang": "0901234567",
                "PhuongThucThanhToan": "COD",
                "PhiVanChuyen": 0,
                "Items": [{"MaSanPham": 1, "SoLuongMua": 1}],
            },
        )
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        expected_ship = 0.0 if body["TamTinh"] >= 500000.0 else 30000.0
        self.assertEqual(body["PhiVanChuyen"], expected_ship)

        conn = self.main.get_db_connection()
        saved_uid = conn.cursor().execute(
            "SELECT MANGUOIDUNG FROM DON_HANG WHERE MADONHANG = ?", (body["MaDonHang"],)
        ).fetchone()[0]
        conn.close()
        self.assertIsNone(saved_uid)

    def test_two_consecutive_guest_orders_succeed(self):
        """Ensure multiple guest orders (MANGUOIDUNG=NULL, MAGIOHANG=NULL) do not conflict."""
        order_ids = []
        for idx in range(2):
            res = self.client.post(
                "/api/don-hang",
                json={
                    "DiaChiNhanHang": f"Guest Order #{idx + 1}",
                    "SdtNhanHang": "0901234567",
                    "PhuongThucThanhToan": "COD",
                    "Items": [{"MaSanPham": 1, "SoLuongMua": 1}],
                },
            )
            self.assertEqual(res.status_code, 200, res.text)
            order_ids.append(res.json()["MaDonHang"])
        self.assertEqual(len(set(order_ids)), 2)

    def test_order_rollback_preserves_stock_on_failure(self):
        conn = self.main.get_db_connection()
        stock_before = conn.cursor().execute(
            "SELECT SOLUONGTONKHO FROM SAN_PHAM WHERE MASANPHAM = 1"
        ).fetchone()[0]
        conn.close()

        res = self.client.post(
            "/api/don-hang",
            json={
                "DiaChiNhanHang": "Rollback Test",
                "SdtNhanHang": "0901234567",
                "PhuongThucThanhToan": "COD",
                "Items": [
                    {"MaSanPham": 1, "SoLuongMua": 1},
                    {"MaSanPham": 2, "SoLuongMua": 999999},
                ],
            },
        )
        self.assertEqual(res.status_code, 400)

        conn = self.main.get_db_connection()
        stock_after = conn.cursor().execute(
            "SELECT SOLUONGTONKHO FROM SAN_PHAM WHERE MASANPHAM = 1"
        ).fetchone()[0]
        conn.close()
        self.assertEqual(stock_after, stock_before)

    # ------------------------------------------------------------------
    # New P1 / P2 root-cause verification tests (7 tests)
    # ------------------------------------------------------------------
    def test_review_cannot_spoof_user_id(self):
        token_u1 = self.main.create_access_token(1, "user1", "USER")
        token_u2 = self.main.create_access_token(2, "user2", "USER")

        # Create real orders for user 1 and user 2 on product #1
        r_ord1 = self.client.post(
            "/api/don-hang",
            headers={"Authorization": f"Bearer {token_u1}"},
            json={
                "DiaChiNhanHang": "User 1 Addr",
                "SdtNhanHang": "0901111111",
                "PhuongThucThanhToan": "COD",
                "Items": [{"MaSanPham": 1, "SoLuongMua": 1}],
            },
        )
        self.assertEqual(r_ord1.status_code, 200, r_ord1.text)
        order_u1 = r_ord1.json()["MaDonHang"]

        r_ord2 = self.client.post(
            "/api/don-hang",
            headers={"Authorization": f"Bearer {token_u2}"},
            json={
                "DiaChiNhanHang": "User 2 Addr",
                "SdtNhanHang": "0902222222",
                "PhuongThucThanhToan": "COD",
                "Items": [{"MaSanPham": 1, "SoLuongMua": 1}],
            },
        )
        self.assertEqual(r_ord2.status_code, 200, r_ord2.text)
        order_u2 = r_ord2.json()["MaDonHang"]

        # 1. Unauthenticated caller passing MaNguoiDung must be rejected with 401
        r_unauth = self.client.post(
            "/api/danh-gia",
            json={
                "MaSanPham": 1,
                "MaNguoiDung": 1,
                "MaDonHang": order_u1,
                "SoSao": 5,
                "NoiDungBinhLuan": "Unauthenticated spoof attempt",
            },
        )
        self.assertEqual(r_unauth.status_code, 401)

        # 2. Authenticated user 2 spoofing user 1's MaNguoiDung + user 1's MaDonHang
        #    must NOT attach user 1's order
        r_spoof_order = self.client.post(
            "/api/danh-gia",
            headers={"Authorization": f"Bearer {token_u2}"},
            json={
                "MaSanPham": 1,
                "MaNguoiDung": 1,
                "MaDonHang": order_u1,
                "SoSao": 5,
                "NoiDungBinhLuan": "Spoof user 1 order attempt",
            },
        )
        self.assertEqual(r_spoof_order.status_code, 200, r_spoof_order.text)
        rev_id_1 = r_spoof_order.json()["MaDanhGia"]

        # 3. Authenticated user 2 spoofing MaNguoiDung=1 without MaDonHang must resolve
        #    order strictly from JWT sub (user 2 -> order_u2), NOT user 1
        r_spoof_uid = self.client.post(
            "/api/danh-gia",
            headers={"Authorization": f"Bearer {token_u2}"},
            json={
                "MaSanPham": 1,
                "MaNguoiDung": 1,
                "SoSao": 5,
                "NoiDungBinhLuan": "Spoof user 1 id attempt",
            },
        )
        self.assertEqual(r_spoof_uid.status_code, 200, r_spoof_uid.text)
        rev_id_2 = r_spoof_uid.json()["MaDanhGia"]

        conn = self.main.get_db_connection()
        cur = conn.cursor()
        saved_dh_1 = cur.execute(
            "SELECT MADONHANG FROM DANH_GIA_SAN_PHAM WHERE MADANHGIA = ?", (rev_id_1,)
        ).fetchone()[0]
        saved_dh_2 = cur.execute(
            "SELECT MADONHANG FROM DANH_GIA_SAN_PHAM WHERE MADANHGIA = ?", (rev_id_2,)
        ).fetchone()[0]
        conn.close()

        self.assertIsNone(saved_dh_1)
        self.assertEqual(saved_dh_2, order_u2)
        self.assertNotEqual(saved_dh_2, order_u1)

    def test_concurrent_order_creation_no_duplicate_ids(self):
        target_sp = 3
        initial_stock = 20
        num_threads = 8
        qty_per_order = 2

        conn = self.main.get_db_connection()
        conn.cursor().execute(
            "UPDATE SAN_PHAM SET SOLUONGTONKHO = ? WHERE MASANPHAM = ?",
            (initial_stock, target_sp),
        )
        conn.commit()
        conn.close()

        def place_order(idx: int):
            with TestClient(self.main.app) as c:
                return c.post(
                    "/api/don-hang",
                    json={
                        "DiaChiNhanHang": f"Concurrent Addr #{idx}",
                        "SdtNhanHang": "0903333333",
                        "PhuongThucThanhToan": "COD",
                        "Items": [{"MaSanPham": target_sp, "SoLuongMua": qty_per_order}],
                    },
                )

        with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as pool:
            responses = list(pool.map(place_order, range(num_threads)))

        ok_res = [r for r in responses if r.status_code == 200]
        self.assertEqual(
            len(ok_res),
            num_threads,
            f"Expected {num_threads} succeeded orders, got {[r.status_code for r in responses]}",
        )

        order_ids = [r.json()["MaDonHang"] for r in ok_res]
        self.assertEqual(len(set(order_ids)), num_threads)

        conn = self.main.get_db_connection()
        cur = conn.cursor()
        placeholders = ",".join("?" for _ in order_ids)
        detail_rows = cur.execute(
            f"SELECT MACHITIETDONHANG, MADONHANG FROM CHI_TIET_DON_HANG WHERE MADONHANG IN ({placeholders})",
            tuple(order_ids),
        ).fetchall()
        stock_after = cur.execute(
            "SELECT SOLUONGTONKHO FROM SAN_PHAM WHERE MASANPHAM = ?", (target_sp,)
        ).fetchone()[0]
        conn.close()

        detail_ids = [row[0] for row in detail_rows]
        self.assertEqual(len(detail_rows), num_threads)
        self.assertEqual(len(set(detail_ids)), num_threads)
        self.assertEqual(stock_after, initial_stock - num_threads * qty_per_order)

    def test_concurrent_voucher_redemption_respects_limit(self):
        target_sp = 4
        voucher_limit = 2
        num_threads = 6

        conn = self.main.get_db_connection()
        cur = conn.cursor()
        cur.execute("UPDATE SAN_PHAM SET SOLUONGTONKHO = 50 WHERE MASANPHAM = ?", (target_sp,))
        next_vid = cur.execute(
            "SELECT ISNULL(MAX(MACHUONGTRINHGIAMGIA), 0) + 1 FROM CHUONG_TRINH_GIAM_GIA"
        ).fetchone()[0]
        cur.execute(
            """
            INSERT INTO CHUONG_TRINH_GIAM_GIA (
                MACHUONGTRINHGIAMGIA, TENMAGIAMGIA, TENCHUONGTRINHGIAMGIA,
                LOAIGIAMGIA, GIATRIGIAM, TOIDA, TOITHIEU, SOLUONGPHIEU,
                SOLUONGDADUNG, MOTA, NGAYBATDAU, NGAYKETTHUC
            )
            VALUES (?, ?, ?, 'GIAM_TIEN', 10000, 10000, 0, ?, 0, 'Concurrent test voucher', '2020-01-01', '2099-12-31')
            """,
            (next_vid, f"CONCUR{next_vid}", "Voucher Concurrent Test", voucher_limit),
        )
        conn.commit()
        conn.close()

        def redeem_order(idx: int):
            with TestClient(self.main.app) as c:
                return c.post(
                    "/api/don-hang",
                    json={
                        "DiaChiNhanHang": f"Voucher Addr #{idx}",
                        "SdtNhanHang": "0904444444",
                        "PhuongThucThanhToan": "COD",
                        "MaChuongTrinhGiamGia": next_vid,
                        "Items": [{"MaSanPham": target_sp, "SoLuongMua": 1}],
                    },
                )

        with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as pool:
            responses = list(pool.map(redeem_order, range(num_threads)))

        ok_res = [r for r in responses if r.status_code == 200]
        err_res = [r for r in responses if r.status_code == 400]

        self.assertLessEqual(len(ok_res), voucher_limit)
        self.assertEqual(len(ok_res), voucher_limit, f"Statuses: {[r.status_code for r in responses]}")
        self.assertEqual(len(err_res), num_threads - voucher_limit)

        conn = self.main.get_db_connection()
        used_count = conn.cursor().execute(
            "SELECT SOLUONGDADUNG FROM CHUONG_TRINH_GIAM_GIA WHERE MACHUONGTRINHGIAMGIA = ?",
            (next_vid,),
        ).fetchone()[0]
        conn.close()
        self.assertLessEqual(used_count, voucher_limit)
        self.assertEqual(used_count, voucher_limit)

    def test_upload_and_ai_reject_fake_image(self):
        fake_bytes = b"<html><body>This is NOT a real JPEG image</body></html>"
        token_user = self.main.create_access_token(2, "user2", "USER")
        token_admin = self.main.create_access_token(999, "admin", "ADMIN")

        # Unauthorized callers to /api/upload must be rejected (401 unauth, 403 non-admin)
        r_unauth = self.client.post(
            "/api/upload",
            files={"file": ("fake.jpg", fake_bytes, "image/jpeg")},
        )
        self.assertEqual(r_unauth.status_code, 401)

        r_non_admin = self.client.post(
            "/api/upload",
            headers={"Authorization": f"Bearer {token_user}"},
            files={"file": ("fake.jpg", fake_bytes, "image/jpeg")},
        )
        self.assertEqual(r_non_admin.status_code, 403)

        # Authorized admin uploading fake .jpg -> 400
        r_admin_fake = self.client.post(
            "/api/upload",
            headers={"Authorization": f"Bearer {token_admin}"},
            files={"file": ("fake.jpg", fake_bytes, "image/jpeg")},
        )
        self.assertEqual(r_admin_fake.status_code, 400, r_admin_fake.text)

        # Public AI endpoint /api/nhan-dien-anh uploading fake .jpg -> 400
        r_ai_fake = self.client.post(
            "/api/nhan-dien-anh",
            files={"file": ("fake.jpg", fake_bytes, "image/jpeg")},
        )
        self.assertEqual(r_ai_fake.status_code, 400, r_ai_fake.text)

    def test_upload_and_ai_reject_oversized_file(self):
        token_admin = self.main.create_access_token(999, "admin", "ADMIN")
        oversized = b"\xff\xd8\xff\xe0" + (b"\x00" * (10 * 1024 * 1024 + 1024))

        r_upload_big = self.client.post(
            "/api/upload",
            headers={"Authorization": f"Bearer {token_admin}"},
            files={"file": ("huge.jpg", oversized, "image/jpeg")},
        )
        self.assertEqual(r_upload_big.status_code, 413, r_upload_big.text)

        r_ai_big = self.client.post(
            "/api/nhan-dien-anh",
            files={"file": ("huge.jpg", oversized, "image/jpeg")},
        )
        self.assertEqual(r_ai_big.status_code, 413, r_ai_big.text)

    def test_force_save_without_validation_blocks_hot_reload(self):
        import online_learning  # noqa: E402

        ol_tmp = self.tmp_dir / "ol_force_save_test"
        model_dir = ol_tmp / "model"
        buf_dir = ol_tmp / "buffer" / "001_test_plant"
        model_dir.mkdir(parents=True, exist_ok=True)
        buf_dir.mkdir(parents=True, exist_ok=True)

        # Create 1 original image + 3 augmented variants (all belonging to 1 unique source group)
        img_paths = []
        for suffix in ["", "_aug_flip", "_aug_rot", "_aug_bright"]:
            p = buf_dir / f"sample_01{suffix}.jpg"
            Image.new("RGB", (32, 32), color=(40, 140, 60)).save(p, format="JPEG")
            img_paths.append(p)

        prod_model_path = model_dir / "best_model_online.keras"
        exp_model_path = model_dir / "experimental_online_force_save.keras"
        status_path = ol_tmp / "online_learning_status.json"
        fake_base_model = model_dir / "base.keras"
        fake_base_model.write_bytes(b"fake-base")

        class _FakeBN:
            pass

        class _FakeLayer:
            def __init__(self):
                self.trainable = True

        class _FakeModel:
            def __init__(self):
                self.input_shape = (None, 32, 32, 3)
                self.layers = [_FakeLayer(), _FakeLayer()]
                self.saved_paths = []

            def compile(self, **kwargs):
                pass

            def fit(self, *args, **kwargs):
                pass

            def evaluate(self, *args, **kwargs):
                return [0.5, 0.8]

            def save(self, path_str):
                self.saved_paths.append(path_str)
                Path(path_str).write_bytes(b"fake-keras-checkpoint")

        fake_tf = types.ModuleType("tensorflow")
        fake_tf.keras = types.SimpleNamespace(
            layers=types.SimpleNamespace(BatchNormalization=_FakeBN),
            optimizers=types.SimpleNamespace(Adam=lambda learning_rate=1e-5: ("adam", learning_rate)),
        )

        fake_model = _FakeModel()
        hot_reload_calls = []

        with mock.patch.dict(os.environ, {"SKIP_AI_LOAD": "0"}), \
             mock.patch.dict(sys.modules, {"tensorflow": fake_tf}), \
             mock.patch.object(online_learning, "ONLINE_MODEL_PATH", prod_model_path), \
             mock.patch.object(online_learning, "EXPERIMENTAL_FORCE_SAVE_MODEL_PATH", exp_model_path), \
             mock.patch.object(online_learning, "STATUS_FILE_PATH", status_path), \
             mock.patch.object(online_learning, "_find_base_model_path", return_value=fake_base_model), \
             mock.patch.object(
                 online_learning,
                 "_collect_online_buffer_samples",
                 return_value=(img_paths, [0, 0, 0, 0], [1.5, 1.5, 1.5, 1.5], 4, 1),
             ), \
             mock.patch.object(online_learning, "_collect_replay_samples", return_value=([], [], [])), \
             mock.patch.object(online_learning, "_load_keras_compat", return_value=fake_model):
            res = online_learning.run_online_incremental_update(
                epochs=1,
                batch_size=2,
                force_save=True,
                on_model_saved=lambda p: hot_reload_calls.append(p),
            )

        self.assertIs(res["quality_gate_passed"], False)
        self.assertIs(res["saved_by_force"], True)
        self.assertIs(res["eligible_for_hot_reload"], False)
        self.assertIs(res["saved"], False)
        self.assertIs(res["model_saved_production"], False)
        self.assertIsNone(res["model_path"])
        self.assertIsNone(res["production_model_path"])
        self.assertFalse(prod_model_path.exists(), "Production best_model_online.keras must NOT be written!")
        self.assertEqual(hot_reload_calls, [], "on_model_saved hot-reload callback must NOT be invoked!")
        self.assertEqual(res["experimental_checkpoint_path"], str(exp_model_path))
        self.assertTrue(exp_model_path.exists(), "Experimental force-save checkpoint must be written separately!")

        # Defensive guard in main.hot_reload_online_model must also refuse experimental checkpoints
        self.assertFalse(self.main.hot_reload_online_model(str(exp_model_path)))

    def test_cors_blocks_disallowed_origin(self):
        # Disallowed origin on preflight OPTIONS and GET /health
        r_evil_opt = self.client.options(
            "/health",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertNotEqual(r_evil_opt.headers.get("access-control-allow-origin"), "https://evil.example.com")
        self.assertNotEqual(r_evil_opt.headers.get("access-control-allow-origin"), "*")
        self.assertNotEqual(r_evil_opt.headers.get("access-control-allow-credentials"), "true")

        r_evil_get = self.client.get(
            "/health",
            headers={"Origin": "https://evil.example.com"},
        )
        self.assertEqual(r_evil_get.status_code, 200)
        self.assertIsNone(r_evil_get.headers.get("access-control-allow-origin"))
        self.assertNotEqual(r_evil_get.headers.get("access-control-allow-credentials"), "true")

        # Allowed origins: http://localhost:5173 and https://localhost
        for allowed_origin in ("http://localhost:5173", "https://localhost"):
            r_ok_get = self.client.get("/health", headers={"Origin": allowed_origin})
            self.assertEqual(r_ok_get.status_code, 200)
            self.assertEqual(r_ok_get.headers.get("access-control-allow-origin"), allowed_origin)
            self.assertNotEqual(r_ok_get.headers.get("access-control-allow-credentials"), "true")

            r_ok_opt = self.client.options(
                "/health",
                headers={
                    "Origin": allowed_origin,
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(r_ok_opt.headers.get("access-control-allow-origin"), allowed_origin)
            self.assertNotEqual(r_ok_opt.headers.get("access-control-allow-credentials"), "true")

    # ------------------------------------------------------------------
    # Wave-3 hardening tests (3 tests -> 15 total)
    # ------------------------------------------------------------------
    def test_concurrent_review_creation_no_duplicate_ids(self):
        num_threads = 8
        token_u2 = self.main.create_access_token(2, "user2", "USER")

        def submit_review(idx: int):
            with TestClient(self.main.app) as c:
                return c.post(
                    "/api/danh-gia",
                    headers={"Authorization": f"Bearer {token_u2}"},
                    json={
                        "MaSanPham": 1,
                        "SoSao": 5,
                        "NoiDungBinhLuan": f"Concurrent review #{idx}",
                    },
                )

        with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as pool:
            responses = list(pool.map(submit_review, range(num_threads)))

        ok_res = [r for r in responses if r.status_code == 200]
        self.assertEqual(
            len(ok_res),
            num_threads,
            f"Expected {num_threads} succeeded reviews, got {[(r.status_code, r.text) for r in responses]}",
        )

        review_ids = [r.json()["MaDanhGia"] for r in ok_res]
        self.assertEqual(len(set(review_ids)), num_threads, f"Duplicate MaDanhGia found: {review_ids}")

        conn = self.main.get_db_connection()
        cur = conn.cursor()
        placeholders = ",".join("?" for _ in review_ids)
        rows = cur.execute(
            f"SELECT MADANHGIA FROM DANH_GIA_SAN_PHAM WHERE MADANHGIA IN ({placeholders})",
            tuple(review_ids),
        ).fetchall()
        conn.close()
        self.assertEqual(len(rows), num_threads)

    def test_rate_limit_ignores_spoofed_xff_from_untrusted_client(self):
        # 1. Direct unit check of _get_client_ip for trusted vs untrusted peers
        def _make_req(peer_host: str, xff: str = ""):
            headers = {"x-forwarded-for": xff} if xff else {}
            return types.SimpleNamespace(
                client=types.SimpleNamespace(host=peer_host),
                headers=headers,
            )

        with mock.patch.dict(os.environ, {"TRUSTED_PROXIES": "127.0.0.1,::1"}):
            # Untrusted peer spoofing X-Forwarded-For -> header MUST be ignored
            self.assertEqual(
                self.main._get_client_ip(_make_req("198.51.100.9", "203.0.113.50")),
                "198.51.100.9",
            )
            # Trusted proxy (127.0.0.1) -> walk right-to-left skipping trusted hops
            self.assertEqual(
                self.main._get_client_ip(_make_req("127.0.0.1", "198.51.100.1, 203.0.113.50, 127.0.0.1")),
                "203.0.113.50",
            )

        # 2. HTTP TestClient check: TestClient peer is "testclient" (untrusted under default TRUSTED_PROXIES)
        fake_bytes = b"not-an-image"
        try:
            with self.main._AI_RATE_LOCK:
                self.main._AI_RATE_BUCKETS.clear()

            with mock.patch.dict(
                os.environ,
                {"AI_RATE_LIMIT_PER_MIN": "3", "TRUSTED_PROXIES": "127.0.0.1,::1"},
            ):
                statuses = []
                for idx in range(4):
                    resp = self.client.post(
                        "/api/nhan-dien-anh",
                        headers={"X-Forwarded-For": f"10.0.0.{idx + 1}"},
                        files={"file": ("fake.jpg", fake_bytes, "image/jpeg")},
                    )
                    statuses.append(resp.status_code)
                self.assertTrue(all(s != 429 for s in statuses[:3]), f"Early 429: {statuses}")
                self.assertEqual(statuses[3], 429, f"Expected 429 when spoofing XFF from untrusted client: {statuses}")

            # 3. Trusted proxy branch: add "testclient" to TRUSTED_PROXIES -> distinct XFF hops get distinct buckets
            with self.main._AI_RATE_LOCK:
                self.main._AI_RATE_BUCKETS.clear()

            with mock.patch.dict(
                os.environ,
                {"AI_RATE_LIMIT_PER_MIN": "3", "TRUSTED_PROXIES": "127.0.0.1,::1,testclient"},
            ):
                distinct_statuses = []
                for idx in range(4):
                    resp = self.client.post(
                        "/api/nhan-dien-anh",
                        headers={"X-Forwarded-For": f"203.0.113.{idx + 10}"},
                        files={"file": ("fake.jpg", fake_bytes, "image/jpeg")},
                    )
                    distinct_statuses.append(resp.status_code)
                self.assertTrue(
                    all(s != 429 for s in distinct_statuses),
                    f"Trusted proxy distinct XFF clients should not share bucket: {distinct_statuses}",
                )

                # Same XFF client via trusted proxy still hits 429 on 4th request
                same_statuses = []
                for _ in range(4):
                    resp = self.client.post(
                        "/api/nhan-dien-anh",
                        headers={"X-Forwarded-For": "203.0.113.99, 127.0.0.1"},
                        files={"file": ("fake.jpg", fake_bytes, "image/jpeg")},
                    )
                    same_statuses.append(resp.status_code)
                self.assertTrue(all(s != 429 for s in same_statuses[:3]), f"Early 429: {same_statuses}")
                self.assertEqual(same_statuses[3], 429, f"Same XFF client via trusted proxy must hit 429: {same_statuses}")
        finally:
            with self.main._AI_RATE_LOCK:
                self.main._AI_RATE_BUCKETS.clear()

    def test_cors_blocks_arbitrary_vercel_and_trycloudflare_subdomains(self):
        blocked_origins = (
            "https://evil-attacker.vercel.app",
            "https://evil.trycloudflare.com",
        )
        for origin in blocked_origins:
            r_opt = self.client.options(
                "/health",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertIsNone(
                r_opt.headers.get("access-control-allow-origin"),
                f"OPTIONS must block arbitrary origin {origin}, got {r_opt.headers.get('access-control-allow-origin')}",
            )
            self.assertNotEqual(r_opt.headers.get("access-control-allow-credentials"), "true")

            r_get = self.client.get("/health", headers={"Origin": origin})
            self.assertEqual(r_get.status_code, 200)
            self.assertIsNone(
                r_get.headers.get("access-control-allow-origin"),
                f"GET must block arbitrary origin {origin}, got {r_get.headers.get('access-control-allow-origin')}",
            )
            self.assertNotEqual(r_get.headers.get("access-control-allow-credentials"), "true")

        for allowed_origin in ("http://localhost:5173", "https://localhost"):
            r_get = self.client.get("/health", headers={"Origin": allowed_origin})
            self.assertEqual(r_get.status_code, 200)
            self.assertEqual(r_get.headers.get("access-control-allow-origin"), allowed_origin)
            self.assertNotEqual(r_get.headers.get("access-control-allow-credentials"), "true")

            r_opt = self.client.options(
                "/health",
                headers={
                    "Origin": allowed_origin,
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(r_opt.headers.get("access-control-allow-origin"), allowed_origin)
            self.assertNotEqual(r_opt.headers.get("access-control-allow-credentials"), "true")

    # ------------------------------------------------------------------
    # Order status state machine & concurrency tests
    # ------------------------------------------------------------------
    def _get_stock(self, ma_san_pham: int) -> int:
        conn = self.main.get_db_connection()
        try:
            row = conn.cursor().execute(
                "SELECT SOLUONGTONKHO FROM SAN_PHAM WHERE MASANPHAM = ?", (ma_san_pham,)
            ).fetchone()
            return int(row[0])
        finally:
            conn.close()

    def _get_order_status_and_payment(self, ma_don_hang: int):
        conn = self.main.get_db_connection()
        try:
            row = conn.cursor().execute(
                "SELECT TRANGTHAIDONHANG, TRANGTHAITHANHTOAN FROM DON_HANG WHERE MADONHANG = ?",
                (ma_don_hang,),
            ).fetchone()
            return row[0], row[1]
        finally:
            conn.close()

    def test_order_state_machine_blocks_terminal_transitions_with_409(self):
        token_user = self.main.create_access_token(1, "user1", "USER")
        token_admin = self.main.create_access_token(999, "admin", "ADMIN")

        # Ensure product 1 has enough stock
        conn = self.main.get_db_connection()
        conn.cursor().execute("UPDATE SAN_PHAM SET SOLUONGTONKHO = SOLUONGTONKHO + 20 WHERE MASANPHAM = 1")
        conn.commit()
        conn.close()

        stock_start = self._get_stock(1)

        # 1. Create order #1 -> advance Chờ xử lý -> Đã xác nhận -> Đang giao -> Đã giao hàng
        r_ord1 = self.client.post(
            "/api/don-hang",
            headers={"Authorization": f"Bearer {token_user}"},
            json={
                "DiaChiNhanHang": "State Machine Test 1",
                "SdtNhanHang": "0901111111",
                "PhuongThucThanhToan": "COD",
                "Items": [{"MaSanPham": 1, "SoLuongMua": 2}],
            },
        )
        self.assertEqual(r_ord1.status_code, 200, r_ord1.text)
        oid1 = r_ord1.json()["MaDonHang"]
        self.assertEqual(self._get_stock(1), stock_start - 2)

        # Chờ xử lý -> Đã giao hàng directly must be 409
        r_skip = self.client.put(
            f"/api/admin/don-hang/{oid1}/trang-thai",
            headers={"Authorization": f"Bearer {token_admin}"},
            json={"TrangThaiDonHang": "Đã giao hàng"},
        )
        self.assertEqual(r_skip.status_code, 409)
        self.assertEqual(self._get_order_status_and_payment(oid1)[0], "Chờ xử lý")

        # Chờ xử lý -> Đã xác nhận
        r_conf = self.client.put(
            f"/api/admin/don-hang/{oid1}/trang-thai",
            headers={"Authorization": f"Bearer {token_admin}"},
            json={"TrangThaiDonHang": "Đã xác nhận"},
        )
        self.assertEqual(r_conf.status_code, 200, r_conf.text)

        # Customer cannot cancel when Đã xác nhận
        r_cust_conf = self.client.put(
            f"/api/don-hang/{oid1}/huy",
            headers={"Authorization": f"Bearer {token_user}"},
        )
        self.assertEqual(r_cust_conf.status_code, 409)

        # Đã xác nhận -> Đang giao
        r_ship = self.client.put(
            f"/api/admin/don-hang/{oid1}/trang-thai",
            headers={"Authorization": f"Bearer {token_admin}"},
            json={"TrangThaiDonHang": "Đang giao"},
        )
        self.assertEqual(r_ship.status_code, 200, r_ship.text)

        # Customer & Admin cannot cancel when Đang giao
        self.assertEqual(
            self.client.put(
                f"/api/don-hang/{oid1}/huy",
                headers={"Authorization": f"Bearer {token_user}"},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"/api/admin/don-hang/{oid1}/trang-thai",
                headers={"Authorization": f"Bearer {token_admin}"},
                json={"TrangThaiDonHang": "Đã hủy"},
            ).status_code,
            409,
        )

        # Đang giao -> Đã giao hàng
        r_deliv = self.client.put(
            f"/api/admin/don-hang/{oid1}/trang-thai",
            headers={"Authorization": f"Bearer {token_admin}"},
            json={"TrangThaiDonHang": "Đã giao hàng"},
        )
        self.assertEqual(r_deliv.status_code, 200, r_deliv.text)
        st1, pay1 = self._get_order_status_and_payment(oid1)
        self.assertEqual(st1, "Đã giao hàng")
        self.assertEqual(pay1, "Đã thanh toán")

        stock_after_delivered = self._get_stock(1)

        # Terminal case A: Đã giao hàng -> Đã hủy (both admin and customer blocked with 409, status & inventory unchanged)
        r_adm_cancel_deliv = self.client.put(
            f"/api/admin/don-hang/{oid1}/trang-thai",
            headers={"Authorization": f"Bearer {token_admin}"},
            json={"TrangThaiDonHang": "Đã hủy"},
        )
        self.assertEqual(r_adm_cancel_deliv.status_code, 409)

        r_cust_cancel_deliv = self.client.put(
            f"/api/don-hang/{oid1}/huy",
            headers={"Authorization": f"Bearer {token_user}"},
        )
        self.assertEqual(r_cust_cancel_deliv.status_code, 409)

        self.assertEqual(self._get_order_status_and_payment(oid1)[0], "Đã giao hàng")
        self.assertEqual(self._get_stock(1), stock_after_delivered)

        # 2. Create order #2 -> cancel it -> verify Đã hủy -> Đã giao hàng blocked with 409
        r_ord2 = self.client.post(
            "/api/don-hang",
            headers={"Authorization": f"Bearer {token_user}"},
            json={
                "DiaChiNhanHang": "State Machine Test 2",
                "SdtNhanHang": "0901111111",
                "PhuongThucThanhToan": "COD",
                "Items": [{"MaSanPham": 1, "SoLuongMua": 3}],
            },
        )
        self.assertEqual(r_ord2.status_code, 200, r_ord2.text)
        oid2 = r_ord2.json()["MaDonHang"]
        self.assertEqual(self._get_stock(1), stock_after_delivered - 3)

        r_cancel2 = self.client.put(
            f"/api/don-hang/{oid2}/huy",
            headers={"Authorization": f"Bearer {token_user}"},
        )
        self.assertEqual(r_cancel2.status_code, 200, r_cancel2.text)
        self.assertEqual(self._get_order_status_and_payment(oid2)[0], "Đã hủy")
        self.assertEqual(self._get_stock(1), stock_after_delivered)

        # Terminal case B: Đã hủy -> Đã giao hàng (and Đã hủy -> Đã hủy) blocked with 409, status & inventory unchanged
        for target_st in ("Đã giao hàng", "Đã hoàn thành", "Đã xác nhận", "Đang giao", "Đã hủy"):
            r_bad = self.client.put(
                f"/api/admin/don-hang/{oid2}/trang-thai",
                headers={"Authorization": f"Bearer {token_admin}"},
                json={"TrangThaiDonHang": target_st},
            )
            self.assertEqual(r_bad.status_code, 409, f"Expected 409 for Đã hủy -> {target_st}, got {r_bad.status_code}")

        self.assertEqual(self._get_order_status_and_payment(oid2)[0], "Đã hủy")
        self.assertEqual(self._get_stock(1), stock_after_delivered)

    def test_concurrent_cancel_does_not_double_restore_inventory_or_voucher(self):
        token_user = self.main.create_access_token(1, "user1", "USER")
        token_admin = self.main.create_access_token(999, "admin", "ADMIN")

        conn = self.main.get_db_connection()
        cur = conn.cursor()
        cur.execute("UPDATE SAN_PHAM SET SOLUONGTONKHO = SOLUONGTONKHO + 20 WHERE MASANPHAM = 1")
        cur.execute("SELECT ISNULL(MAX(MACHUONGTRINHGIAMGIA), 0) + 1 FROM CHUONG_TRINH_GIAM_GIA")
        vid = int(cur.fetchone()[0])
        cur.execute(
            """
            INSERT INTO CHUONG_TRINH_GIAM_GIA (
                MACHUONGTRINHGIAMGIA, TENMAGIAMGIA, TENCHUONGTRINHGIAMGIA,
                LOAIGIAMGIA, GIATRIGIAM, TOIDA, TOITHIEU, SOLUONGPHIEU, SOLUONGDADUNG,
                MOTA, NGAYBATDAU, NGAYKETTHUC
            )
            VALUES (?, ?, N'Test Concurrent Cancel Voucher', 'SoTien', 10000, 10000, 0, 10, 0, N'Test', NULL, NULL)
            """,
            (vid, f"CONCUR_CANCEL_{vid}"),
        )
        conn.commit()
        conn.close()

        stock_before_order = self._get_stock(1)

        r_ord = self.client.post(
            "/api/don-hang",
            headers={"Authorization": f"Bearer {token_user}"},
            json={
                "DiaChiNhanHang": "Concurrent Cancel Test",
                "SdtNhanHang": "0901111111",
                "PhuongThucThanhToan": "COD",
                "MaChuongTrinhGiamGia": vid,
                "Items": [{"MaSanPham": 1, "SoLuongMua": 4}],
            },
        )
        self.assertEqual(r_ord.status_code, 200, r_ord.text)
        oid = r_ord.json()["MaDonHang"]
        self.assertEqual(self._get_stock(1), stock_before_order - 4)

        def _do_cancel(idx: int):
            with TestClient(self.main.app) as c:
                if idx % 2 == 0:
                    return c.put(
                        f"/api/don-hang/{oid}/huy",
                        headers={"Authorization": f"Bearer {token_user}"},
                    )
                return c.put(
                    f"/api/admin/don-hang/{oid}/trang-thai",
                    headers={"Authorization": f"Bearer {token_admin}"},
                    json={"TrangThaiDonHang": "Đã hủy"},
                )

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(_do_cancel, range(6)))

        codes = [r.status_code for r in responses]
        self.assertEqual(codes.count(200), 1, f"Expected exactly 1 cancel to succeed, got {codes}")
        self.assertEqual(codes.count(409), 5, f"Expected 5 concurrent cancels to return 409, got {codes}")

        self.assertEqual(self._get_order_status_and_payment(oid)[0], "Đã hủy")
        self.assertEqual(self._get_stock(1), stock_before_order)

        conn = self.main.get_db_connection()
        used_count = conn.cursor().execute(
            "SELECT SOLUONGDADUNG FROM CHUONG_TRINH_GIAM_GIA WHERE MACHUONGTRINHGIAMGIA = ?",
            (vid,),
        ).fetchone()[0]
        conn.close()
        self.assertEqual(int(used_count), 0)


if __name__ == "__main__":
    unittest.main()
