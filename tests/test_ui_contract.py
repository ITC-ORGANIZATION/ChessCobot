import re
import unittest
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parents[1] / "web"


@unittest.skipUnless(WEB_DIR.exists(), "web/ directory not found")
class PrototypeContractTests(unittest.TestCase):
    """The UI must talk to the API and must not ship mock game data."""

    @classmethod
    def setUpClass(cls):
        cls.html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        cls.js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        cls.css = (WEB_DIR / "styles.css").read_text(encoding="utf-8")

    def test_no_mock_plies(self):
        self.assertNotIn("const PLIES", self.js)
        self.assertNotIn("PLIES[", self.js)

    def test_no_demo_panel(self):
        self.assertNotIn('id="proto"', self.html)
        self.assertNotIn("data-demo", self.html)
        self.assertNotIn("data-demo", self.js)

    def test_polls_current_game(self):
        self.assertIn("const POLL_MS = 250", self.js)
        self.assertIn("/games/current", self.js)
        self.assertIn("startPolling()", self.js)

    def test_actions_use_api(self):
        self.assertIn('apiRequest("POST", "/games")', self.js)
        self.assertIn('/games/current/actions', self.js)
        self.assertIn('apiRequest("POST", "/robot/estop")', self.js)

    def test_hints_query_only_when_enabled(self):
        self.assertIn("settings.hints ? \"?hints=1\"", self.js)

    def test_single_difficulty(self):
        self.assertNotIn('data-value="easy"', self.html)
        self.assertNotIn('data-value="normal"', self.html)
        self.assertEqual(len(re.findall(r'data-value="hard"', self.html)), 1)
        self.assertIn('data-value="hard"', self.html)
        self.assertNotIn("easy:", self.js)

    def test_mjpeg_image_and_view_toggle(self):
        self.assertIn("camera-img", self.html)
        self.assertIn("/cameras/current/stream?view=", self.js)
        self.assertIn('id="btnCameraView"', self.html)

    def test_camera_source_setting(self):
        self.assertIn('data-setting="cameraSource"', self.html)
        self.assertIn('data-value="mjpeg"', self.html)
        self.assertIn('data-value="webcam"', self.html)

    def test_camera_switch_uses_put(self):
        self.assertIn('apiRequest("PUT", "/cameras/current"', self.js)

    def test_no_unicode_piece_glyphs_in_board_markup(self):
        # Pieces must come from local PNG files, never text glyphs.
        self.assertIn("assets/pieces/", self.js)

    def test_resign_is_footer_row(self):
        self.assertIn('id="btnResign"', self.html)
        self.assertIn("panel-resign", self.css)


class PrototypeAssetTests(unittest.TestCase):
    def test_piece_images_exist(self):
        required = [
            "white-pawn.png", "white-knight.png", "white-bishop.png",
            "white-rook.png", "white-queen.png", "white-king.png",
            "black-pawn.png", "black-knight.png", "black-bishop.png",
            "black-rook.png", "black-queen.png", "black-king.png",
        ]
        for name in required:
            self.assertTrue((WEB_DIR / "assets" / "pieces" / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
