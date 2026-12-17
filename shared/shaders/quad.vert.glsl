// Shared fullscreen quad vertex shader (version header prepended by host).
in vec2 in_pos;
out vec2 v_uv;

void main() {
    // in_pos in [-1, 1]; v_uv in [0, 1] with top-left origin (0, 0) matching image coords
    v_uv = vec2(in_pos.x * 0.5 + 0.5, 0.5 - in_pos.y * 0.5);
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
