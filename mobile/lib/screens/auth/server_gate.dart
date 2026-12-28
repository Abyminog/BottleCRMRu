import 'package:flutter/material.dart';
import 'package:lucide_icons_flutter/lucide_icons.dart';

import '../../config/server_origin.dart';
import '../../core/theme/theme.dart';
import '../../services/server_connection.dart';

/// Mount a fresh router and provider scope only after the server is ready.
class ServerGate extends StatefulWidget {
  const ServerGate({
    super.key,
    required this.connection,
    required this.activate,
    required this.disconnect,
    required this.child,
  });

  final ServerConnection connection;
  final Future<void> Function(String) activate;
  final VoidCallback disconnect;
  final Widget child;

  static VoidCallback? changeServer(BuildContext context) =>
      context.findAncestorStateOfType<_ServerGateState>()?._change;

  @override
  State<ServerGate> createState() => _ServerGateState();
}

class _ServerGateState extends State<ServerGate> {
  final _address = TextEditingController();
  bool _busy = true;
  bool _ready = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _restore();
  }

  @override
  void dispose() {
    _address.dispose();
    super.dispose();
  }

  Future<void> _restore() async {
    try {
      final saved = await widget.connection.savedOrigin();
      if (!mounted) return;
      if (saved != null) {
        _address.text = saved;
        await _connect();
        return;
      }
    } catch (_) {
      if (!mounted) return;
      _error = 'Cannot read the saved server. Unlock the device and retry.';
    }
    setState(() => _busy = false);
  }

  void _change() {
    widget.disconnect();
    setState(() {
      _error = null;
      _ready = false;
    });
  }

  Future<void> _connect() async {
    final origin = serverOrigin(_address.text);
    if (origin == null) {
      setState(() {
        _busy = false;
        _error = 'Enter an HTTPS address without a path, query or credentials.';
      });
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final checked = await widget.connection.connect(origin);
      if (!mounted) return;
      try {
        await widget.activate(checked);
      } catch (_) {
        widget.disconnect();
        rethrow;
      }
      if (!mounted) return;
      _address.text = checked;
      _ready = true;
    } catch (_) {
      _error =
          'Could not connect. Check the API address, certificate and network, then retry.';
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_ready) return widget.child;
    return MaterialApp(
      key: const ValueKey('server-picker'),
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light,
      home: Scaffold(
        backgroundColor: AppColors.surface,
        body: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(LucideIcons.server,
                        size: 44, color: AppColors.primary600),
                    const SizedBox(height: 24),
                    Text('Connect to BottleCRM', style: AppTypography.h1),
                    const SizedBox(height: 12),
                    Text(
                      'Use the API address supplied by your administrator. '
                      'Only connect to a server you trust.',
                      style: AppTypography.body
                          .copyWith(color: AppColors.textSecondary),
                    ),
                    const SizedBox(height: 24),
                    TextField(
                      controller: _address,
                      enabled: !_busy,
                      keyboardType: TextInputType.url,
                      autocorrect: false,
                      enableSuggestions: false,
                      textInputAction: TextInputAction.done,
                      onSubmitted: (_) {
                        if (!_busy) _connect();
                      },
                      decoration: InputDecoration(
                        labelText: 'Server address',
                        hintText: 'https://api.example.com',
                        errorText: _error,
                        errorMaxLines: 5,
                        border: const OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 20),
                    FilledButton(
                      style: FilledButton.styleFrom(
                          minimumSize: const Size(0, 52)),
                      onPressed: _busy ? null : _connect,
                      child: Text(_busy ? 'Checking server…' : 'Connect'),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
