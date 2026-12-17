"""Headless moderngl GLSL renderer sharing shared/shaders/*.glsl with WebGL2 preview."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Iterator
from pathlib import Path

import moderngl
import numpy as np
from PIL import Image, ImageOps

from beatframe.core.config import REPO_ROOT
from beatframe.core.registry import registry
from beatframe.render.easing import interpolate_rect
from beatframe.schema.planning import Shot, TransitionAnchor, TransitionType
from beatframe.schema.project import ProjectDocument

SHADERS_DIR = REPO_ROOT / "shared" / "shaders"

TRANS_TYPE_CODE = {
    TransitionType.CUT: 0,
    TransitionType.DISSOLVE: 1,
    TransitionType.DIP_BLACK: 2,
    TransitionType.DIP_WHITE: 3,
    TransitionType.FLASH: 4,
    TransitionType.WIPE_LEFT: 5,
    TransitionType.WIPE_RIGHT: 6,
    TransitionType.PUSH_LEFT: 7,
    TransitionType.PUSH_RIGHT: 8,
    TransitionType.ZOOM_THROUGH: 9,
    TransitionType.IRIS: 10,
}


def load_shader_sources(target: str = "desktop") -> tuple[str, str]:
    """Load unified GLSL sources with version header prepended for desktop (330 core) or webgl2."""
    header = (
        "#version 300 es\nprecision highp float;\n" if target == "webgl2" else "#version 330 core\n"
    )
    vert = header + (SHADERS_DIR / "quad.vert.glsl").read_text(encoding="utf-8")
    frag = header + (SHADERS_DIR / "composite.frag.glsl").read_text(encoding="utf-8")
    return vert, frag


def transition_window_frames(shot: Shot) -> tuple[int, int]:
    """Return [start_frame, end_frame) of shot.transition_in according to its beat anchor."""
    L = shot.transition_in.frames
    if L <= 0 or shot.transition_in.type == TransitionType.CUT:
        return shot.in_frame, shot.in_frame
    anchor = shot.transition_in.anchor
    if anchor == TransitionAnchor.END_ON_BEAT:
        return shot.in_frame - L, shot.in_frame
    if anchor == TransitionAnchor.START_ON_BEAT:
        return shot.in_frame, shot.in_frame + L
    # Default: centered on beat
    half = L // 2
    return shot.in_frame - half, shot.in_frame - half + L


def _check_moderngl() -> tuple[bool, str]:
    try:
        ctx = moderngl.create_standalone_context()
        ver = ctx.version_code
        ctx.release()
        return True, f"OpenGL {ver} standalone context ok"
    except Exception as exc:
        return False, f"moderngl context creation failed: {exc}"


@registry.register(
    slot="renderer",
    name="moderngl_glsl",
    version="1.0.0",
    licence="MIT",
    description="Headless moderngl OpenGL 3.30 renderer using shared GLSL shaders + supersampling.",
    availability_check=_check_moderngl,
    tags=("gpu", "opengl", "supersampled"),
)
class ModernGlRenderer:
    def __init__(
        self,
        supersample: int = 2,
        motion_extend_into_handles: str = "clamp",
        max_cached_textures: int = 24,
    ) -> None:
        self.supersample = max(1, min(2, int(supersample)))
        self.handle_mode = str(motion_extend_into_handles)
        self.max_cached_textures = max(4, int(max_cached_textures))

    def _create_pipeline(self, width: int, height: int):
        ctx = moderngl.create_standalone_context()
        vert_src, frag_src = load_shader_sources("desktop")
        prog = ctx.program(vertex_shader=vert_src, fragment_shader=frag_src)
        quad = np.array(
            [-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0],
            dtype="f4",
        )
        vbo = ctx.buffer(quad.tobytes())
        vao = ctx.simple_vertex_array(prog, vbo, "in_pos")

        ss_w = width * self.supersample
        ss_h = height * self.supersample
        ss_tex = ctx.texture((ss_w, ss_h), 4)
        ss_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        fbo_ss = ctx.framebuffer(color_attachments=[ss_tex])

        if self.supersample > 1:
            out_tex = ctx.texture((width, height), 4)
            fbo_out = ctx.framebuffer(color_attachments=[out_tex])
            blit_prog = ctx.program(
                vertex_shader="""
                #version 330 core
                in vec2 in_pos;
                out vec2 v_uv;
                void main() {
                    v_uv = in_pos * 0.5 + 0.5;
                    gl_Position = vec4(in_pos, 0.0, 1.0);
                }
                """,
                fragment_shader="""
                #version 330 core
                in vec2 v_uv;
                out vec4 fragColor;
                uniform sampler2D u_src;
                void main() {
                    fragColor = texture(u_src, v_uv);
                }
                """,
            )
            blit_vao = ctx.simple_vertex_array(blit_prog, vbo, "in_pos")
        else:
            fbo_out = fbo_ss
            blit_prog = None
            blit_vao = None
        return ctx, prog, vbo, vao, fbo_ss, ss_tex, fbo_out, blit_prog, blit_vao

    def _load_texture(
        self,
        ctx: moderngl.Context,
        tex_cache: OrderedDict[str, moderngl.Texture],
        asset_id: str,
        image_path: Path,
    ) -> moderngl.Texture:
        if asset_id in tex_cache:
            tex_cache.move_to_end(asset_id)
            return tex_cache[asset_id]

        with Image.open(image_path) as raw:
            img = ImageOps.exif_transpose(raw).convert("RGBA")
            w, h = img.size
            data = img.tobytes()

        tex = ctx.texture((w, h), 4, data)
        tex.build_mipmaps()
        tex.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        tex.repeat_x = False
        tex.repeat_y = False
        try:
            tex.anisotropy = min(8.0, float(ctx.max_anisotropy))
        except Exception:
            pass

        tex_cache[asset_id] = tex
        while len(tex_cache) > self.max_cached_textures:
            _, old = tex_cache.popitem(last=False)
            old.release()
        return tex

    def render_single_frame(
        self,
        image_a: Path,
        rect_a: tuple[float, float, float, float],
        width: int,
        height: int,
        *,
        image_b: Path | None = None,
        rect_b: tuple[float, float, float, float] | None = None,
        trans_type: TransitionType = TransitionType.CUT,
        trans_p: float = 0.0,
        fade_black: float = 0.0,
    ) -> np.ndarray:
        """Render a single RGB uint8 frame (H, W, 3) — used for golden-frame parity & spikes."""
        ctx, prog, vbo, vao, fbo_ss, ss_tex, fbo_out, blit_prog, blit_vao = self._create_pipeline(
            width, height
        )
        cache: OrderedDict[str, moderngl.Texture] = OrderedDict()
        try:
            tex_a = self._load_texture(ctx, cache, "a", image_a)
            tex_a.use(location=0)
            prog["u_tex_a"].value = 0
            prog["u_rect_a"].value = rect_a

            if image_b is not None and rect_b is not None:
                tex_b = self._load_texture(ctx, cache, "b", image_b)
                tex_b.use(location=1)
                prog["u_tex_b"].value = 1
                prog["u_rect_b"].value = rect_b
                prog["u_has_b"].value = 1
            else:
                tex_a.use(location=1)
                prog["u_tex_b"].value = 1
                prog["u_rect_b"].value = rect_a
                prog["u_has_b"].value = 0

            prog["u_trans_type"].value = TRANS_TYPE_CODE.get(trans_type, 0)
            prog["u_trans_p"].value = float(trans_p)
            prog["u_fade_black"].value = float(fade_black)

            fbo_ss.use()
            ctx.viewport = (0, 0, fbo_ss.width, fbo_ss.height)
            ctx.clear(0.0, 0.0, 0.0, 1.0)
            vao.render(moderngl.TRIANGLE_STRIP)

            if fbo_out is not fbo_ss and blit_prog is not None and blit_vao is not None:
                fbo_out.use()
                ctx.viewport = (0, 0, width, height)
                ss_tex.use(location=0)
                blit_prog["u_src"].value = 0
                blit_vao.render(moderngl.TRIANGLE_STRIP)

            raw = fbo_out.read(components=3)
            frame = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 3))
            # OpenGL framebuffer origin is bottom-left; flip vertically to top-left RGB
            return np.flipud(frame).copy()
        finally:
            for tex in cache.values():
                tex.release()
            if blit_vao is not None:
                blit_vao.release()
            if blit_prog is not None:
                blit_prog.release()
            vao.release()
            vbo.release()
            prog.release()
            if fbo_out is not fbo_ss:
                fbo_out.release()
            fbo_ss.release()
            ctx.release()

    def iter_project_frames(
        self,
        project: ProjectDocument,
        *,
        use_proxies: bool = False,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> Iterator[bytes]:
        """Yield raw top-down RGB24 bytes for every frame in project.timeline."""
        shots = project.timeline.shots
        if not shots:
            return
        width, height = project.output.width, project.output.height
        total_frames = project.timeline.total_frames or shots[-1].out_frame
        fps = project.output.fps_float
        fade_out_frames = int(round((project.music[0].fade_out_s if project.music else 0.0) * fps))

        # Precompute transition windows for fast lookup
        trans_windows = [transition_window_frames(s) for s in shots]

        ctx, prog, vbo, vao, fbo_ss, ss_tex, fbo_out, blit_prog, blit_vao = self._create_pipeline(
            width, height
        )
        tex_cache: OrderedDict[str, moderngl.Texture] = OrderedDict()

        def _asset_path(aid: str) -> Path:
            asset = project.assets[aid]
            if use_proxies and asset.proxy_path and Path(asset.proxy_path).exists():
                return Path(asset.proxy_path)
            return Path(asset.path)

        try:
            shot_idx = 0
            for f in range(total_frames):
                while shot_idx + 1 < len(shots) and f >= shots[shot_idx].out_frame:
                    shot_idx += 1

                # Check if we are inside a transition window belonging to shot_idx or shot_idx+1
                active_trans_pair: tuple[int, int, float, TransitionType] | None = None
                for cand_next in (shot_idx, shot_idx + 1):
                    if 0 < cand_next < len(shots):
                        w0, w1 = trans_windows[cand_next]
                        if w0 <= f < w1:
                            p = (f - w0 + 0.5) / float(max(1, w1 - w0))
                            active_trans_pair = (
                                cand_next - 1,
                                cand_next,
                                p,
                                shots[cand_next].transition_in.type,
                            )
                            break

                fade_black = 0.0
                if fade_out_frames > 0 and f >= total_frames - fade_out_frames:
                    fade_black = (f - (total_frames - fade_out_frames)) / float(
                        max(1, fade_out_frames)
                    )

                if active_trans_pair is not None:
                    ia, ib, p, ttype = active_trans_pair
                    sa, sb = shots[ia], shots[ib]
                    ua = (f - sa.in_frame) / float(max(1, sa.duration_frames - 1))
                    ub = (f - sb.in_frame) / float(max(1, sb.duration_frames - 1))
                    ra = interpolate_rect(
                        sa.motion.start,
                        sa.motion.end,
                        ua,
                        sa.motion.ease,
                        handle_mode=self.handle_mode,
                    )
                    rb = interpolate_rect(
                        sb.motion.start,
                        sb.motion.end,
                        ub,
                        sb.motion.ease,
                        handle_mode=self.handle_mode,
                    )

                    tex_a = self._load_texture(ctx, tex_cache, sa.asset, _asset_path(sa.asset))
                    tex_b = self._load_texture(ctx, tex_cache, sb.asset, _asset_path(sb.asset))
                    tex_a.use(location=0)
                    tex_b.use(location=1)
                    prog["u_tex_a"].value = 0
                    prog["u_tex_b"].value = 1
                    prog["u_rect_a"].value = ra
                    prog["u_rect_b"].value = rb
                    prog["u_has_b"].value = 1
                    prog["u_trans_type"].value = TRANS_TYPE_CODE.get(ttype, 1)
                    prog["u_trans_p"].value = float(p)
                else:
                    s = shots[shot_idx]
                    u = (f - s.in_frame) / float(max(1, s.duration_frames - 1))
                    ra = interpolate_rect(
                        s.motion.start, s.motion.end, u, s.motion.ease, handle_mode=self.handle_mode
                    )
                    tex_a = self._load_texture(ctx, tex_cache, s.asset, _asset_path(s.asset))
                    tex_a.use(location=0)
                    tex_a.use(location=1)
                    prog["u_tex_a"].value = 0
                    prog["u_tex_b"].value = 1
                    prog["u_rect_a"].value = ra
                    prog["u_rect_b"].value = ra
                    prog["u_has_b"].value = 0
                    prog["u_trans_type"].value = 0
                    prog["u_trans_p"].value = 0.0

                prog["u_fade_black"].value = float(fade_black)

                fbo_ss.use()
                ctx.viewport = (0, 0, fbo_ss.width, fbo_ss.height)
                ctx.clear(0.0, 0.0, 0.0, 1.0)
                vao.render(moderngl.TRIANGLE_STRIP)

                if fbo_out is not fbo_ss and blit_prog is not None and blit_vao is not None:
                    fbo_out.use()
                    ctx.viewport = (0, 0, width, height)
                    ss_tex.use(location=0)
                    blit_prog["u_src"].value = 0
                    blit_vao.render(moderngl.TRIANGLE_STRIP)

                raw = fbo_out.read(components=3)
                arr = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 3))
                yield np.flipud(arr).tobytes()

                if progress_cb is not None and (f % 15 == 0 or f == total_frames - 1):
                    progress_cb(f + 1, total_frames)
        finally:
            for tex in tex_cache.values():
                tex.release()
            if blit_vao is not None:
                blit_vao.release()
            if blit_prog is not None:
                blit_prog.release()
            vao.release()
            vbo.release()
            prog.release()
            if fbo_out is not fbo_ss:
                fbo_out.release()
            fbo_ss.release()
            ctx.release()
