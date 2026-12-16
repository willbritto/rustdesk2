import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

// VSP1 reconstructs a single MSI in a caller-owned staging directory.
// It cannot install or execute software. The caller must separately verify
// Authenticode and the expected release hash before offering the result.
Future<void> reconstructViewScreenMsi(File base, File delta, File output,
    int expectedSize, String expectedHash) async {
  const maxSize = 200 * 1024 * 1024;
  final baseSize = await base.length();
  final deltaSize = await delta.length();
  if (baseSize <= 0 || baseSize > maxSize || deltaSize < 76 ||
      deltaSize > maxSize || expectedSize <= 0 || expectedSize > maxSize) {
    throw const FormatException('Tamanho inválido');
  }
  final b = await base.open();
  try {
    final d = await delta.open();
    try {
      final o = await output.open(mode: FileMode.write);
      try {
        Future<Uint8List> exact(RandomAccessFile f, int n) async {
          final bytes = await f.read(n);
          if (bytes.length != n) throw const FormatException('Patch incompleto');
          return bytes;
        }
        int u32(Uint8List bytes, int offset) =>
            ByteData.sublistView(bytes).getUint32(offset, Endian.little);
        String hex(Iterable<int> bytes) =>
            bytes.map((v) => v.toRadixString(16).padLeft(2, '0')).join();
        final header = await exact(d, 76);
        if (String.fromCharCodes(header.sublist(0, 4)) != 'VSP1' ||
            u32(header, 4) != baseSize || u32(header, 8) != expectedSize ||
            hex(header.sublist(44, 76)) != expectedHash ||
            (await sha256.bind(base.openRead()).first).toString() !=
                hex(header.sublist(12, 44))) {
          throw const FormatException('Base ou destino incompatível');
        }
        var written = 0;
        var records = 0;
        while (await d.position() < deltaSize) {
          if (++records > 200000) throw const FormatException('Patch inválido');
          final record = await exact(d, 5);
          final length = u32(record, 1);
          if (length == 0 || length > expectedSize - written) {
            throw const FormatException('Tamanho de bloco inválido');
          }
          RandomAccessFile source;
          if (record[0] == 0) {
            final offset = u32(await exact(d, 4), 0);
            if (offset + length > baseSize) throw const FormatException('Bloco fora da base');
            await b.setPosition(offset);
            source = b;
          } else if (record[0] == 1) {
            if ((await d.position()) + length > deltaSize) {
              throw const FormatException('Bloco truncado');
            }
            source = d;
          } else {
            throw const FormatException('Tipo de bloco inválido');
          }
          var left = length;
          while (left > 0) {
            final n = left > 65536 ? 65536 : left;
            await o.writeFrom(await exact(source, n));
            left -= n;
          }
          written += length;
        }
        if (written != expectedSize) throw const FormatException('MSI incompleto');
        await o.flush();
      } finally {
        await o.close();
      }
    } finally {
      await d.close();
    }
  } finally {
    await b.close();
  }
  if ((await sha256.bind(output.openRead()).first).toString() != expectedHash) {
    throw const FormatException('Hash final inválido');
  }
}
