"""Gerador de vídeos 9:16 (1080x1920, 30 fps) e cards PNG para concursos Hotmart.

Stack 100% gratuita: Pillow + OpenCV + edge-tts (WordBoundary) + FFmpeg.
- Paletas dinâmicas por área de concurso.
- 3 atos estilo CapCut:
  1) Capa (frame 0): arte do curso + selo de status do edital + preço/parcela (ou garantia).
  2) Corpo animado (`ease_pop_in`), barra de progresso no topo (`y=48`) e legendas
     sincronizadas via `WordBoundary` na zona segura (`y=1080..1455`, margens `110px`).
  3) Faixa final: `"Nº {n} NA VITRINE!"` + `"TOQUE NO LINK DO PERFIL"` + domínio da vitrine.
- Proteção de áudio: `tpad` + `apad` no FFmpeg para nunca cortar o final da narração.
"""

from __future__ import annotations

import asyncio
import io
import json
import math
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

from config import OUTPUT_DIR, get_site_url
from copywriter import build_social_caption, build_tiktok_caption, validate_tiktok_caption
from scraper import strip_accents
from voice_script import build_tiktok_voice_script, build_voice_script

WIDTH = 1080
HEIGHT = 1920
FPS = 30

# Zona segura de legendas (evita sobrepor ícones do Shorts/Reels/TikTok)
SAFE_X_MARGIN = 110
SAFE_Y_TOP = 1080
SAFE_Y_BOTTOM = 1455
PROGRESS_BAR_Y = 48

# Paletas por área: (bg_top, bg_bottom, accent, badge_bg, badge_text)
AREA_PALETTES: dict[str, tuple[tuple[int, int, int], ...]] = {
    "policial": ((11, 30, 61), (6, 15, 34), (212, 175, 55), (212, 175, 55), (15, 23, 42)),
    "bancaria": ((13, 43, 107), (7, 22, 58), (250, 204, 21), (250, 204, 21), (15, 23, 42)),
    "tribunais": ((76, 5, 25), (36, 4, 15), (234, 179, 8), (234, 179, 8), (24, 10, 14)),
    "fiscal & controle": ((5, 46, 22), (3, 24, 13), (16, 185, 129), (16, 185, 129), (5, 30, 16)),
    "saude": ((8, 51, 68), (5, 25, 38), (6, 182, 212), (6, 182, 212), (8, 30, 42)),
    "educacao": ((15, 23, 42), (8, 12, 24), (245, 158, 11), (245, 158, 11), (15, 23, 42)),
    "administrativa": ((15, 23, 42), (9, 15, 30), (34, 197, 94), (34, 197, 94), (5, 30, 16)),
    "militar": ((20, 34, 24), (10, 18, 12), (245, 158, 11), (245, 158, 11), (15, 23, 42)),
    "assinaturas & base": ((15, 23, 42), (9, 15, 30), (56, 189, 248), (56, 189, 248), (8, 25, 42)),
}
DEFAULT_PALETTE = ((15, 23, 42), (9, 15, 30), (34, 197, 94), (245, 158, 11), (15, 23, 42))


def get_palette(area: str) -> tuple[tuple[int, int, int], ...]:
    key = strip_accents(area).lower()
    return AREA_PALETTES.get(key, DEFAULT_PALETTE)


def ease_pop_in(t: float) -> float:
    """Curva ease-out-back estilo CapCut para entrada com pop suave (t em [0, 1])."""
    t = max(0.0, min(1.0, t))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


def _find_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _get_ffmpeg_exe() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError("FFmpeg não encontrado no PATH nem via imageio-ffmpeg.") from exc


def _make_gradient_bg(top_rgb: tuple[int, int, int], bot_rgb: tuple[int, int, int]) -> Image.Image:
    y = np.linspace(0.0, 1.0, HEIGHT, dtype=np.float32)[:, None]
    top = np.array(top_rgb, dtype=np.float32)
    bot = np.array(bot_rgb, dtype=np.float32)
    grad = (top * (1.0 - y) + bot * y).astype(np.uint8)
    arr = np.broadcast_to(grad[:, None, :], (HEIGHT, WIDTH, 3)).copy()
    return Image.fromarray(arr, mode="RGB")


def _load_course_image(image_url: str, target_size: tuple[int, int]) -> Image.Image | None:
    if not image_url:
        return None
    try:
        resp = requests.get(image_url, timeout=10)
        resp.raise_for_status()
        img = Image.open(io.BytesIO(resp.content)).convert("RGB")
        # Cover crop
        tw, th = target_size
        scale = max(tw / img.width, th / img.height)
        resized = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
        left = (resized.width - tw) // 2
        top = (resized.height - th) // 2
        return resized.crop((left, top, left + tw, top + th))
    except Exception:
        return None


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        bbox = draw.textbbox((0, 0), trial, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _fit_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    *,
    max_height: int,
    max_size: int,
    min_size: int = 24,
) -> tuple[Any, list[str], int]:
    """Reduz a fonte até o texto inteiro caber na área (nunca corta frase no meio)."""
    for size in range(max_size, min_size - 1, -2):
        font = _find_font(size, bold=True)
        lines = _wrap_text(draw, text, font, max_width)
        line_h = round(size * 1.4)
        if len(lines) * line_h <= max_height:
            break
    return font, lines, line_h


def _draw_centered_box(
    draw: ImageDraw.ImageDraw,
    text: str,
    y_center: int,
    font: Any,
    fill_bg: tuple[int, int, int],
    fill_fg: tuple[int, int, int],
    pad_x: int = 34,
    pad_y: int = 18,
    radius: int = 20,
) -> tuple[int, int, int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x0 = (WIDTH - tw) // 2 - pad_x
    y0 = y_center - th // 2 - pad_y
    x1 = (WIDTH + tw) // 2 + pad_x
    y1 = y_center + th // 2 + pad_y
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill_bg)
    draw.text(((WIDTH - tw) // 2, y0 + pad_y - bbox[1]), text, font=font, fill=fill_fg)
    return (x0, y0, x1, y1)


def _format_brl(value: float | None) -> str:
    if value is None:
        return ""
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _site_domain() -> str:
    parsed = urlparse(get_site_url())
    return (parsed.netloc or get_site_url()).replace("www.", "")


def _render_base_canvas(course: dict[str, Any]) -> Image.Image:
    """Cria o layout base do vídeo (capa + card do curso + preço/garantia)."""
    bg_top, bg_bot, accent, badge_bg, badge_fg = get_palette(course.get("area", ""))
    canvas = _make_gradient_bg(bg_top, bg_bot)
    draw = ImageDraw.Draw(canvas)

    font_badge = _find_font(42, bold=True)
    font_concurso = _find_font(76, bold=True)
    font_title = _find_font(44, bold=True)
    font_meta = _find_font(34, bold=False)
    font_price = _find_font(62, bold=True)
    font_sub = _find_font(34, bold=True)

    # Selo de status do edital no topo (abaixo da barra de progresso y=48)
    status = str(course.get("status_edital") or "PREVISTO").upper()
    _draw_centered_box(draw, status, y_center=160, font=font_badge, fill_bg=badge_bg, fill_fg=badge_fg)

    # Caixa de arte do curso (y=245..645)
    card_box = (SAFE_X_MARGIN, 245, WIDTH - SAFE_X_MARGIN, 645)
    art = _load_course_image(course.get("image_url", ""), (card_box[2] - card_box[0], card_box[3] - card_box[1]))
    if art is not None:
        canvas.paste(art, (card_box[0], card_box[1]))
        draw.rectangle(card_box, outline=accent, width=5)
    else:
        draw.rounded_rectangle(card_box, radius=28, fill=(22, 33, 56), outline=accent, width=5)
        concurso_text = course["concurso"].upper()
        c_lines = _wrap_text(draw, concurso_text, font_concurso, card_box[2] - card_box[0] - 60)
        y_txt = 340
        for ln in c_lines[:2]:
            bb = draw.textbbox((0, 0), ln, font=font_concurso)
            draw.text(((WIDTH - (bb[2] - bb[0])) // 2, y_txt), ln, font=font_concurso, fill=accent)
            y_txt += 88
        banca_line = f"{course.get('area', '')}  ·  Banca: {course.get('banca') or 'A definir'}"
        bb = draw.textbbox((0, 0), banca_line, font=font_meta)
        draw.text(((WIDTH - (bb[2] - bb[0])) // 2, 555), banca_line, font=font_meta, fill=(226, 232, 240))

    # Título resumido do curso (y=680..840)
    t_lines = _wrap_text(draw, course["title"], font_title, WIDTH - 2 * SAFE_X_MARGIN)
    y_t = 685
    for ln in t_lines[:2]:
        bb = draw.textbbox((0, 0), ln, font=font_title)
        draw.text(((WIDTH - (bb[2] - bb[0])) // 2, y_t), ln, font=font_title, fill=(248, 250, 252))
        y_t += 56

    # Bloco de preço ou garantia (y=850..1030)
    price = course.get("price")
    original = course.get("original_price")
    installments = (course.get("installments") or "").strip()
    garantia = int(course.get("garantia_dias") or 7)

    draw.rounded_rectangle(
        [SAFE_X_MARGIN, 845, WIDTH - SAFE_X_MARGIN, 1025],
        radius=24,
        fill=(10, 18, 34),
        outline=accent,
        width=3,
    )
    if price is not None:
        price_str = _format_brl(price)
        if original and original > price:
            sub_str = f"De {_format_brl(original)}  ·  {installments or f'{garantia} dias de garantia'}"
        else:
            sub_str = installments or f"{garantia} dias de garantia na Hotmart"
        bb_p = draw.textbbox((0, 0), price_str, font=font_price)
        draw.text(((WIDTH - (bb_p[2] - bb_p[0])) // 2, 868), price_str, font=font_price, fill=(74, 222, 128))
        bb_s = draw.textbbox((0, 0), sub_str, font=font_sub)
        draw.text(((WIDTH - (bb_s[2] - bb_s[0])) // 2, 956), sub_str, font=font_sub, fill=(226, 232, 240))
    else:
        g_str = f"{garantia} DIAS DE GARANTIA HOTMART"
        sub_str = "Confira a condição atual na vitrine"
        bb_p = draw.textbbox((0, 0), g_str, font=_find_font(44, bold=True))
        draw.text(((WIDTH - (bb_p[2] - bb_p[0])) // 2, 878), g_str, font=_find_font(44, bold=True), fill=accent)
        bb_s = draw.textbbox((0, 0), sub_str, font=font_sub)
        draw.text(((WIDTH - (bb_s[2] - bb_s[0])) // 2, 950), sub_str, font=font_sub, fill=(226, 232, 240))

    # Rodapé discreto (selo fixo nº N + #publi)
    num_badge = f"Nº {course['curso_num']} NA VITRINE  ·  #publi"
    bb_f = draw.textbbox((0, 0), num_badge, font=_find_font(30, bold=True))
    draw.text(((WIDTH - (bb_f[2] - bb_f[0])) // 2, 1810), num_badge, font=_find_font(30, bold=True), fill=(148, 163, 184))

    return canvas


def render_course_card_png(course: dict[str, Any], out_path: Path | str) -> Path:
    """Exporta um card visual PNG (usado como capa/imagem para Telegram)."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas = _render_base_canvas(course)
    # Recorte 1080x1080 centralizado no topo para feed/Telegram
    square = canvas.crop((0, 60, WIDTH, 1140))
    square.save(path, format="PNG", optimize=True)
    return path


async def _synthesize_edge_tts(
    text: str,
    voice: str,
    audio_path: Path,
    rate: str = "+5%",
) -> list[dict[str, Any]]:
    """Sintetiza narração com `edge-tts` (ritmo dinâmico +12% e fallback seguro) capturando `WordBoundary`."""
    import edge_tts

    voices_to_try = [voice]
    if voice != "pt-BR-ThalitaMultilingualNeural":
        voices_to_try.append("pt-BR-ThalitaMultilingualNeural")

    last_exc: Exception | None = None
    for v_name in voices_to_try:
        try:
            communicate = edge_tts.Communicate(text=text, voice=v_name, rate=rate, boundary="WordBoundary")
            boundaries: list[dict[str, Any]] = []
            audio_bytes = bytearray()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio_bytes.extend(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    boundaries.append(
                        {
                            "text": chunk["text"],
                            "start": chunk["offset"] / 10_000_000.0,
                            "duration": chunk["duration"] / 10_000_000.0,
                        }
                    )
            if audio_bytes:
                audio_path.write_bytes(bytes(audio_bytes))
                return boundaries
        except Exception as exc:
            last_exc = exc
            continue
    if last_exc:
        raise last_exc
    raise RuntimeError("edge-tts retornou áudio vazio.")


def _build_subtitle_chunks(
    boundaries: list[dict[str, Any]],
    fallback_text: str,
    total_duration: float,
    words_per_chunk: int = 4,
) -> list[dict[str, Any]]:
    """Agrupa WordBoundaries em blocos curtos de legenda estilo CapCut."""
    if boundaries:
        chunks: list[dict[str, Any]] = []
        for i in range(0, len(boundaries), words_per_chunk):
            group = boundaries[i : i + words_per_chunk]
            text = " ".join(w["text"] for w in group).strip()
            start = group[0]["start"]
            end = group[-1]["start"] + max(group[-1]["duration"], 0.25)
            chunks.append({"text": text, "start": start, "end": end})
        return chunks

    # Fallback proporcional caso o servidor não retorne WordBoundary
    words = fallback_text.split()
    if not words:
        return []
    step = total_duration / max(1, math.ceil(len(words) / words_per_chunk))
    chunks = []
    for idx, i in enumerate(range(0, len(words), words_per_chunk)):
        chunks.append(
            {
                "text": " ".join(words[i : i + words_per_chunk]),
                "start": idx * step,
                "end": (idx + 1) * step,
            }
        )
    return chunks


def _probe_audio_duration(audio_path: Path, ffmpeg_exe: str) -> float:
    """Obtém duração real do áudio via FFmpeg stderr (sem depender de ffprobe separado)."""
    proc = subprocess.run(
        [ffmpeg_exe, "-i", str(audio_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    import re

    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not m:
        return 13.0
    h, mi, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return max(4.0, h * 3600 + mi * 60 + s)


def _generate_silent_wav(path: Path, duration: float = 12.0) -> None:
    """Fallback de áudio silencioso apenas para testes offline quando `offline_mock=True`."""
    import wave

    sample_rate = 24000
    n_frames = int(sample_rate * duration)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)


def _draw_cta_end_screen(
    frame_img: Image.Image,
    curso_num: int,
    accent: tuple[int, int, int],
    badge_fg: tuple[int, int, int],
    progress: float,
) -> Image.Image:
    """Ato 3: Faixa final com CTA único da Vitrine (nunca t.me)."""
    img = frame_img.copy()
    draw = ImageDraw.Draw(img)
    scale = ease_pop_in(min(1.0, progress * 2.5))
    scale = max(0.85, min(1.08, scale))

    # Painel escuro na zona segura (y=1080..1455)
    draw.rounded_rectangle(
        [SAFE_X_MARGIN, SAFE_Y_TOP, WIDTH - SAFE_X_MARGIN, SAFE_Y_BOTTOM],
        radius=30,
        fill=(10, 18, 34),
        outline=accent,
        width=6,
    )
    f_big = _find_font(int(64 * scale), bold=True)
    f_med = _find_font(42, bold=True)
    f_url = _find_font(38, bold=True)

    line1 = f"Nº {curso_num} NA VITRINE!"
    line2 = "TOQUE NO LINK DO PERFIL"
    line3 = _site_domain()

    _draw_centered_box(draw, line1, y_center=1175, font=f_big, fill_bg=accent, fill_fg=badge_fg, pad_x=28, pad_y=14)
    bb2 = draw.textbbox((0, 0), line2, font=f_med)
    draw.text(((WIDTH - (bb2[2] - bb2[0])) // 2, 1278), line2, font=f_med, fill=(248, 250, 252))
    bb3 = draw.textbbox((0, 0), line3, font=f_url)
    draw.text(((WIDTH - (bb3[2] - bb3[0])) // 2, 1362), line3, font=f_url, fill=(56, 189, 248))
    return img


def generate_short_video(
    course: dict[str, Any],
    *,
    output_dir: Path | str = OUTPUT_DIR,
    variant_offset: int = 0,
    voice_ab: bool | None = None,
    use_gemini: bool = False,
    offline_mock: bool = False,
) -> dict[str, Any]:
    """Gera vídeo Short 1080x1920 30fps + legenda `.txt` + card `.png`."""
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    script_info = build_voice_script(
        course,
        variant_offset=variant_offset,
        voice_ab=voice_ab,
        use_gemini=use_gemini,
    )
    ffmpeg_exe = _get_ffmpeg_exe()

    slug = course["slug"]
    video_path = out_root / f"{slug}.mp4"
    caption_path = out_root / f"{slug}.txt"
    card_path = out_root / f"{slug}_card.png"
    render_course_card_png(course, card_path)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        audio_path = tmp_dir / ("narration.wav" if offline_mock else "narration.mp3")
        raw_video_path = tmp_dir / "video_silent.mp4"

        if offline_mock:
            _generate_silent_wav(audio_path, duration=6.0)
            boundaries: list[dict[str, Any]] = []
            duration = 6.0
        else:
            boundaries = asyncio.run(
                _synthesize_edge_tts(script_info["script"], script_info["voice_name"], audio_path)
            )
            duration = _probe_audio_duration(audio_path, ffmpeg_exe)

        # Margem de segurança de 0.7s no final + tpad no FFmpeg
        total_duration = duration + 0.7
        total_frames = max(FPS * 3, int(math.ceil(total_duration * FPS)))
        end_cta_start = max(1.0, total_duration - 2.8)

        chunks = _build_subtitle_chunks(boundaries, script_info["script"], duration)
        base_canvas = _render_base_canvas(course)
        _, _, accent, _, badge_fg = get_palette(course.get("area", ""))
        font_sub = _find_font(56, bold=True)

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(raw_video_path), fourcc, FPS, (WIDTH, HEIGHT))
        if not writer.isOpened():
            raise RuntimeError("Falha ao inicializar VideoWriter OpenCV.")

        try:
            for frame_idx in range(total_frames):
                t = frame_idx / FPS
                frame = base_canvas.copy()
                draw = ImageDraw.Draw(frame)

                # Barra de progresso no topo (y=48)
                bar_w = int((WIDTH - 2 * SAFE_X_MARGIN) * min(1.0, t / total_duration))
                draw.rounded_rectangle(
                    [SAFE_X_MARGIN, PROGRESS_BAR_Y, WIDTH - SAFE_X_MARGIN, PROGRESS_BAR_Y + 14],
                    radius=7,
                    fill=(51, 65, 85),
                )
                if bar_w > 6:
                    draw.rounded_rectangle(
                        [SAFE_X_MARGIN, PROGRESS_BAR_Y, SAFE_X_MARGIN + bar_w, PROGRESS_BAR_Y + 14],
                        radius=7,
                        fill=accent,
                    )

                if frame_idx == 0:
                    # Frame 0 = capa limpa para thumbnail
                    pass
                elif t >= end_cta_start:
                    # Ato 3: faixa final da Vitrine
                    cta_prog = (t - end_cta_start) / max(0.1, total_duration - end_cta_start)
                    frame = _draw_cta_end_screen(
                        frame, int(course["curso_num"]), accent, badge_fg, cta_prog
                    )
                else:
                    # Ato 2: legendas sincronizadas via WordBoundary na zona segura
                    active = next(
                        (c for c in chunks if c["start"] <= t <= c["end"]),
                        None,
                    )
                    if active:
                        pop_t = min(1.0, (t - active["start"]) / 0.14)
                        scale = max(0.88, min(1.06, ease_pop_in(pop_t)))
                        dyn_font = _find_font(int(56 * scale), bold=True)
                        lines = _wrap_text(draw, active["text"].upper(), dyn_font, WIDTH - 2 * SAFE_X_MARGIN - 40)
                        y_sub = SAFE_Y_TOP + 80
                        for ln in lines[:3]:
                            _draw_centered_box(
                                draw,
                                ln,
                                y_center=y_sub,
                                font=dyn_font,
                                fill_bg=(15, 23, 42),
                                fill_fg=(250, 204, 21),
                                pad_x=24,
                                pad_y=12,
                                radius=16,
                            )
                            y_sub += 92

                bgr = cv2.cvtColor(np.array(frame), cv2.COLOR_RGB2BGR)
                writer.write(bgr)
        finally:
            writer.release()

        # Mux final com FFmpeg usando tpad (vídeo) + apad (áudio) para nunca cortar o final
        cmd = [
            ffmpeg_exe,
            "-y",
            "-i",
            str(raw_video_path),
            "-i",
            str(audio_path),
            "-vf",
            "tpad=stop_mode=clone:stop_duration=0.4",
            "-af",
            "highpass=f=85,equalizer=f=180:t=q:w=1.2:g=2.5,equalizer=f=4200:t=q:w=1.5:g=-2.0,acompressor=threshold=-18dB:ratio=2.5:attack=15:release=120,loudnorm=I=-15:TP=-1.5:LRA=9,apad=pad_dur=0.4",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(video_path),
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg falhou: {proc.stderr[-600:]}")

    caption_text = build_social_caption(course, platform="youtube")
    caption_path.write_text(caption_text, encoding="utf-8")

    return {
        "course_id": course["course_id"],
        "curso_num": int(course["curso_num"]),
        "video_path": str(video_path),
        "caption_path": str(caption_path),
        "card_path": str(card_path),
        "voice_variant": script_info["voice_variant"],
        "voice_name": script_info["voice_name"],
        "script": script_info["script"],
        "duration_sec": round(total_duration, 2),
    }


def _is_confirmed_edital_aberto(course: dict[str, Any]) -> bool:
    """Retorna True somente quando o status real nos dados confirma 'Edital Aberto'."""
    status_norm = strip_accents(course.get("status_edital", "")).lower().strip()
    return status_norm == "edital aberto"


def _render_tiktok_canvas(
    course: dict[str, Any],
    script_info: dict[str, Any],
    *,
    show_hook_headline: bool = True,
) -> Image.Image:
    """Template visual orgânico 9:16 para TikTok (sem preço, sem Hotmart, sem cara de vitrine).

    - Selo 'EDITAL ABERTO' aparece SOMENTE se confirmado nos dados de entrada.
    - Capa (0-3s) destaca o gancho de utilidade real específico do concurso/banca.
    """
    bg_top, bg_bot, accent, badge_bg, badge_fg = get_palette(course.get("area", ""))
    canvas = _make_gradient_bg(bg_top, bg_bot)
    draw = ImageDraw.Draw(canvas)

    font_badge = _find_font(38, bold=True)
    font_hook = _find_font(62, bold=True)
    font_meta = _find_font(34, bold=False)

    banca = (course.get("banca") or "").strip()
    banca_norm = strip_accents(banca).lower()
    has_banca = bool(banca) and "todas" not in banca_norm and "definir" not in banca_norm

    # Selo superior: nunca crava "EDITAL ABERTO" fixo
    if _is_confirmed_edital_aberto(course):
        top_badge = "EDITAL ABERTO"
    elif has_banca:
        top_badge = f"DICA DE PROVA · {banca.upper()}"
    else:
        top_badge = "ESTRATÉGIA DE ESTUDO"

    _draw_centered_box(draw, top_badge, y_center=175, font=font_badge, fill_bg=badge_bg, fill_fg=badge_fg)

    # Identificação limpa do concurso/banca (sem preço, sem garantia, sem nº na vitrine)
    header_text = course["concurso"].upper()
    # Nome longo diminui para caber em 1 linha e não empurrar o subtítulo para cima do painel
    font_concurso, h_lines, h_step = _fit_text(
        draw, header_text, WIDTH - 2 * SAFE_X_MARGIN, max_height=76, max_size=54
    )
    y_h = 260
    for ln in h_lines:
        bb = draw.textbbox((0, 0), ln, font=font_concurso)
        draw.text(((WIDTH - (bb[2] - bb[0])) // 2, y_h), ln, font=font_concurso, fill=accent)
        y_h += h_step

    sub_meta = f"Banca: {banca}" if has_banca else "Foco em questões e revisão ativa"
    bb_m = draw.textbbox((0, 0), sub_meta, font=font_meta)
    draw.text(((WIDTH - (bb_m[2] - bb_m[0])) // 2, y_h + 10), sub_meta, font=font_meta, fill=(203, 213, 225))

    # Painel editorial central (y=440..940): gancho de utilidade na capa / primeiros 3s
    panel_box = [SAFE_X_MARGIN, 440, WIDTH - SAFE_X_MARGIN, 940]
    draw.rounded_rectangle(panel_box, radius=32, fill=(17, 26, 46), outline=accent, width=4)

    if show_hook_headline:
        hook_text = script_info["hook"]
        hook_lines = _wrap_text(draw, hook_text, font_hook, (WIDTH - 2 * SAFE_X_MARGIN) - 80)
        total_h = len(hook_lines[:4]) * 78
        y_k = 440 + max(45, (500 - total_h) // 2)
        for ln in hook_lines[:4]:
            bb = draw.textbbox((0, 0), ln, font=font_hook)
            draw.text(((WIDTH - (bb[2] - bb[0])) // 2, y_k), ln, font=font_hook, fill=(248, 250, 252))
            y_k += 78
    else:
        # Durante o bloco 2 (dica), mantém resumo curto do tema no topo para contexto no mudo
        topic_label = "PONTO DE ATENÇÃO NA PROVA"
        _draw_centered_box(
            draw,
            topic_label,
            y_center=525,
            font=_find_font(34, bold=True),
            fill_bg=(30, 41, 59),
            fill_fg=accent,
            pad_x=24,
            pad_y=12,
        )
        tip_font, tip_lines, line_h = _fit_text(
            draw, script_info["tip"], (WIDTH - 2 * SAFE_X_MARGIN) - 80, max_height=310, max_size=42
        )
        y_t = 590 + (320 - len(tip_lines) * line_h) // 2
        for ln in tip_lines:
            bb = draw.textbbox((0, 0), ln, font=tip_font)
            draw.text(((WIDTH - (bb[2] - bb[0])) // 2, y_t), ln, font=tip_font, fill=(241, 245, 249))
            y_t += line_h

    # Rodapé editorial discreto (sem "Nº X NA VITRINE", sem URL, sem Hotmart)
    footer_txt = "@vitrineconcursos  ·  #publi" if script_info["is_commercial"] else "@vitrineconcursos"
    bb_f = draw.textbbox((0, 0), footer_txt, font=_find_font(30, bold=True))
    draw.text(((WIDTH - (bb_f[2] - bb_f[0])) // 2, 1805), footer_txt, font=_find_font(30, bold=True), fill=(148, 163, 184))

    return canvas


def _draw_tiktok_end_screen(
    frame_img: Image.Image,
    script_info: dict[str, Any],
    accent: tuple[int, int, int],
    badge_fg: tuple[int, int, int],
    progress: float,
) -> Image.Image:
    """Bloco 3 (últimos 4-5s): pergunta para comentário + menção contextual discreta se comercial."""
    img = frame_img.copy()
    draw = ImageDraw.Draw(img)
    scale = max(0.9, min(1.06, ease_pop_in(min(1.0, progress * 2.5))))

    draw.rounded_rectangle(
        [SAFE_X_MARGIN, SAFE_Y_TOP, WIDTH - SAFE_X_MARGIN, SAFE_Y_BOTTOM],
        radius=30,
        fill=(10, 18, 34),
        outline=accent,
        width=5,
    )

    if script_info["is_commercial"]:
        f_top = _find_font(int(40 * scale), bold=True)
        f_mid = _find_font(36, bold=True)
        f_q = _find_font(34, bold=False)

        _draw_centered_box(
            draw,
            "MATERIAL RECOMENDADO NO PERFIL",
            y_center=1155,
            font=f_top,
            fill_bg=accent,
            fill_fg=badge_fg,
            pad_x=24,
            pad_y=12,
        )
        c_lines = _wrap_text(draw, script_info["short_course_name"], f_mid, WIDTH - 2 * SAFE_X_MARGIN - 60)
        y_c = 1230
        for ln in c_lines[:2]:
            bb = draw.textbbox((0, 0), ln, font=f_mid)
            draw.text(((WIDTH - (bb[2] - bb[0])) // 2, y_c), ln, font=f_mid, fill=(248, 250, 252))
            y_c += 48
        q_txt = "Qual matéria mais trava seu estudo? Comenta aqui!"
        bb_q = draw.textbbox((0, 0), q_txt, font=f_q)
        draw.text(((WIDTH - (bb_q[2] - bb_q[0])) // 2, 1365), q_txt, font=f_q, fill=(56, 189, 248))
    else:
        f_top = _find_font(int(48 * scale), bold=True)
        f_q = _find_font(40, bold=True)
        _draw_centered_box(
            draw,
            "COMENTA AQUI EMBAIXO!",
            y_center=1170,
            font=f_top,
            fill_bg=accent,
            fill_fg=badge_fg,
            pad_x=28,
            pad_y=14,
        )
        q_lines = _wrap_text(
            draw,
            "Qual matéria mais derruba você nessa prova?",
            f_q,
            WIDTH - 2 * SAFE_X_MARGIN - 60,
        )
        y_q = 1265
        for ln in q_lines[:2]:
            bb = draw.textbbox((0, 0), ln, font=f_q)
            draw.text(((WIDTH - (bb[2] - bb[0])) // 2, y_q), ln, font=f_q, fill=(248, 250, 252))
            y_q += 56

    return img


def generate_tiktok_video(
    course: dict[str, Any],
    *,
    output_dir: Path | str | None = None,
    post_mode: str = "commercial",
    variant_offset: int = 0,
    voice_ab: bool | None = None,
    offline_mock: bool = False,
) -> dict[str, Any]:
    """Gera vídeo 9:16 orgânico para TikTok (3 blocos + legendas burn-in + capa sem vitrine)."""
    out_root = Path(output_dir) if output_dir else (OUTPUT_DIR / "tiktok_prontos")
    out_root.mkdir(parents=True, exist_ok=True)

    script_info = build_tiktok_voice_script(
        course,
        post_mode=post_mode,
        variant_offset=variant_offset,
        voice_ab=voice_ab,
    )
    caption_text = build_tiktok_caption(course, post_mode=script_info["post_mode"])
    violations = validate_tiktok_caption(caption_text)
    if violations:
        raise ValueError(f"Legenda TikTok bloqueada antes da exportação: {violations}")

    ffmpeg_exe = _get_ffmpeg_exe()
    slug = course["slug"]
    video_path = out_root / f"{slug}.mp4"
    caption_path = out_root / f"{slug}.txt"
    cover_path = out_root / f"{slug}_cover.png"
    meta_path = out_root / f"{slug}.meta.json"

    cover_canvas = _render_tiktok_canvas(course, script_info, show_hook_headline=True)
    body_canvas = _render_tiktok_canvas(course, script_info, show_hook_headline=False)
    cover_canvas.save(cover_path, format="PNG", optimize=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        audio_path = tmp_dir / ("narration.wav" if offline_mock else "narration.mp3")
        raw_video_path = tmp_dir / "video_silent.mp4"

        if offline_mock:
            _generate_silent_wav(audio_path, duration=8.0)
            boundaries: list[dict[str, Any]] = []
            duration = 8.0
        else:
            boundaries = asyncio.run(
                _synthesize_edge_tts(script_info["script"], script_info["voice_name"], audio_path)
            )
            duration = _probe_audio_duration(audio_path, ffmpeg_exe)

        total_duration = duration + 0.7
        total_frames = max(FPS * 4, int(math.ceil(total_duration * FPS)))
        hook_end = min(3.0, total_duration * 0.22)
        end_cta_start = max(hook_end + 1.0, total_duration - 4.2)

        chunks = _build_subtitle_chunks(boundaries, script_info["script"], duration, words_per_chunk=4)
        _, _, accent, _, badge_fg = get_palette(course.get("area", ""))

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(raw_video_path), fourcc, FPS, (WIDTH, HEIGHT))
        if not writer.isOpened():
            raise RuntimeError("Falha ao inicializar VideoWriter OpenCV para TikTok.")

        try:
            for frame_idx in range(total_frames):
                t = frame_idx / FPS
                # Bloco 1 (0-3s): capa editorial com gancho de utilidade; Bloco 2+: corpo com dica
                frame = cover_canvas.copy() if t <= hook_end else body_canvas.copy()
                draw = ImageDraw.Draw(frame)

                # Barra de progresso discreta no topo (y=48)
                bar_w = int((WIDTH - 2 * SAFE_X_MARGIN) * min(1.0, t / total_duration))
                draw.rounded_rectangle(
                    [SAFE_X_MARGIN, PROGRESS_BAR_Y, WIDTH - SAFE_X_MARGIN, PROGRESS_BAR_Y + 12],
                    radius=6,
                    fill=(51, 65, 85),
                )
                if bar_w > 6:
                    draw.rounded_rectangle(
                        [SAFE_X_MARGIN, PROGRESS_BAR_Y, SAFE_X_MARGIN + bar_w, PROGRESS_BAR_Y + 12],
                        radius=6,
                        fill=accent,
                    )

                if frame_idx == 0:
                    # Frame 0 = capa limpa de utilidade (sem preço, sem Hotmart, sem selo vitrine)
                    pass
                elif t >= end_cta_start:
                    # Bloco 3 (últimos 4-5s): CTA sutil + pergunta para comentário
                    cta_prog = (t - end_cta_start) / max(0.1, total_duration - end_cta_start)
                    frame = _draw_tiktok_end_screen(frame, script_info, accent, badge_fg, cta_prog)
                else:
                    # Legendas sincronizadas burn-in na zona segura vertical do TikTok
                    active = next((c for c in chunks if c["start"] <= t <= c["end"]), None)
                    if active:
                        pop_t = min(1.0, (t - active["start"]) / 0.14)
                        scale = max(0.9, min(1.05, ease_pop_in(pop_t)))
                        dyn_font = _find_font(int(54 * scale), bold=True)
                        lines = _wrap_text(draw, active["text"].upper(), dyn_font, WIDTH - 2 * SAFE_X_MARGIN - 40)
                        y_sub = SAFE_Y_TOP + 75
                        for ln in lines[:3]:
                            _draw_centered_box(
                                draw,
                                ln,
                                y_center=y_sub,
                                font=dyn_font,
                                fill_bg=(15, 23, 42),
                                fill_fg=(250, 204, 21),
                                pad_x=24,
                                pad_y=12,
                                radius=16,
                            )
                            y_sub += 90

                bgr = cv2.cvtColor(np.array(frame), cv2.COLOR_RGB2BGR)
                writer.write(bgr)
        finally:
            writer.release()

        cmd = [
            ffmpeg_exe,
            "-y",
            "-i",
            str(raw_video_path),
            "-i",
            str(audio_path),
            "-vf",
            "tpad=stop_mode=clone:stop_duration=0.4",
            "-af",
            "highpass=f=85,equalizer=f=180:t=q:w=1.2:g=2.5,equalizer=f=4200:t=q:w=1.5:g=-2.0,acompressor=threshold=-18dB:ratio=2.5:attack=15:release=120,loudnorm=I=-15:TP=-1.5:LRA=9,apad=pad_dur=0.4",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(video_path),
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg falhou ao gerar vídeo TikTok: {proc.stderr[-600:]}")

    caption_path.write_text(caption_text, encoding="utf-8")
    meta = {
        "course_id": course["course_id"],
        "curso_num": int(course["curso_num"]),
        "slug": slug,
        "post_mode": script_info["post_mode"],
        "is_commercial": script_info["is_commercial"],
        "voice_variant": script_info["voice_variant"],
        "voice_name": script_info["voice_name"],
        "duration_sec": round(total_duration, 2),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        **meta,
        "video_path": str(video_path),
        "caption_path": str(caption_path),
        "cover_path": str(cover_path),
        "meta_path": str(meta_path),
        "script": script_info["script"],
        "caption": caption_text,
    }


def prune_media_directory(
    media_dir: Path | str,
    retention_days: int = 3,
    max_file_mb: float = 90.0,
) -> dict[str, Any]:
    """Mantém `_index.json` na branch órfã `media`, removendo itens >3 dias ou >90 MB."""
    root = Path(media_dir)
    root.mkdir(parents=True, exist_ok=True)
    index_path = root / "_index.json"
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=retention_days)

    index: dict[str, str] = {}
    if index_path.exists():
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except Exception:
            index = {}

    removed: list[str] = []
    kept: dict[str, str] = {}
    max_bytes = int(max_file_mb * 1024 * 1024)

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == "_index.json":
            continue
        # `.git` do worktree nunca é mídia: apagá-lo quebra o envio para a branch `media`.
        if ".git" in path.relative_to(root).parts:
            continue
        rel = path.relative_to(root).as_posix()
        size = path.stat().st_size
        created_iso = index.get(rel) or now.isoformat()
        try:
            created_dt = datetime.fromisoformat(created_iso.replace("Z", "+00:00"))
        except ValueError:
            created_dt = now

        if size > max_bytes or created_dt < cutoff:
            path.unlink(missing_ok=True)
            removed.append(rel)
        else:
            kept[rel] = created_dt.isoformat()

    index_path.write_text(json.dumps(kept, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"kept": len(kept), "removed": removed}
