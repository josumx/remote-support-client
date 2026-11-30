import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_hbb/common.dart';
import 'package:flutter_hbb/desktop/pages/connection_page.dart';
import 'package:flutter_hbb/models/platform_model.dart';
import 'package:get/get.dart';

/// Insist host edition (insist/EDICIONES.md): the signed profile forces
/// `host-activation = Y`, and the main window only shows the activation state.
bool isHostEdition() => bind.mainGetOptionSync(key: 'host-activation') == 'Y';

/// Main window content of the host edition: no password, settings, login or
/// address book.
class HostHomePanel extends StatefulWidget {
  const HostHomePanel({Key? key, this.onChanged}) : super(key: key);

  /// Called when the content changes size (status or code changed).
  final VoidCallback? onChanged;

  @override
  State<HostHomePanel> createState() => _HostHomePanelState();
}

class _HostHomePanelState extends State<HostHomePanel> {
  Timer? _timer;
  var _status = '';
  var _code = '';

  @override
  void initState() {
    super.initState();
    _timer = periodic_immediate(const Duration(seconds: 1), () async {
      final status = await bind.mainGetOption(key: 'host-activation-status');
      final code = await bind.mainGetOption(key: 'host-activation-code');
      if (!mounted || (status == _status && code == _code)) {
        return;
      }
      setState(() {
        _status = status;
        _code = code;
      });
      widget.onChanged?.call();
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final List<Widget> children;
    switch (_status) {
      case 'approved':
        children = [
          _label(context, translate('ID')),
          _buildId(),
          const Divider(),
          const OnlineStatusWidget(),
        ];
        break;
      case 'pending':
        children = [
          _label(context, translate('Activation code')),
          _buildCode(),
          Text(translate('host-activation-pending-tip')),
        ];
        break;
      case 'rejected':
      case 'revoked':
        children = [
          Text(
            translate('host-activation-$_status-tip'),
            style: const TextStyle(color: Colors.red),
          ),
          if (_code.isNotEmpty) ...[
            const SizedBox(height: 12),
            _label(context, translate('Activation code')),
            _buildCode(),
          ],
        ];
        break;
      default:
        children = [Text(translate('host-activation-waiting-tip'))];
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Align(alignment: Alignment.center, child: loadLogo()),
        ...children,
      ],
    ).paddingSymmetric(horizontal: 20, vertical: 12);
  }

  Widget _label(BuildContext context, String text) {
    return Text(
      text,
      style: TextStyle(
          fontSize: 14,
          color: Theme.of(context)
              .textTheme
              .titleLarge
              ?.color
              ?.withOpacity(0.5)),
    );
  }

  Widget _buildCode() {
    return SelectableText(
      _code,
      style: const TextStyle(
          fontSize: 30, fontWeight: FontWeight.bold, letterSpacing: 2),
    ).marginSymmetric(vertical: 8);
  }

  Widget _buildId() {
    final serverId = gFFI.serverModel.serverId;
    return ValueListenableBuilder<TextEditingValue>(
      valueListenable: serverId,
      builder: (context, value, _) => Row(
        children: [
          Expanded(
            child: SelectableText(
              value.text,
              style: const TextStyle(fontSize: 26),
            ),
          ),
          IconButton(
            icon: const Icon(Icons.copy),
            onPressed: () {
              Clipboard.setData(ClipboardData(text: value.text));
              showToast(translate('Copied'));
            },
          ),
        ],
      ),
    ).marginSymmetric(vertical: 8);
  }
}
