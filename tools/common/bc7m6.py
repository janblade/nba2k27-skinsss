# Minimal BC7 encoder, mode 6 only (one subset, RGBA 7.7.7.7 + p-bit endpoints, 4-bit indices). numpy, vectorised.
# Good enough for smooth data maps (roughness etc.); not tuned for colour art.
import numpy as np

W4 = np.array([0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64], np.int32)

def _blocks(img):  # (H,W,4) uint8 -> (N,16,4) int32, row-major blocks
    h, w, _ = img.shape
    return img.reshape(h // 4, 4, w // 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 4).astype(np.int32)

def _quant_ep(e):  # e (N,4) float 0..255 -> (c7 (N,4), p (N,)) best shared p-bit
    best = None
    for p in (0, 1):
        c7 = np.clip(np.rint((e - p) / 2.0), 0, 127).astype(np.int32)
        v = (c7 << 1) | p
        err = ((v - e) ** 2).sum(1)
        if best is None:
            best = (c7, np.full(len(e), p, np.int32), err)
        else:
            m = err < best[2]
            best = (np.where(m[:, None], c7, best[0]), np.where(m, p, best[1]), np.where(m, err, best[2]))
    return best[0], best[1]

def encode_blocks(px):  # px (N,16,4) int32 -> (N,16) uint8 bytes
    f = px.astype(np.float64)
    mean = f.mean(1, keepdims=True)
    d = f - mean
    cov = np.einsum("nki,nkj->nij", d, d)
    axis = np.ones((len(px), 4)) / 2.0
    for _ in range(8):  # power iteration for the principal axis
        axis = np.einsum("nij,nj->ni", cov, axis)
        nrm = np.linalg.norm(axis, axis=1, keepdims=True)
        axis = np.where(nrm > 1e-9, axis / np.maximum(nrm, 1e-9), np.array([0.5, 0.5, 0.5, 0.5]))
    t = np.einsum("nki,ni->nk", d, axis)
    e0 = mean[:, 0] + axis * t.min(1, keepdims=True)
    e1 = mean[:, 0] + axis * t.max(1, keepdims=True)
    e0 = np.clip(e0, 0, 255); e1 = np.clip(e1, 0, 255)
    c0, p0 = _quant_ep(e0); c1, p1 = _quant_ep(e1)
    v0 = (c0 << 1) | p0[:, None]; v1 = (c1 << 1) | p1[:, None]
    pal = ((64 - W4)[None, :, None] * v0[:, None, :] + W4[None, :, None] * v1[:, None, :] + 32) >> 6  # (N,16,4)
    err = ((px[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(3)  # (N,16px,16pal)
    idx = err.argmin(2).astype(np.int32)
    swap = idx[:, 0] >= 8  # anchor index must have MSB 0
    c0, c1 = np.where(swap[:, None], c1, c0), np.where(swap[:, None], c0, c1)
    p0, p1 = np.where(swap, p1, p0), np.where(swap, p0, p1)
    idx = np.where(swap[:, None], 15 - idx, idx)
    # pack 128 bits LSB-first
    out = np.zeros((len(px), 128), np.uint8)
    pos = 0
    def put(vals, nbits):
        nonlocal pos
        for b in range(nbits):
            out[:, pos + b] = (vals >> b) & 1
        pos += nbits
    put(np.full(len(px), 1 << 6, np.int32), 7)  # mode 6
    for ch in range(4):
        put(c0[:, ch], 7); put(c1[:, ch], 7)
    put(p0, 1); put(p1, 1)
    put(idx[:, 0], 3)
    for k in range(1, 16):
        put(idx[:, k], 4)
    return np.packbits(out.reshape(-1, 16, 8)[:, :, ::-1], axis=2).reshape(-1, 16)

def encode_image(img):  # (H,W,4) uint8, H,W multiple of 4 (or 1/2 -> padded) -> bytes
    h, w, _ = img.shape
    if h < 4 or w < 4:
        img = np.pad(img, ((0, max(0, 4 - h)), (0, max(0, 4 - w)), (0, 0)), mode="edge")
    return encode_blocks(_blocks(img)).tobytes()

def mip_chain(img_f, levels):  # float (H,W,4) 0..255 -> list of uint8 levels (box filter)
    out = []; cur = img_f
    for _ in range(levels):
        out.append(np.clip(np.rint(cur), 0, 255).astype(np.uint8))
        if cur.shape[0] > 1:
            cur = cur.reshape(cur.shape[0] // 2, 2, cur.shape[1] // 2, 2, 4).mean((1, 3))
    return out
