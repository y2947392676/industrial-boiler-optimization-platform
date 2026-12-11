// Decode actual Chromium PNG captures without additional image dependencies.
const assert = require('node:assert/strict');
const zlib = require('node:zlib');
function pixels(buffer) {
  let width, height, channels; const chunks = [];
  assert.equal(buffer.subarray(1, 4).toString(), 'PNG');
  for (let offset = 8; offset < buffer.length;) {
    const length = buffer.readUInt32BE(offset), type = buffer.toString('ascii', offset + 4, offset + 8), data = buffer.subarray(offset + 8, offset + 8 + length);
    if (type === 'IHDR') { width = data.readUInt32BE(0); height = data.readUInt32BE(4); channels = data[9] === 6 ? 4 : data[9] === 2 ? 3 : 0; assert.equal(data[8], 8); assert.equal(data[12], 0); }
    if (type === 'IDAT') chunks.push(data); offset += length + 12;
  }
  assert(channels); const raw = zlib.inflateSync(Buffer.concat(chunks)), stride = width * channels, data = Buffer.alloc(stride * height);
  const paeth = (a, b, c) => { const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c); return pa <= pb && pa <= pc ? a : pb <= pc ? b : c; };
  for (let y = 0; y < height; y++) for (let x = 0; x < stride; x++) {
    const i = y * stride + x, left = x >= channels ? data[i - channels] : 0, up = y ? data[i - stride] : 0, upperLeft = y && x >= channels ? data[i - stride - channels] : 0;
    data[i] = (raw[y * (stride + 1) + x + 1] + [0, left, up, Math.floor((left + up) / 2), paeth(left, up, upperLeft)][raw[y * (stride + 1)]]) & 255;
  }
  return { width, height, channels, data };
}
function difference(a, b) {
  assert.equal(a.width, b.width); assert.equal(a.height, b.height); let changed = 0, absolute = 0;
  for (let i = 0; i < a.width * a.height; i++) { let sum = 0; for (let c = 0; c < 3; c++) sum += Math.abs(a.data[i * a.channels + c] - b.data[i * b.channels + c]); absolute += sum; if (sum > 24) changed++; }
  return { changedFraction: changed / (a.width * a.height), meanChannelDifference: absolute / (a.width * a.height * 3) };
}
function brightFraction(png, threshold = 105) { let bright = 0; for (let i = 0; i < png.width * png.height; i++) if ((png.data[i * png.channels] + png.data[i * png.channels + 1] + png.data[i * png.channels + 2]) / 3 > threshold) bright++; return bright / (png.width * png.height); }
module.exports = { pixels, difference, brightFraction };
