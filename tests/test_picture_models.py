"""Image model selection, edits and legacy history compatibility."""

import io
from aiohttp import FormData
from PIL import Image
from api_support import APIAppTestCase


def picture_form(model, count=0, **fields):
    form = FormData()
    for key, value in dict(
        kind="image", image_model=model, prompt="Add a red scarf", **fields
    ).items():
        form.add_field(key, str(value))
    for i in range(count):
        out = io.BytesIO()
        Image.new("RGB", (48, 64)).save(out, format="PNG")
        form.add_field(
            "ref_image",
            out.getvalue(),
            filename=f"ref-{i}.png",
            content_type="image/png",
        )
    return form


class PictureModelTests(APIAppTestCase):
    async def test_fast_models_generate_and_edit(self):
        for model, steps in [("flux-klein-4b", 4), ("qwen-image-21-turbo", 8)]:
            for count in (0, 2):
                response = await self.client.post(
                    "/api/jobs", data=picture_form(model, count)
                )
                job = await self.ok_data(response)
                self.assertEqual(job["mode"], "i2i" if count else "t2i")
                self.assertEqual(job["image_model"], model)
                self.assertEqual(job["models"]["steps"], steps)
                self.assertEqual(len(job["refs"]), count)
                for name in job["refs"]:
                    self.assertTrue((self.settings.uploads / name).is_file())
                if count:
                    self.assertAlmostEqual(
                        job["width"] / job["height"], 0.75, delta=0.025
                    )
        self.assertEqual(self.store.count(), 4)

    async def test_invalid_edit_rejected_before_upload_saved(self):
        for form in [
            picture_form("moss", 1),
            picture_form("missing"),
            picture_form("flux-klein-4b", 5),
            picture_form("qwen-image-21-turbo", 1, aspect_ratio="16:9"),
            picture_form("ming-image-02-design", 1, aspect_ratio="16:9"),
            picture_form("ming-image-02-design", 9),
            picture_form("flux-klein-4b", aspect_ratio="image"),
        ]:
            response = await self.client.post("/api/jobs", data=form)
            await self.fail_body(response)
        self.assertEqual(self.store.count(), 0)
        self.assertEqual(list(self.settings.uploads.iterdir()), [])
        self.assertTrue(self.worker.queue.empty())

    async def test_ming_presets_generation_and_oriented_edit(self):
        model = "ming-image-02-design"
        response = await self.client.get("/api/presets")
        choice = next(p for p in (await self.ok_data(response))["image"]["choices"] if p["id"] == model)
        self.assertEqual((choice["max_refs"], choice["edit_follows_input"]), (8, True))
        self.assertEqual((choice["models"]["sampler"], choice["edit_sampler"]), ("euler", "lcm"))
        response = await self.client.post("/api/jobs", data=picture_form(model, aspect_ratio="9:16"))
        job = await self.ok_data(response)
        self.assertEqual((job["mode"], job["width"], job["height"]), ("t2i", *choice["sizes"]["9:16"]))
        self.assertEqual((job["models"]["sampler"], job["models"]["steps"]), ("euler", 12))

        jpeg = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (64, 48)).save(jpeg, format="JPEG", exif=exif)
        form = picture_form(model, 7)
        form.add_field("image", jpeg.getvalue(), filename="rotated.jpg", content_type="image/jpeg")
        response = await self.client.post("/api/jobs", data=form)
        job = await self.ok_data(response)
        self.assertEqual((job["mode"], len(job["refs"])), ("i2i", 8))
        self.assertEqual((job["width"], job["height"]), tuple(choice["sizes"]["3:4"]))
        self.assertEqual((job["models"]["sampler"], job["models"]["steps"]), ("lcm", 12))

    async def test_model_history_filters_old_moss_and_edits(self):
        self.store.create(mode="t2i", prompt="legacy", refs=[])
        self.store.create(mode="t2i", image_model="moss", prompt="moss", refs=[])
        self.store.create(
            mode="i2i", image_model="flux-klein-4b", prompt="edit", refs=[]
        )
        self.store.create(
            mode="t2i", image_model="qwen-image-21-turbo", prompt="qwen", refs=[]
        )
        for model, count in [
            ("moss", 2),
            ("flux-klein-4b", 1),
            ("qwen-image-21-turbo", 1),
        ]:
            response = await self.client.get(
                "/api/jobs", params={"kind": "image", "image_model": model, "limit": 1}
            )
            data = await self.ok_data(response)
            self.assertEqual(response.headers["X-Total-Count"], str(count))
            self.assertTrue(
                all(j["image_model"] == model for j in data["list"])
            )
        for query in ["kind=image&image_model=missing", "kind=video&image_model=moss"]:
            response = await self.client.get("/api/jobs?" + query)
            await self.fail_body(response)
