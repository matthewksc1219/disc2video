#!/usr/bin/env python3
"""Unit tests: python3 -m unittest test_dvd2video -v"""
import json
import unittest

import dvd2video as d


def sample_title():
    return d.TitleInfo(
        index=1, duration=5400, width=720, height=576, fps=25.0, interlaced=True,
        chapters=12,
        audio=[d.Track(1, "audio", "Cantonese", "Cantonese AC3", "ac3", 6, stream_index=1),
               d.Track(2, "audio", "Mandarin", "Mandarin AC3", "ac3", 2, stream_index=2)],
        subtitles=[d.Track(1, "subtitle", "Chinese", "繁體中文", "dvd_subtitle", stream_index=3),
                   d.Track(2, "subtitle", "English", "English", "dvd_subtitle", stream_index=4)],
    )


class TestScanParsing(unittest.TestCase):
    def test_handbrake_json_with_log_noise(self):
        payload = {"TitleList": [{
            "Index": 1, "Duration": {"Hours": 1, "Minutes": 30, "Seconds": 0, "Ticks": 0},
            "Geometry": {"Width": 720, "Height": 480},
            "FrameRate": {"Num": 30000, "Den": 1001}, "Interlaced": True,
            "ChapterList": [{}, {}, {}],
            "AudioList": [{"Description": "English AC3", "Language": "English",
                           "CodecName": "AC3", "ChannelCount": 6}],
            "SubtitleList": [{"Name": "繁體中文", "Language": "Chinese", "Format": "VobSub"}],
        }]}
        text = "HandBrake log noise\nJSON Title Set: " + json.dumps(payload) + "\nmore noise"
        titles = d.parse_handbrake_scan(text)
        self.assertEqual(len(titles), 1)
        self.assertEqual(titles[0].duration, 5400)
        self.assertAlmostEqual(titles[0].fps, 29.97, places=2)
        self.assertEqual(titles[0].audio[0].channels, 6)
        self.assertEqual(titles[0].subtitles[0].number, 1)

    def test_parse_numbers(self):
        self.assertEqual(d.parse_numbers("1,3", [1, 2, 3]), [1, 3])
        self.assertEqual(d.parse_numbers("all", [1, 2]), [1, 2])
        self.assertEqual(d.parse_numbers("none", [1]), [])
        self.assertEqual(d.parse_numbers("", [1]), [])


class TestHandBrakeCmd(unittest.TestCase):
    def test_bob_mp4_burn_two_audio(self):
        opts = d.ConvertOptions(source="/Volumes/DVD", output="out.mp4", fmt="mp4",
                                smooth="bob", audio_numbers=[1, 2],
                                subtitle_numbers=[1], subtitle_mode="burn")
        cmd = d.build_handbrake_cmd(opts, sample_title(), "HandBrakeCLI", "out.mp4")
        joined = " ".join(cmd)
        self.assertIn("--deinterlace=bob", joined)
        self.assertIn("--vfr", joined)
        self.assertNotIn("--rate", joined)          # never force a foreign fps
        self.assertIn("-a 1,2", joined)
        self.assertIn("--subtitle-burned=1", joined)
        self.assertIn("--optimize", joined)

    def test_cfr_uses_source_fps(self):
        opts = d.ConvertOptions(source="x", fmt="mkv", smooth="cfr",
                                audio_numbers=[1], subtitle_numbers=[1, 2],
                                subtitle_mode="soft", audio_mode="copy")
        cmd = d.build_handbrake_cmd(opts, sample_title(), "HandBrakeCLI", "out.mkv")
        joined = " ".join(cmd)
        self.assertIn("--cfr", joined)
        self.assertIn("--rate 25", joined)
        self.assertIn("-s 1,2", joined)
        self.assertIn("--subtitle-default=1", joined)
        self.assertIn("--audio-copy-mask", joined)


class TestFFmpegCmd(unittest.TestCase):
    def test_mkv_soft_subs_copy_audio(self):
        opts = d.ConvertOptions(source="VIDEO_TS", fmt="mkv", smooth="source",
                                audio_numbers=[1, 2], subtitle_numbers=[1, 2],
                                subtitle_mode="soft", audio_mode="copy")
        cmd = d.build_ffmpeg_cmd(opts, sample_title(), "ffmpeg", "out.mkv")
        joined = " ".join(cmd)
        self.assertIn("-f dvdvideo -title 1", joined)
        self.assertIn("-map 0:3", joined)
        self.assertIn("-c:s copy", joined)
        self.assertIn("bwdif=mode=send_frame", joined)
        self.assertIn("-fps_mode vfr", joined)

    def test_mp4_burn_bitmap_subtitle_overlay(self):
        opts = d.ConvertOptions(source="VIDEO_TS", fmt="mp4", smooth="bob",
                                audio_numbers=[1], subtitle_numbers=[1],
                                subtitle_mode="burn")
        cmd = d.build_ffmpeg_cmd(opts, sample_title(), "ffmpeg", "out.mp4")
        joined = " ".join(cmd)
        self.assertIn("overlay", joined)
        self.assertIn("bwdif=mode=send_field", joined)   # 25i -> 50p
        self.assertIn("+faststart", joined)

    def test_mp4_soft_bitmap_rejected(self):
        opts = d.ConvertOptions(source="VIDEO_TS", fmt="mp4", audio_numbers=[1],
                                subtitle_numbers=[1], subtitle_mode="soft")
        with self.assertRaises(ValueError):
            d.build_ffmpeg_cmd(opts, sample_title(), "ffmpeg", "out.mp4")

    def test_audio_only_mp3_and_flac(self):
        for fmt, codec in (("mp3", "libmp3lame"), ("flac", "flac"), ("m4a", "aac")):
            opts = d.ConvertOptions(source="VIDEO_TS", fmt=fmt, audio_numbers=[2],
                                    subtitle_mode="none")
            cmd = d.build_ffmpeg_cmd(opts, sample_title(), "ffmpeg", f"out.{fmt}",
                                     audio_only_track=2)
            joined = " ".join(cmd)
            self.assertIn("-map 0:2", joined)
            self.assertIn("-vn", joined)
            self.assertIn(codec, joined)

    def test_lossless_remux(self):
        opts = d.ConvertOptions(source="VIDEO_TS", fmt="mkv", lossless_remux=True,
                                audio_numbers=[1, 2], subtitle_numbers=[1],
                                subtitle_mode="soft")
        cmd = d.build_ffmpeg_cmd(opts, sample_title(), "ffmpeg", "out.mkv")
        self.assertIn("-c copy", " ".join(cmd))


class TestValidationAndEstimate(unittest.TestCase):
    def test_mp4_soft_vobsub_warning(self):
        opts = d.ConvertOptions(source="x", fmt="mp4", subtitle_numbers=[1],
                                subtitle_mode="soft")
        warnings = d.validate(opts, sample_title())
        self.assertTrue(any("VobSub" in w for w in warnings))

    def test_audio_estimate_scales_with_tracks(self):
        one = d.ConvertOptions(source="x", fmt="mp3", audio_numbers=[1])
        two = d.ConvertOptions(source="x", fmt="mp3", audio_numbers=[1, 2])
        self.assertAlmostEqual(d.estimate_size_mb(two, sample_title()),
                               2 * d.estimate_size_mb(one, sample_title()))

    def test_i18n_all_languages_present(self):
        for key, entry in d.STRINGS.items():
            for lang in d.LANGS:
                self.assertIn(lang, entry, f"{key} missing {lang}")
                self.assertTrue(entry[lang])


if __name__ == "__main__":
    unittest.main()


class TestV11Solutions(unittest.TestCase):
    def test_diagnosis(self):
        self.assertEqual(d.classify_read_error("libdvdread: CSS key failed"), "protected")
        self.assertEqual(d.classify_read_error("Input/output error"), "damaged")
        self.assertIn("解密", d.diagnose("CSS encrypted", "zh_hant"))

    def test_recommended_title_not_just_longest_menu(self):
        menu = d.TitleInfo(index=1, duration=120, chapters=1)
        feature = d.TitleInfo(index=2, duration=5400, chapters=16,
                              audio=[d.Track(1, "audio")], subtitles=[d.Track(1, "subtitle")])
        trailer = d.TitleInfo(index=3, duration=6000, chapters=1)
        # feature beats a longer single-chapter extra on chapters/tracks
        self.assertEqual(d.recommended_title([menu, feature]).index, 2)
        self.assertTrue(d.title_advice([menu, feature], "en"))

    def test_duplicate_detection(self):
        a = d.TitleInfo(index=1, duration=5400, chapters=12)
        b = d.TitleInfo(index=2, duration=5401, chapters=12)
        self.assertEqual(len(d.duplicate_groups([a, b])), 1)

    def test_build_srt_merges(self):
        srt = d.build_srt([(1.0, 2.0, "你好"), (2.2, 3.5, "你好"),
                           (4.0, 5.0, "世界"), (6.0, 7.0, "")])
        self.assertIn("00:00:01,000 --> 00:00:03,500", srt)
        self.assertEqual(srt.count("你好"), 1)
        self.assertIn("世界", srt)

    def test_plan_jobs_audio_per_file(self):
        opts = d.ConvertOptions(source="x", output="movie.mp4", fmt="mp4",
                                audio_numbers=[1, 2], audio_per_file=True)
        jobs = d.plan_jobs(opts)
        self.assertEqual([str(p) for p, _ in jobs],
                         ["movie_audio1.mp4", "movie_audio2.mp4"])
        self.assertEqual([n for _, n in jobs], [1, 2])

    def test_burn_crop_protection_warning(self):
        opts = d.ConvertOptions(source="x", fmt="mp4", subtitle_numbers=[1],
                                subtitle_mode="burn", auto_crop=True)
        self.assertTrue(any("Auto-crop will be disabled" in w
                            for w in d.validate(opts, sample_title())))

    def test_multi_audio_mp4_warning(self):
        opts = d.ConvertOptions(source="x", fmt="mp4", audio_numbers=[1, 2])
        self.assertTrue(any("first MP4 audio track" in w
                            for w in d.validate(opts, sample_title())))
