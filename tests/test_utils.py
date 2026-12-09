import io
import unittest

from PIL import Image, PngImagePlugin, features

from app.core.utils import scrub_output, strip_metadata


class StripMetadataTests(unittest.TestCase):
    def test_png_exif_prompts_and_profiles_are_removed(self):
        source = io.BytesIO()
        image = Image.new("RGB", (4, 4), "orange")
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("prompt", "private prompt")
        exif = image.getexif()
        exif[270] = "private description"
        image.save(source, "PNG", pnginfo=metadata, exif=exif, icc_profile=b"private profile")
        cleaned, _ = strip_metadata(source.getvalue())
        with Image.open(io.BytesIO(cleaned)) as result:
            self.assertFalse(result.info)
            self.assertFalse(result.getexif())
            self.assertEqual(result.tobytes(), image.tobytes())

    def test_animation_frames_and_timing_survive_metadata_removal(self):
        red = Image.new("RGB", (4, 4), "red")
        blue = Image.new("RGB", (4, 4), "blue")
        pnginfo = PngImagePlugin.PngInfo()
        pnginfo.add_text("prompt", "private prompt")
        fixtures = [("PNG", {"pnginfo": pnginfo}), ("GIF", {"comment": b"private comment"})]
        if features.check("webp"):
            fixtures.append(("WEBP", {"xmp": b"private xmp", "icc_profile": b"private profile", "lossless": True}))
        for output_format, metadata in fixtures:
            with self.subTest(output_format=output_format):
                source = io.BytesIO()
                red.save(source, output_format, save_all=True, append_images=[blue], duration=[100, 200], loop=2, **metadata)
                original = source.getvalue()
                self.assertIn(b"private", original)
                clean, _ = strip_metadata(original)
                self.assertNotIn(b"private", clean)
                with Image.open(io.BytesIO(original)) as before, Image.open(io.BytesIO(clean)) as after:
                    self.assertEqual(after.n_frames, 2)
                    self.assertEqual(after.info["loop"], 2)
                    for index in range(2):
                        before.seek(index)
                        after.seek(index)
                        self.assertEqual(after.convert("RGB").tobytes(), before.convert("RGB").tobytes())
                        self.assertEqual(after.info["duration"], before.info["duration"])

    def test_png_transparency_is_preserved(self):
        source = io.BytesIO()
        Image.new("RGBA", (4, 4), (255, 0, 0, 64)).save(source, format="PNG", pnginfo=None)

        cleaned, media_type = strip_metadata(source.getvalue())

        self.assertEqual(media_type, "image/png")
        with Image.open(io.BytesIO(cleaned)) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.getpixel((0, 0))[3], 64)

    def test_jpeg_remains_jpeg(self):
        source = io.BytesIO()
        Image.new("RGB", (4, 4), (20, 40, 60)).save(source, format="JPEG")

        cleaned, media_type = strip_metadata(source.getvalue())

        self.assertEqual(media_type, "image/jpeg")
        with Image.open(io.BytesIO(cleaned)) as image:
            self.assertEqual(image.format, "JPEG")

    def test_malformed_mp4_raises_value_error_not_provider_error(self):
        with self.assertRaises(ValueError):
            scrub_output(b"\x00\x00\x00\x01ftyp1234", "clip.mp4", "video/mp4")

    def test_deeply_nested_mp4_boxes_raise_value_error(self):
        box = b"\x00\x00\x00\x08free"
        for _ in range(20):
            box = (len(box) + 8).to_bytes(4, "big") + b"moov" + box
        with self.assertRaises(ValueError):
            scrub_output(box, "clip.mp4", "video/mp4")


if __name__ == "__main__":
    unittest.main()
