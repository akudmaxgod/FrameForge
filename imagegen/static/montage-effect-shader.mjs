/* The fragment body runs in both WebGL and CUDA. Keep adapter-specific sampling outside it. */
export const EFFECT_SHADER = String.raw`
struct Effects {
    float film, filmFrame, crt, vhs, light, sepia, monochrome, sovietFilm;
    float cut;
    int frame, width, height;
};

float sat(float v) { return min(1.0, max(0.0, v)); }
float ramp(float a, float b, float v) {
    float t = sat((v - a) / (b - a));
    return t * t * (3.0 - 2.0 * t);
}
float square(float v) { return v * v; }
uint grainHash(int x, int y, int frame) {
    uint n = uint(x) * 374761393u + uint(y) * 668265263u + uint(frame) * 2246822519u;
    n = (n ^ (n >> 13u)) * 1274126177u;
    return n ^ (n >> 16u);
}
float noise(int x, int y, int frame) { return float(grainHash(x, y, frame) & 65535u) / 65535.0; }
float wave(int frame, int period) {
    int remainder = frame % period;
    return ramp(0.0, 1.0, 1.0 - absf(2.0 * float(remainder) / float(period) - 1.0));
}
float luma(V3 color) { return color.x * .299 + color.y * .587 + color.z * .114; }
V3 gray(float value) { return rgb(value, value, value); }
V3 mixColor(V3 color, V3 target, float amount) { return color + (target - color) * amount; }
int pixelShift(float value) { return int(floor(value + .5001)); }

// Fixed-point CRT geometry prevents a subpixel rounding difference across WebGL and CUDA
// from choosing different source pixels at the edge of the curved screen.
// Screen coordinates use 1024 units per half-screen, amplitudes use 64 units per pixel.
int screenCoord(float coord) { return int(coord * 2048.0 + .5002) - 1024; }
int screenShift(int coordinate, int radial, int amplitude) {
    int offset = ((coordinate < 0 ? -coordinate : coordinate) * radial / 1024) * amplitude;
    int shift = (offset + 32768) / 65536;
    return coordinate < 0 ? -shift : shift;
}

float windowEdge(float x, float y, float edge, float radius, float feather) {
    float dx = max(0.0, absf(x) - (1.0 - edge - radius));
    float dy = max(0.0, absf(y) - (1.0 - edge - radius));
    return ramp(radius - feather, radius + feather, sqrt(dx * dx + dy * dy));
}

float filmGrain(int x, int y, int frame, float scale) {
    float step = max(1.0, floor(2.0 * scale + .5));
    float inverseStep = 1.0 / step;
    float gx = (float(x) + float(frame % 3)) * inverseStep;
    float gy = (float(y) + float((frame / 3) % 3)) * inverseStep;
    int col = int(gx), row = int(gy);
    float u = gx - float(col), v = gy - float(row);
    float a = noise(col, row, frame);
    float b = noise(col, row + 1, frame);
    a += (noise(col + 1, row, frame) - a) * u;
    b += (noise(col + 1, row + 1, frame) - b) * u;
    return a + (b - a) * v - .5;
}

float filmDebris(int x, int y, int frame, float scale) {
    float tile = max(14.0, floor(44.0 * scale + .5));
    float inverseTile = 1.0 / tile;
    float gx = float(x) * inverseTile, gy = float(y) * inverseTile;
    int col = int(gx), row = int(gy);
    // Two-frame cells have independently jittered positions, shapes, sizes and polarities.
    uint stamp = grainHash(col, row, (frame + (col % 2)) / 2 + 159);
    float density = float(stamp & 255u);
    if (density < 211.0) return 0.0;
    float cx = .25 + float((stamp >> 8u) & 63u) / 126.0;
    float cy = .27 + float((stamp >> 14u) & 63u) / 137.0;
    float dx = gx - float(col) - cx, dy = gy - float(row) - cy;
    float size = float((stamp >> 20u) & 31u) / 31.0;
    float blemish;
    if (density > 250.0) {
        float lean = (float((stamp >> 26u) & 31u) / 31.0 - .5) * 1.8;
        float hair = dx - lean * dy - 1.5 * dy * dy;
        blemish = (1.0 - ramp(.008, .027, absf(hair))) * (1.0 - ramp(.14, .25, absf(dy)));
    } else {
        float radius = .025 + .080 * size;
        float oval = square(dx) + square(dy * (1.2 + size));
        blemish = 1.0 - ramp(.16, 1.0, oval / square(radius));
    }
    return blemish * ((stamp & 2147483648u) != 0u ? -.48 : .37);
}

V3 montagePixel(SOURCE int x, int y, Effects fx) {
    float u = (float(x) + .5) / float(fx.width);
    float v = (float(y) + .5) / float(fx.height);
    float dx = 2.0 * u - 1.0, dy = 2.0 * v - 1.0;
    float edge = dx * dx + dy * dy;
    float scale = max(.25, min(float(fx.width) / 1280.0, float(fx.height) / 720.0));
    int sx = x, sy = y;
    float tracking = 0.0, head = 0.0, dropout = 0.0;
    int crtShift = 0;

    if (fx.film > 0.0) {
        sx += pixelShift((noise(3, 2, fx.frame) - .5) * fx.film * 8.0 * scale);
        sy += pixelShift((noise(4, 9, fx.frame) - .5) * fx.film * 6.0 * scale);
    }
    if (fx.crt > 0.0) {
        int cx = screenCoord(u), cy = screenCoord(v);
        int radial = (cx * cx + cy * cy + 512) / 1024;
        int level = pixelShift(100.0 * fx.crt);
        sx += screenShift(cx, radial, (fx.width * 1664 * level + 50000) / 100000);
        sy += screenShift(cy, radial, (fx.height * 1664 * level + 50000) / 100000);
        crtShift = screenShift(cx, radial, pixelShift(352.0 * fx.crt * scale));
        dropout = ramp(.92, .994, noise(8, 14, fx.frame)) *
            (1.0 - ramp(.004, .028, absf(v - noise(27, 5, fx.frame))));
        sx += pixelShift((noise(y, 2, fx.frame) - .42) * dropout * 42.0 * fx.crt * scale);
    }
    if (fx.vhs > 0.0) {
        float sweep = .06 + .88 * float(fx.frame % 108) / 107.0;
        tracking = 1.0 - ramp(.010, .044, absf(v - sweep));
        head = ramp(.91, .955, v);
        float lineNoise = noise(y, 7, fx.frame) - .5;
        float sway = wave(fx.frame + y / 3, 61) - .5;
        sx += pixelShift((sway * 8.0 + lineNoise * (5.0 + 53.0 * tracking + 46.0 * head) +
            head * 8.0) * fx.vhs * scale);
    }

    V3 c = readPixel(PASS sx, sy, fx.width, fx.height);
    float signal = luma(c);
    if (crtShift != 0) {
        c.x = readPixel(PASS sx + crtShift, sy, fx.width, fx.height).x;
        c.z = readPixel(PASS sx - crtShift, sy, fx.width, fx.height).z;
    }
    if (fx.vhs > 0.0) {
        // Reconstruct the luminance signal at around a third of the horizontal resolution.
        int step = max(2, pixelShift(2.0 * scale));
        float inverseStep = 1.0 / float(step);
        int gridX = int(floor(float(sx) * inverseStep + .0001)) * step;
        float a = luma(readPixel(PASS gridX - step, sy, fx.width, fx.height));
        float b = luma(readPixel(PASS gridX + 2 * step, sy, fx.width, fx.height));
        float soft = a + (b - a) * (float(sx - gridX + step) * (inverseStep / 3.0));
        float ySignal = .46 * signal + .54 * soft;
        int spread = max(2, pixelShift(9.0 * scale));
        V3 left = readPixel(PASS sx - spread, sy, fx.width, fx.height);
        V3 right = readPixel(PASS sx + spread, sy, fx.width, fx.height);
        V3 smear = ((left - gray(luma(left))) * .65 + (right - gray(luma(right))) * .35) * 1.33;
        c = mixColor(c, gray(ySignal * 1.05 + .027) + smear, fx.vhs);
    }
    if (fx.film > 0.0) {
        float flicker = .99 + .12 * (noise(16, 1, fx.frame) - .5) + .042 * (wave(fx.frame, 15) - .5);
        float l = luma(c);
        V3 aged = mixColor(c, gray(l), .30) * rgb(.870, .805, .715) * flicker + rgb(.084, .079, .074);
        float grain = filmGrain(x, y, fx.frame, scale) * (.18 + .20 * sat(4.0 * l * (1.0 - l)));
        int scratchRun = fx.frame / 13;
        float position = .09 + .82 * noise(33, 4, scratchRun);
        position += (float(fx.frame % 13) - 6.0) * .00019;
        float scratch = (1.0 - ramp(.00045, .0016, absf(u - position + .0006 * dy))) *
            ramp(.01, .15, v) * (1.0 - ramp(.71, .995, v)) *
            (.12 + .11 * noise(3, y / 18, scratchRun));
        c = mixColor(c, aged + gray(grain + filmDebris(x, y, fx.frame, scale) + scratch), fx.film);
    }
    float sovietShade = 0.0;
    if (fx.sovietFilm > 0.0) {
        float l = luma(c);
        V3 stock = mixColor(c, gray(l), .53) * rgb(.83, .84, .74);
        V3 tint = mixColor(rgb(.046, .064, .069), rgb(.112, .104, .057), l);
        float texture = (noise(x, y, fx.frame + 19) - .5) * .036;
        float vignette = .22 * ramp(.40, 1.95, edge);
        c = mixColor(c, (stock + tint + gray(texture)) * (1.0 - vignette), fx.sovietFilm);
        sovietShade = vignette * fx.sovietFilm;
    }
    if (fx.sepia > 0.0) {
        c = mixColor(c, gray(luma(c)) * rgb(1.14, .91, .65) + rgb(.032, .018, .012), fx.sepia);
    }
    if (fx.monochrome > 0.0) c = mixColor(c, gray(luma(c)), fx.monochrome);

    if (fx.crt > 0.0 || fx.light > 0.0) {
        int radius = max(1, pixelShift(11.0 * scale));
        float neighbors = (luma(readPixel(PASS sx - radius, sy, fx.width, fx.height)) +
            luma(readPixel(PASS sx + radius, sy, fx.width, fx.height)) +
            luma(readPixel(PASS sx, sy - radius, fx.width, fx.height)) +
            luma(readPixel(PASS sx, sy + radius, fx.width, fx.height))) * .25;
        float halo = ramp(.39, .83, neighbors * .78 + signal * .22);
        if (fx.crt > 0.0) {
            c = c + (gray(1.0) - c) * rgb(.73, 1.0, .82) * (.21 * halo * fx.crt);
        }
        if (fx.light > 0.0) {
            float travel = wave(fx.frame + 19, 139);
            float swell = wave(fx.frame + 43, 187);
            float left = 1.0 - ramp(.01, 1.0,
                square((u - (.02 + .26 * travel)) * (2.0 + .64 * swell)) +
                square((v - (.21 + .53 * swell)) * (1.25 + .64 * travel)));
            float right = 1.0 - ramp(.02, 1.0,
                square((u - (.97 - .18 * swell)) * (2.62 - .72 * travel)) +
                square((v - (.79 - .58 * travel)) * (1.68 + .38 * swell)));
            V3 leaks = rgb(1.0, .42 + .24 * travel, .13) * (left * left * (.47 + .21 * swell)) +
                rgb(1.0, .28 + .28 * swell, .26) * (right * right * .44);
            V3 flash = rgb(1.0, .76, .48) * min(.76, halo * .42 + .58 * fx.cut);
            V3 glow = leaks + (gray(1.0) - leaks) * flash;
            c = c + (gray(1.0) - c) * glow * fx.light;
        }
    }
    if (fx.vhs > 0.0) {
        float snow = noise(x / 3, y, fx.frame + 37) - .5;
        float stripe = noise(5, y, fx.frame + 81) - .5;
        float interference = snow * (.061 + tracking * .20 + head * .24) +
            (stripe * .19 + .044) * (tracking + head) + tracking * .046;
        c = c + gray(interference * fx.vhs);
    }

    float shade = .33 * ramp(.28, 1.87, edge) * fx.film;
    if (fx.crt > 0.0) {
        int period = max(3, pixelShift(4.0 * scale));
        float cycle = float(y) * (1.0 / float(period));
        float line = max(0.0, cycle - floor(cycle + .0001));
        float scan = .255 - .225 * ramp(0.0, 1.0, 1.0 - absf(2.0 * line - 1.0));
        float snow = (noise(x, y, fx.frame + 41) - .5) * (.083 + dropout * .44);
        c = c * (1.0 - fx.crt * scan * (1.0 - .23 * fx.vhs)) + gray(snow * fx.crt);
        float bezel = windowEdge(dx, dy, .038, .185, .028);
        shade = max(shade, fx.crt * max(.20 * ramp(.34, 1.86, edge), .98 * bezel));
    }
    if (fx.filmFrame > 0.0) {
        float corners = windowEdge(dx, dy, .015, .216, .031);
        float side = max(absf(dx), absf(dy));
        float irregularity = .014 * (1.0 - square(2.0 * (u + v) - 2.0));
        float vignette = .43 * ramp(.26, 1.86, edge) + .34 * ramp(.69, 1.016, side + irregularity);
        shade = max(shade, fx.filmFrame * max(vignette, .994 * corners));
    }
    // Several edge treatments share one mask so the middle distance is not shaded twice.
    return c * (1.0 - max(0.0, shade - sovietShade) / (1.0 - sovietShade));
}
`;
