/* Offline lossless catalog decoder. The gzip inflater is bundled locally. */
(function (root) {
  'use strict';
  const LIMIT = 10000000;
  let lastInfo = null;
  function requireThat(condition, message) {
    if (!condition) throw new Error('内嵌数据校验失败：' + message);
  }
  function uint32(bytes, offset) {
    return (bytes[offset] | bytes[offset + 1] << 8 | bytes[offset + 2] << 16 | bytes[offset + 3] << 24) >>> 0;
  }
  // The gzip checksum also protects the fallback on file:// browsers without
  // Web Crypto. Where available, SHA-256 additionally checks the build digest.
  function crc32(bytes) {
    let crc = 0xffffffff;
    for (const byte of bytes) {
      crc ^= byte;
      for (let bit = 0; bit < 8; bit++) crc = crc >>> 1 ^ (crc & 1 ? 0xedb88320 : 0);
    }
    return (crc ^ 0xffffffff) >>> 0;
  }
  async function decode(envelope, options) {
    lastInfo = null;
    requireThat(envelope && envelope.schema_version === 1 && envelope.encoding === 'gzip-base64', '封装版本或编码不受支持');
    const size = envelope.raw_bytes, zippedSize = envelope.gzip_bytes, encoded = envelope.payload;
    requireThat(Number.isInteger(size) && size > 0 && size < LIMIT, '原始字节数越界');
    requireThat(Number.isInteger(zippedSize) && zippedSize >= 18 && zippedSize < LIMIT, '压缩字节数越界');
    requireThat(typeof envelope.sha256 === 'string' && /^[a-f0-9]{64}$/.test(envelope.sha256), '缺少构建摘要');
    requireThat(typeof encoded === 'string' && encoded.length === Math.ceil(zippedSize / 3) * 4 && /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(encoded), 'Base64 格式不正确');
    let binary;
    try { binary = atob(encoded); } catch (_) { throw new Error('内嵌数据校验失败：无法读取 Base64'); }
    requireThat(binary.length === zippedSize && btoa(binary) === encoded, 'Base64 长度或规范形式不一致');
    const compressed = Uint8Array.from(binary, function (char) { return char.charCodeAt(0); });
    requireThat(compressed[0] === 31 && compressed[1] === 139 && compressed[2] === 8 && compressed[3] === 0, '不是本文件支持的 gzip 数据');
    requireThat(uint32(compressed, compressed.length - 4) === size, 'gzip 原始长度不一致');
    const output = new Uint8Array(size);
    let position = 0;
    const append = function (chunk) {
      requireThat(chunk instanceof Uint8Array && position + chunk.length <= size, '解压结果超出声明长度');
      output.set(chunk, position); position += chunk.length;
    };
    const native = !(options && options.forceFallback) && typeof root.DecompressionStream === 'function';
    if (native) {
      const stream = new Blob([compressed]).stream().pipeThrough(new root.DecompressionStream('gzip'));
      const reader = stream.getReader();
      try {
        while (true) {
          const chunk = await reader.read();
          if (chunk.done) break;
          append(chunk.value);
        }
      } catch (error) {
        await reader.cancel().catch(function () {});
        throw new Error('内嵌 gzip 数据无法解压：' + error.message);
      } finally { reader.releaseLock(); }
    } else {
      requireThat(root.pako && typeof root.pako.Inflate === 'function', '内置解压器不可用');
      const inflater = new root.pako.Inflate({ windowBits: 31, chunkSize: 32768 });
      inflater.onData = append;
      inflater.push(compressed, true);
      requireThat(!inflater.err && inflater.ended, 'gzip 回退解压失败：' + (inflater.msg || '数据不完整'));
      requireThat(inflater.strm.avail_in === 0, 'gzip 结尾有多余数据');
    }
    requireThat(position === size, '解压字节数与声明不符');
    requireThat(crc32(output) === uint32(compressed, compressed.length - 8), 'gzip CRC 校验不符');
    let shaVerified = false;
    if (root.crypto && root.crypto.subtle) {
      const digest = new Uint8Array(await root.crypto.subtle.digest('SHA-256', output));
      const actual = Array.from(digest, function (byte) { return byte.toString(16).padStart(2, '0'); }).join('');
      requireThat(actual === envelope.sha256, 'SHA-256 构建摘要不一致');
      shaVerified = true;
    }
    let catalog;
    try { catalog = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(output)); }
    catch (_) { throw new Error('内嵌数据校验失败：不是完整的 UTF-8 案例 JSON'); }
    requireThat(catalog && Array.isArray(catalog.cases) && catalog.cases.length > 0, '案例目录为空');
    const ids = new Set();
    for (const item of catalog.cases) {
      requireThat(item && typeof item.id === 'string' && item.id && !ids.has(item.id) && typeof item.title === 'string', '案例标识重复或缺失');
      requireThat(item.kind === 'linkage' ? !!item.model : item.kind === 'cam' && !!item.config, '案例模型缺失');
      ids.add(item.id);
    }
    lastInfo = Object.freeze({ decoder: native ? 'native-gzip' : 'pako-gzip', rawBytes: size,
      gzipBytes: zippedSize, base64Bytes: encoded.length, sha256Verified: shaVerified, crc32Verified: true });
    return catalog;
  }
  root.ReviewData = Object.freeze({ decode: decode, getInfo: function () { return lastInfo; } });
})(typeof globalThis !== 'undefined' ? globalThis : window);
