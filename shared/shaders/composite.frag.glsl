// Shared Ken Burns + Transition fragment shader (version header prepended by host).
// Coordinates: rects are normalized image space (x, y, w, h) with top-left origin (0, 0).

in vec2 v_uv;
out vec4 fragColor;

uniform sampler2D u_tex_a;
uniform sampler2D u_tex_b;

uniform vec4 u_rect_a;         // Current (or outgoing) interpolated rect (x, y, w, h)
uniform vec4 u_rect_b;         // Incoming interpolated rect during transition (x, y, w, h)
uniform int u_has_b;           // 0 = single shot, 1 = transition active
uniform int u_trans_type;      // 0 cut, 1 dissolve, 2 dip_black, 3 dip_white, 4 flash, 5 wipe_left,
                              // 6 wipe_right, 7 push_left, 8 push_right, 9 zoom_through, 10 iris
uniform float u_trans_p;       // Transition progress in [0, 1]
uniform float u_fade_black;    // Song start/end fade-to-black factor in [0, 1] (0 = full image, 1 = black)

vec4 sample_rect(sampler2D tex, vec4 rect, vec2 uv) {
    vec2 img_uv = rect.xy + uv * rect.zw;
    img_uv = clamp(img_uv, vec2(0.0), vec2(1.0));
    return texture(tex, img_uv);
}

void main() {
    vec4 col_a = sample_rect(u_tex_a, u_rect_a, v_uv);
    vec4 out_col = col_a;

    if (u_has_b == 1) {
        vec4 col_b = sample_rect(u_tex_b, u_rect_b, v_uv);
        float p = clamp(u_trans_p, 0.0, 1.0);

        if (u_trans_type == 0) {
            out_col = (p < 0.5) ? col_a : col_b;
        } else if (u_trans_type == 1) {
            // Cross-dissolve
            out_col = mix(col_a, col_b, p);
        } else if (u_trans_type == 2) {
            // Dip to black
            if (p < 0.5) {
                out_col = mix(col_a, vec4(0.0, 0.0, 0.0, 1.0), p * 2.0);
            } else {
                out_col = mix(vec4(0.0, 0.0, 0.0, 1.0), col_b, (p - 0.5) * 2.0);
            }
        } else if (u_trans_type == 3) {
            // Dip to white
            if (p < 0.5) {
                out_col = mix(col_a, vec4(1.0, 1.0, 1.0, 1.0), p * 2.0);
            } else {
                out_col = mix(vec4(1.0, 1.0, 1.0, 1.0), col_b, (p - 0.5) * 2.0);
            }
        } else if (u_trans_type == 4) {
            // Short white flash on beat
            vec4 base_col = (p < 0.5) ? col_a : col_b;
            float flash = 1.0 - abs(p * 2.0 - 1.0);
            out_col = mix(base_col, vec4(1.0, 1.0, 1.0, 1.0), flash * 0.85);
        } else if (u_trans_type == 5 || u_trans_type == 6) {
            // Soft-edged wipe: 5 = edge travels right-to-left, 6 = left-to-right
            float x = (u_trans_type == 5) ? (1.0 - v_uv.x) : v_uv.x;
            float m = smoothstep(p * 1.04 - 0.02, p * 1.04 + 0.02, x);
            out_col = mix(col_b, col_a, m);
        } else if (u_trans_type == 7 || u_trans_type == 8) {
            // Push: incoming image slides in and pushes the outgoing one off-screen
            float e = p * p * (3.0 - 2.0 * p);
            float dir = (u_trans_type == 7) ? 1.0 : -1.0;
            vec2 ua = v_uv + vec2(dir * e, 0.0);
            vec2 ub = v_uv - vec2(dir * (1.0 - e), 0.0);
            bool in_a = ua.x >= 0.0 && ua.x <= 1.0;
            out_col = in_a ? sample_rect(u_tex_a, u_rect_a, ua) : sample_rect(u_tex_b, u_rect_b, ub);
        } else if (u_trans_type == 9) {
            // Zoom-through: outgoing image rushes toward the viewer while the next fades up
            float s = 1.0 / (1.0 + 1.5 * p);
            vec4 za = sample_rect(u_tex_a, u_rect_a, vec2(0.5) + (v_uv - vec2(0.5)) * s);
            out_col = mix(za, col_b, smoothstep(0.15, 0.85, p));
        } else if (u_trans_type == 10) {
            // Iris: incoming image opens from the centre in a growing circle (16:9-corrected)
            vec2 d = (v_uv - vec2(0.5)) * vec2(16.0 / 9.0, 1.0);
            float r = p * 1.05;
            float m = smoothstep(r - 0.02, r + 0.02, length(d));
            out_col = mix(col_b, col_a, m);
        }
    }

    out_col.rgb = mix(out_col.rgb, vec3(0.0), clamp(u_fade_black, 0.0, 1.0));
    out_col.a = 1.0;
    fragColor = out_col;
}
