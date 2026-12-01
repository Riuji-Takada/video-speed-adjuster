import unittest
from pathlib import Path
from unittest import mock

from video_speed_adjuster import SUPPORTED_SPEEDS, build_ffmpeg_command, make_output_path


class VideoSpeedAdjusterTests(unittest.TestCase):
    def test_supported_speeds_include_natural_low_speed_options(self) -> None:
        self.assertEqual(
            SUPPORTED_SPEEDS,
            (1.1, 1.15, 1.2, 1.25, 1.5, 1.75, 2.0),
        )

    def test_output_name_contains_speed(self) -> None:
        with mock.patch("pathlib.Path.exists", return_value=False):
            result = make_output_path(Path("sample.mov"), Path("output"), 1.25)
            self.assertEqual(result.name, "sample_1.25x.mp4")

    def test_output_name_does_not_overwrite_existing_file(self) -> None:
        def exists(path: Path) -> bool:
            return path.name == "sample_2x.mp4"

        with mock.patch("pathlib.Path.exists", autospec=True, side_effect=exists):
            output_dir = Path("output")
            result = make_output_path(Path("sample.mp4"), output_dir, 2.0)
            self.assertEqual(result.name, "sample_2x_2.mp4")

    def test_command_changes_video_and_audio_speed(self) -> None:
        command = build_ffmpeg_command(
            "ffmpeg", Path("input.mp4"), Path("output.part"), 1.75, True
        )
        self.assertIn("scale=trunc(iw/2)*2:trunc(ih/2)*2,setpts=PTS/1.75", command)
        self.assertIn("atempo=1.75", command)
        self.assertIn("libx264", command)
        self.assertIn("aac", command)

    def test_command_omits_audio_options_for_silent_video(self) -> None:
        command = build_ffmpeg_command(
            "ffmpeg", Path("input.mp4"), Path("output.part"), 1.5, False
        )
        self.assertNotIn("-filter:a", command)
        self.assertNotIn("-c:a", command)


if __name__ == "__main__":
    unittest.main()
