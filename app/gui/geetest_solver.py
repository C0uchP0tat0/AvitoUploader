"""Geetest v4 slider solver for Avito (zendriver), adapted for Turistore GUI."""
from __future__ import annotations

import asyncio
import base64
import logging
import re

import cv2
import numpy as np
import zendriver as zd
from captcha_recognizer.slider import Slider

logger = logging.getLogger(__name__)
_slider_solver = Slider()


def _human_error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


class GeetestCaptchaSolver:
    """Solve Geetest v4 puzzle captcha on the current page."""

    @staticmethod
    async def solve_captcha(page: zd.Tab) -> bool:
        image_container_selector = "div[class^='geetest_bg']"
        slice_selector = 'div[class^="geetest_slice"]'
        slider_selector = 'div[class^="geetest_btn"]'
        target_size = {"width": 518, "height": 384}
        move_interval = 0.02
        max_iterations = 500

        try:
            print("Капча: жду окно…")
            iframe = await page.query_selector('iframe[src^="https://newassets.hcaptcha.com"]')
            if not iframe:
                # Sometimes Geetest is rendered without hcaptcha iframe wrapper.
                image_container = await page.query_selector(image_container_selector)
                if not image_container:
                    raise RuntimeError("Geetest iframe/container not found")

            print("Капча: жду элементы слайдера…")
            image_container = await page.query_selector(image_container_selector)
            slice_element = await page.query_selector(slice_selector)
            slider_btn = await page.query_selector(slider_selector)
            if not all([image_container, slice_element, slider_btn]):
                raise RuntimeError("Captcha elements not found")

            image_pos = await image_container.get_position()
            slice_pos = await slice_element.get_position()
            slider_pos = await slider_btn.get_position()
            if not all([image_pos, slice_pos, slider_pos]):
                raise RuntimeError("Could not get element positions")

            bg_style = (image_container.attrs or {}).get("style") or ""
            if not bg_style and not re.search(r"url\(", bg_style or ""):
                # Still try screenshot of container.
                pass
            screenshot_b64 = await image_container.screenshot_b64()
            screenshot_bytes = base64.b64decode(screenshot_b64)
            nparr = np.frombuffer(screenshot_bytes, np.uint8)
            img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
            if img is None:
                raise RuntimeError("Failed to decode captcha screenshot")
            img_resized = cv2.resize(img, (target_size["width"], target_size["height"]))

            print("Капча: распознаю пазл…")
            box, confidence = _slider_solver.identify(img_resized, show=False)
            if box is None:
                raise RuntimeError("Failed to solve captcha: box is None")
            print(f"Капча: пазл найден (уверенность {confidence:.0%})")

            scale = image_pos.width / target_size["width"]
            target_slider_left_x = image_pos.x + (box[0] * scale) - 15
            current_slider = await slider_btn.get_position()
            start_x = current_slider.x + current_slider.width / 2
            slider_center_y = current_slider.y + current_slider.height / 2
            distance_to_move = target_slider_left_x - current_slider.x
            target_offset = target_slider_left_x - image_pos.x
            if distance_to_move < 0:
                distance_to_move = abs(distance_to_move)

            print("Капча: двигаю слайдер…")
            await page.send(
                zd.cdp.input_.dispatch_mouse_event(
                    "mousePressed",
                    x=start_x,
                    y=slider_center_y,
                    button=zd.cdp.input_.MouseButton("left"),
                )
            )
            await asyncio.sleep(0.1)

            current_x = start_x
            remaining_distance = abs(distance_to_move)
            direction = 1 if distance_to_move > 0 else -1
            iterations = 0
            while iterations < max_iterations and remaining_distance > 0.5:
                iterations += 1
                if remaining_distance > 50:
                    step = 10
                elif remaining_distance > 20:
                    step = 5
                elif remaining_distance > 10:
                    step = 3
                elif remaining_distance > 5:
                    step = 2
                elif remaining_distance > 2:
                    step = 1
                else:
                    step = remaining_distance
                move_step = min(step, remaining_distance)
                current_x += move_step * direction
                remaining_distance -= move_step
                await page.send(
                    zd.cdp.input_.dispatch_mouse_event(
                        "mouseMoved",
                        x=current_x,
                        y=slider_center_y,
                        buttons=1,
                    )
                )
                await asyncio.sleep(move_interval)
                if iterations % 10 == 0:
                    current_slice = await page.query_selector(slice_selector)
                    if current_slice:
                        current_slice_pos = await current_slice.get_position()
                        if current_slice_pos:
                            current_offset = current_slice_pos.x - image_pos.x
                            remaining_distance = target_offset - current_offset
                            direction = 1 if remaining_distance > 0 else -1
                            remaining_distance = abs(remaining_distance)

            await page.send(
                zd.cdp.input_.dispatch_mouse_event(
                    "mouseReleased",
                    x=current_x,
                    y=slider_center_y,
                    button=zd.cdp.input_.MouseButton("left"),
                )
            )
            await asyncio.sleep(1.5)

            deadline = asyncio.get_running_loop().time() + 25.0
            while asyncio.get_running_loop().time() < deadline:
                panel = await page.query_selector(".geetest_panel, .geetest_popup")
                success_tip = await page.query_selector(
                    ".geetest_success_radar_tip, .geetest_result_tip, "
                    ".geetest_panel_success, .geetest_success"
                )
                if success_tip or panel is None:
                    return True
                title_element = await page.query_selector(".geetest_title .geetest_text_tips")
                if title_element:
                    title_text = ((title_element.text or "")).lower()
                    if "успешно" in title_text or "success" in title_text:
                        return True
                    if "ошибка" in title_text or "error" in title_text or "fail" in title_text:
                        print("Капча: не принята, будет повтор")
                        return False
                await asyncio.sleep(0.7)
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"Капча: не удалось решить — {_human_error(exc)}")
            logger.debug("Captcha solve failed", exc_info=True)
            return False
