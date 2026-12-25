/* Moving joins and camera accents. The body runs in both WebGL and CUDA, like the effect shader. */
export const MOTION_SHADER = String.raw`
struct Motion {
    float progress, zoom, moveX, moveY, flash;
    int kind, frame, width, height;
};

float sat(float v) { return min(1.0, max(0.0, v)); }
float ramp(float a, float b, float v) {
    float t = sat((v - a) / (b - a));
    return t * t * (3.0 - 2.0 * t);
}
uint grainHash(int x, int y, int seed) {
    uint n = uint(x) * 374761393u + uint(y) * 668265263u + uint(seed) * 2246822519u;
    n = (n ^ (n >> 13u)) * 1274126177u;
    return n ^ (n >> 16u);
}
float noise(int x, int y, int seed) { return float(grainHash(x, y, seed) & 65535u) / 65535.0; }
float cloud(float x, float y, int seed) {
    int col = int(floor(x)), row = int(floor(y));
    float u = ramp(0.0, 1.0, x - float(col)), v = ramp(0.0, 1.0, y - float(row));
    float a = noise(col, row, seed), b = noise(col, row + 1, seed);
    a += (noise(col + 1, row, seed) - a) * u;
    b += (noise(col + 1, row + 1, seed) - b) * u;
    return a + (b - a) * v;
}
V3 gray(float value) { return rgb(value, value, value); }
V3 mixColor(V3 color, V3 target, float amount) { return color + (target - color) * amount; }

// Bilinear sample of the outgoing (0) or incoming (1) picture; the edge pixel continues outside the frame.
V3 pick(SOURCE int layer, float x, float y, int width, int height) {
    float px = min(float(width - 1), max(0.0, x)), py = min(float(height - 1), max(0.0, y));
    int col = int(px), row = int(py);
    float u = px - float(col), v = py - float(row);
    V3 top = mixColor(readLayer(PASS layer, col, row, width, height),
        readLayer(PASS layer, col + 1, row, width, height), u);
    V3 bottom = mixColor(readLayer(PASS layer, col, row + 1, width, height),
        readLayer(PASS layer, col + 1, row + 1, width, height), u);
    return mixColor(top, bottom, v);
}

V3 zoomJoin(SOURCE float x, float y, Motion m) {
    float p = m.progress, q = 1.0 - p;
    float cx = float(m.width) * .5 - .5, cy = float(m.height) * .5 - .5;
    float amount = ramp(.38, .62, p), burst = 1.0 - absf(2.0 * p - 1.0);
    float outgoing = 1.0 / (1.0 + 1.5 * p * p), incoming = 1.0 / (1.0 + .55 * q * q);
    V3 a = gray(0.0), b = gray(0.0);
    for (int i = 0; i < 10; i++) {
        float s = 1.0 - .17 * burst * float(i) / 9.0;
        if (amount < 1.0) a = a + pick(PASS 0, cx + (x - cx) * s * outgoing, cy + (y - cy) * s * outgoing, m.width, m.height);
        if (amount > 0.0) b = b + pick(PASS 1, cx + (x - cx) * s * incoming, cy + (y - cy) * s * incoming, m.width, m.height);
    }
    return mixColor(a, b, amount) * (.1 * (1.0 + .16 * burst));
}

V3 whipJoin(SOURCE float x, float y, Motion m) {
    float p = m.progress, w = float(m.width);
    float travel = ramp(0.0, 1.0, p) * w, blur = .88 * p * (1.0 - p) * w;
    V3 sum = gray(0.0);
    for (int i = 0; i < 32; i++) {
        float at = x + travel + (float(i) / 31.0 - .5) * blur;
        if (at < w - .5) sum = sum + pick(PASS 0, at, y, m.width, m.height);
        else sum = sum + pick(PASS 1, at - w, y, m.width, m.height);
    }
    return sum * (1.0 / 32.0);
}

V3 slideJoin(SOURCE float x, float y, Motion m) {
    float q = 1.0 - m.progress, w = float(m.width);
    float shown = 1.0 - q * q * q, edge = (1.0 - shown) * w;
    if (x >= edge) return pick(PASS 1, x - edge, y, m.width, m.height);
    float shadow = .38 * (1.0 - ramp(0.0, .07 * w, edge - x));
    return pick(PASS 0, x + .28 * shown * w, y, m.width, m.height) * ((1.0 - .5 * shown) * (1.0 - shadow));
}

V3 burnJoin(SOURCE float x, float y, Motion m) {
    float p = m.progress, u = x / float(m.width), v = y / float(m.height);
    V3 c = mixColor(pick(PASS 0, x, y, m.width, m.height), pick(PASS 1, x, y, m.width, m.height), ramp(.30, .70, p));
    float burst = ramp(0.0, .45, p) * (1.0 - ramp(.55, 1.0, p));
    float heat = .66 * cloud(2.9 * u + 1.9 * p + 3.0, 2.1 * v - .7 * p + 5.0, 31) +
        .34 * cloud(6.7 * u - 1.3 * p + 9.0, 5.1 * v + .8 * p + 4.0, 57);
    float glow = sat((heat - (1.02 - .74 * burst)) * 2.1) * ramp(0.0, .12, burst);
    V3 light = rgb(1.0, .38 + .46 * glow, .07 + .50 * glow * glow) * max(.94 * glow, .22 * burst);
    return c + (gray(1.0) - c) * light;
}

V3 glitchJoin(SOURCE float x, float y, Motion m) {
    float p = m.progress, w = float(m.width), burst = 1.0 - absf(2.0 * p - 1.0);
    int seed = m.frame / 2, band = int((y + .5) * 18.0 / float(m.height));
    int layer = noise(band, 9, seed) < p ? 1 : 0;
    float at = x;
    if (noise(band, 3, seed) > .45) at += (noise(band, 5, seed) - .5) * .26 * burst * w;
    float split = .013 * burst * w;
    V3 c = pick(PASS layer, at, y, m.width, m.height);
    c.x = pick(PASS layer, at + split, y, m.width, m.height).x;
    c.z = pick(PASS layer, at - split, y, m.width, m.height).z;
    return c + gray((noise(int(x), int(y), m.frame) - .5) * .14 * burst);
}

V3 maskJoin(SOURCE float x, float y, Motion m) {
    float u = x / float(m.width), v = y / float(m.height);
    float front = .62 * u + .38 * v + (cloud(5.0 * u, 4.0 * v, 11) - .5) * .30 + (cloud(17.0 * u, 13.0 * v, 12) - .5) * .08;
    float edge = 1.5 * ramp(0.0, 1.0, m.progress) - .25;
    float amount = 1.0 - ramp(edge - .035, edge + .035, front);
    V3 c = mixColor(pick(PASS 0, x, y, m.width, m.height), pick(PASS 1, x, y, m.width, m.height), amount);
    return c + rgb(1.0, .92, .78) * (.9 * amount * (1.0 - amount));
}

V3 motionPixel(SOURCE int px, int py, Motion m) {
    float cx = float(m.width) * .5 - .5, cy = float(m.height) * .5 - .5;
    float x = cx + (float(px) - cx) / m.zoom + m.moveX * float(m.width);
    float y = cy + (float(py) - cy) / m.zoom + m.moveY * float(m.height);
    V3 c;
    if (m.kind == 1) c = zoomJoin(PASS x, y, m);
    else if (m.kind == 2) c = whipJoin(PASS x, y, m);
    else if (m.kind == 3) c = slideJoin(PASS x, y, m);
    else if (m.kind == 4) c = burnJoin(PASS x, y, m);
    else if (m.kind == 5) c = glitchJoin(PASS x, y, m);
    else if (m.kind == 6) c = maskJoin(PASS x, y, m);
    else c = pick(PASS 0, x, y, m.width, m.height);
    return c + (gray(1.0) - c) * m.flash;
}
`;
