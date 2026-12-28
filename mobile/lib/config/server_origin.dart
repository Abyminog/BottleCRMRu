/// Only an HTTPS origin can be selected. Endpoints always have their own
/// absolute paths. Reject ambiguous input before Uri normalizes it.
String? serverOrigin(String input) {
  final value = input.trim();
  final match = RegExp(
    r'^https://(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::([0-9]{1,5}))?/?$',
    caseSensitive: false,
  ).firstMatch(value);
  if (match == null) return null;
  final host = match[1]!;
  if (!host.startsWith('[')) {
    final label = RegExp(r'^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$');
    final parts = host.split('.');
    if (host.length > 253 || !parts.every(label.hasMatch)) return null;
    if (RegExp(r'^[0-9.]+$').hasMatch(host)) {
      if (parts.length != 4 ||
          parts.any((part) =>
              part.length > 3 ||
              (part.startsWith('0') && part.length > 1) ||
              int.parse(part) > 255)) {
        return null;
      }
    }
  }
  final uri = Uri.tryParse(value);
  if (uri == null || uri.host.isEmpty || uri.port < 1 || uri.port > 65535) {
    return null;
  }
  return uri.origin;
}
