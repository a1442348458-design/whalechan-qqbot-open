import hashlib
import struct
import unittest
from unittest.mock import Mock, call

import qrcode

from qq_relogin import (
    LoginError,
    NapCat,
    SnowLuma,
    decode_xwd,
    is_qq_login_url,
    login_window,
    ssh_target,
)

TEST_QR = "https://txz.qq.com/p?k=synthetic-test-data"
LOGIN_TREE = '    0x600003 "QQ": ("qq" "QQ") 320x460+0+0 +800+300'


def xwd_fixture(image):
    width, height = image.size
    fields = (
        103,
        7,
        2,
        24,
        width,
        height,
        0,
        0,
        32,
        0,
        32,
        32,
        width * 4,
        4,
        0xFF0000,
        0xFF00,
        0xFF,
        8,
        256,
        1,
        width,
        height,
        0,
        0,
        0,
    )
    return (
        struct.pack("!25I", *fields)
        + b"QQ\0"
        + bytes(12)
        + image.tobytes("raw", "BGRX")
    )


class LoginTests(unittest.TestCase):
    def test_accepts_only_qq_login_links(self):
        self.assertTrue(is_qq_login_url(TEST_QR))
        for value in (
            "https://qm.qq.com/q/test",
            "https://txz.qq.com.evil.test/p?k=x",
            "https://txz.qq.com/p?k=",
            "https://user@txz.qq.com/p?k=x",
            "https://txz.qq.com/p?k=x#fragment",
            None,
        ):
            self.assertFalse(is_qq_login_url(value))

    def test_window_selection_ignores_chat_and_ambiguous_windows(self):
        chat = '    0x600016 "QQ": ("qq" "QQ") 960x640+0+0 +480+210'
        self.assertIsNone(login_window(chat))
        self.assertEqual(login_window(f"{LOGIN_TREE}\n{chat}"), "0x600003")
        self.assertIsNone(
            login_window(f"{LOGIN_TREE}\n{LOGIN_TREE.replace('600003', '600004')}")
        )

    def test_ssh_only_infers_single_existing_pin(self):
        self.assertEqual(
            ssh_target({"[host.test]:2222": {}}, None, None), ("host.test", 2222)
        )
        with self.assertRaises(LoginError):
            ssh_target({"first.test": {}, "second.test": {}}, None, None)

    def test_napcat_reads_qr_via_webui(self):
        provider = NapCat("http://127.0.0.1:6099", Mock(return_value="test-only"))
        provider.api = Mock(
            side_effect=[
                {"Credential": "test-only"},
                {"isLogin": False},
                {"qrcode": TEST_QR},
            ]
        )
        self.assertEqual(provider.fetch(), TEST_QR)
        self.assertEqual(
            provider.api.call_args_list,
            [
                call(
                    "auth/login",
                    {"hash": hashlib.sha256(b"test-only.napcat").hexdigest()},
                ),
                call("QQLogin/CheckLoginStatus"),
                call("QQLogin/GetQQLoginQrcode"),
            ],
        )

    def test_napcat_online_does_not_request_qr_or_logout(self):
        provider = NapCat("http://127.0.0.1:6099", Mock())
        provider.credential = "test-only"
        provider.api = Mock(return_value={"isLogin": True, "qrcodeurl": TEST_QR})
        with self.assertRaisesRegex(LoginError, "已在线"):
            provider.fetch()
        provider.api.assert_called_once_with("QQLogin/CheckLoginStatus")

    def test_snowluma_only_returns_qr_from_login_window(self):
        try:
            import zxingcpp  # noqa: F401
        except ImportError:
            self.skipTest("Optional QR decoder is not installed")
        from PIL import Image

        qr = qrcode.make(TEST_QR, box_size=5)
        frame = Image.new("RGB", (320, 460), "white")
        frame.paste(qr.get_image(), (60, 100))
        provider = SnowLuma("http://127.0.0.1:16081", None)
        provider.read_remote = Mock(
            side_effect=[LOGIN_TREE.encode(), xwd_fixture(frame)]
        )
        self.assertEqual(provider.fetch(), TEST_QR)
        self.assertIn("xwd -silent -id 0x600003", provider.read_remote.call_args[0][0])

    def test_truncated_window_image_is_rejected(self):
        from PIL import Image

        raw = xwd_fixture(Image.new("RGB", (320, 460), "white"))
        with self.assertRaisesRegex(LoginError, "格式不匹配"):
            decode_xwd(raw[:-1])
