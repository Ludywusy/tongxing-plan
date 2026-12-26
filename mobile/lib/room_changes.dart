part of 'online_room.dart';

const _eventNames = {'rain': '降雨', 'closure': '闭馆', 'delay': '交通延误'};

// Resolve only a matching segment. A later plan may no longer contain
// the original leg, so never substitute a neighbouring stop by index.
String _eventReason(JsonMap change, JsonMap? plan) {
  final event = change['event'] as JsonMap?;
  final reason = change['reason'] as String;
  if (event?['type'] != 'delay') return reason;
  final code = event?['segment_id'];
  if (code is! String || code.isEmpty || !reason.startsWith('$code ')) {
    return reason;
  }
  final matches = plan == null
      ? <JsonMap>[]
      : _timeline(plan)
          .where((r) => r['kind'] == 'transit' && r['segment_id'] == code)
          .toList();
  final segment = matches.length == 1 ? matches.single : null;
  final name = segment?['display_name'];
  final mode = segment?['mode'] ?? segment?['transport'];
  final label = name is String && name.trim().isNotEmpty
      ? [
          if (mode is String && mode.isNotEmpty) transportDisplayName(mode),
          name.trim()
        ].join(' · ')
      : '所选路段';
  return '$label ${reason.substring(code.length + 1)}';
}

String? _eventWhen(JsonMap event) {
  final source = event['source'];
  final window = event['window'];
  final mock = source is JsonMap && source['type'] == 'simulated';
  final received = source is JsonMap ? source['retrieved_at'] : null;
  final start = window is JsonMap ? window['start'] : null;
  final end = window is JsonMap ? window['end'] : null;
  final parts = <String>[];
  if (received is String) {
    try {
      parts.add(
          '${mock ? "模拟消息" : "消息"} · ${RoomTime.format(RoomTime.parse(received))} 收到');
    } on FormatException {
      // Old events may have no timezone. Do not use the device's clock.
    }
  }
  if (start is String && end is String) {
    try {
      final first = RoomTime.parse(start);
      final last = RoomTime.parse(end);
      if (last.isAfter(first)) {
        final s = RoomTime.toWallTime(first);
        final t = RoomTime.toWallTime(last);
        final sameDay =
            s.year == t.year && s.month == t.month && s.day == t.day;
        parts.add(
            '影响 ${sameDay ? _clock(start) : RoomTime.format(first)}–${sameDay ? _clock(end) : RoomTime.format(last)}');
      }
    } on FormatException {
      // The reason can still be displayed without a usable event window.
    }
  }
  if (parts.isEmpty) return mock ? '模拟消息 · 时间未提供' : null;
  if (mock && !parts.first.startsWith('模拟')) parts.insert(0, '模拟消息');
  return '${parts.join(" · ")}（北京时间）';
}

Future<void> _previewChange(
  BuildContext context,
  JsonMap plan,
  _RunTask run,
) async {
  final event = await showDialog<JsonMap>(
    context: context,
    builder: (_) => _EventDialog(plan: plan),
  );
  if (event == null || !context.mounted) return;
  await run((post) async {
    final result = await post(RoomOperation.previewChange, {
      'base_version': plan['version'],
      'event': event,
    });
    final preview = result['preview'] as JsonMap;
    if (preview['can_apply'] != true && context.mounted) {
      await showDialog<void>(
        context: context,
        builder: (dialog) => AlertDialog(
          scrollable: true,
          title: const Text('保留原行程'),
          content: Text(_eventReason({...preview, 'event': event}, plan)),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialog),
              child: const Text('知道了'),
            ),
          ],
        ),
      );
    }
  }, refresh: true);
}

class _EventDialog extends StatefulWidget {
  const _EventDialog({required this.plan});
  final JsonMap plan;
  @override
  State<_EventDialog> createState() => _EventDialogState();
}

class _EventDialogState extends State<_EventDialog> {
  String type = 'rain';
  JsonMap? target;
  final delay = TextEditingController(text: '10');
  late final departure = RoomTime.parse(widget.plan['window']['start']);
  late DateTime trigger = departure.subtract(const Duration(minutes: 10));
  late DateTime start = departure.add(const Duration(minutes: 20));
  late DateTime end = start.add(const Duration(minutes: 70));

  List<JsonMap> get options => _timeline(widget.plan)
      .where(
        (r) => type == 'closure'
            ? r['kind'] == 'activity' && r['place_id'] != null
            : r['kind'] == 'transit' && r['segment_id'] != null,
      )
      .toList();

  @override
  void dispose() {
    delay.dispose();
    super.dispose();
  }

  void _select(JsonMap? row) {
    target = row;
    start = row == null
        ? departure.add(const Duration(minutes: 20))
        : RoomTime.parse(row['start']);
    end = row == null
        ? start.add(const Duration(minutes: 70))
        : RoomTime.parse(row['end']);
  }

  Widget _time(String label, DateTime value, ValueChanged<DateTime> update) {
    final wall = RoomTime.toWallTime(value);
    return InkWell(
      onTap: () async {
        final choice = await showTimePicker(
          context: context,
          helpText: label,
          initialTime: TimeOfDay(hour: wall.hour, minute: wall.minute),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(
              context,
            ).copyWith(alwaysUse24HourFormat: true),
            child: child!,
          ),
        );
        if (choice == null || !mounted) return;
        setState(
          () => update(
            RoomTime.fromWallTime(
              DateTime.utc(
                wall.year,
                wall.month,
                wall.day,
                choice.hour,
                choice.minute,
              ),
            ),
          ),
        );
      },
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 10),
        child: Row(
          children: [
            Expanded(child: Text(label)),
            Text(_clock(RoomTime.toIso8601(value))),
            const SizedBox(width: 6),
            const Icon(Icons.schedule, size: 17),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final minutes = int.tryParse(delay.text) ?? 0;
    final error = type != 'rain' && target == null
        ? '当前行程没有可选的地点或路段。'
        : !end.isAfter(start)
            ? '结束时间须晚于开始时间。'
            : type == 'delay' && (minutes < 1 || minutes > 1440)
                ? '请输入 1 至 1440 分钟。'
                : null;
    return AlertDialog(
      scrollable: true,
      title: const Text('模拟行程变更'),
      content: SizedBox(
        width: 360,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '${_dateOnly(RoomTime.toWallTime(departure))} · 北京时间\n模拟收到消息时，已开始的路段不能改写。',
              style: _factLabel,
            ),
            Wrap(
              spacing: 6,
              children: [
                for (final e in _eventNames.entries)
                  ChoiceChip(
                    label: Text(e.value),
                    selected: type == e.key,
                    showCheckmark: false,
                    onSelected: (_) => setState(() {
                      type = e.key;
                      _select(type == 'rain' ? null : options.firstOrNull);
                    }),
                  ),
              ],
            ),
            if (target != null)
              DropdownButton<JsonMap>(
                isExpanded: true,
                value: target,
                items: [
                  for (final row in options)
                    DropdownMenuItem(
                      value: row,
                      child: Text(
                        row['display_name'],
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                ],
                onChanged: (row) => setState(() => _select(row)),
              ),
            if (type == 'delay')
              TextField(
                controller: delay,
                onChanged: (_) => setState(() {}),
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                decoration: const InputDecoration(labelText: '延误分钟数'),
              ),
            _time('模拟收到消息', trigger, (v) => trigger = v),
            _time('影响开始', start, (v) => start = v),
            _time('影响结束', end, (v) => end = v),
            if (error != null)
              Text(
                error,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('取消'),
        ),
        FilledButton(
          onPressed: error != null
              ? null
              : () => Navigator.pop(context, <String, dynamic>{
                    'event_id': _newIdempotencyKey(),
                    'type': type,
                    'window': {
                      'start': RoomTime.toIso8601(start),
                      'end': RoomTime.toIso8601(end),
                    },
                    'source': {
                      'type': 'simulated',
                      'note': '客户端模拟${_eventNames[type]}',
                      'retrieved_at': RoomTime.toIso8601(trigger),
                    },
                    if (type == 'closure') 'place_id': target!['place_id'],
                    if (type == 'delay') ...{
                      'segment_id': target!['segment_id'],
                      'delay_minutes': minutes,
                    },
                  }),
          child: const Text('预览变更'),
        ),
      ],
    );
  }
}

class _PendingChange extends StatelessWidget {
  const _PendingChange({
    required this.snapshot,
    required this.pending,
    required this.run,
    required this.disabled,
  });
  final RoomSnapshot snapshot;
  final JsonMap pending;
  final _RunTask run;
  final bool disabled;

  Future<void> _decide(BuildContext context, bool apply) async {
    if (apply &&
        !await _ask(
          context,
          '批准变更？',
          '${pending["replacement"]["display_name"]}\n批准后将更新所有成员的执行版，旧版导出预览随即失效。',
          '确认批准',
        )) {
      return;
    }
    if (!context.mounted) return;
    await run((post) async {
      await post(
        apply ? RoomOperation.applyChange : RoomOperation.cancelChange,
        {
          'preview_id': pending['preview_id'],
          'base_version': pending['base_version'],
        },
      );
    }, refresh: true);
  }

  @override
  Widget build(BuildContext context) {
    final suggestion = pending['replacement'] as JsonMap?;
    final owner = snapshot.viewerMemberId == snapshot.organizerMemberId;
    final active = snapshot.execution!.active;
    final modified = (pending['changed_node_ids'] as List).toSet();
    final affected =
        (pending['affected_node_ids'] as List? ?? const []).toSet();
    final related =
        (pending['dependent_node_ids'] as List? ?? const []).toSet();
    final when = _eventWhen(pending['event'] as JsonMap);
    final oldNodes = (active['nodes'] as List).cast<JsonMap>();
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 12),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.amberSoft,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            '${_eventNames[pending["event"]["type"]]}建议 · 尚未生效',
            style: const TextStyle(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 6),
          Text(_eventReason(pending, active)),
          if (when != null) ...[
            const SizedBox(height: 4),
            Text(when, style: _factLabel),
          ],
          if (suggestion != null) ...[
            const Divider(),
            Text(
              suggestion['display_name'],
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
            Text(
              '${_interval(suggestion["window"])} · 全组 ${_candidateMoney(suggestion["team_cost"])}',
            ),
            for (final m in snapshot.members)
              _FactRow(
                label: m.displayName,
                value:
                    '${_candidateMoney(active["cost_per_member"][m.memberId])} → ${_candidateMoney(suggestion["cost_per_member"][m.memberId])}',
              ),
            ExpansionTile(
              title: const Text('对比变更前后'),
              tilePadding: EdgeInsets.zero,
              children: [
                for (final node in oldNodes)
                  _FactRow(
                    label: !modified.contains(node['node_id'])
                        ? '保留'
                        : affected.contains(node['node_id'])
                            ? '直接影响'
                            : related.contains(node['node_id'])
                                ? '连带调整'
                                : '调整',
                    value: node['display_name'] ?? node['node_id'],
                  ),
                const Divider(),
                for (final row in _timeline(suggestion))
                  _FactRow(
                    label: _clock(row['start']),
                    value: row['display_name'],
                  ),
              ],
            ),
          ],
          if (owner && pending['preview_id'] != null)
            Wrap(
              spacing: 8,
              children: [
                OutlinedButton(
                  onPressed: disabled ? null : () => _decide(context, false),
                  child: const Text('取消建议'),
                ),
                if (pending['can_apply'] == true && suggestion != null)
                  FilledButton(
                    onPressed: disabled ? null : () => _decide(context, true),
                    child: const Text('批准变更'),
                  ),
              ],
            )
          else
            const Text('等待发起人处理，当前路线和导出保持不变。'),
        ],
      ),
    );
  }
}

class _ChangeHistory extends StatelessWidget {
  const _ChangeHistory({required this.snapshot, required this.rows});
  final RoomSnapshot snapshot;
  final List<JsonMap> rows;
  @override
  Widget build(BuildContext context) {
    final names = {
      for (final member in snapshot.members)
        member.memberId: member.displayName,
    };
    const states = {'applied': '已批准', 'invalidated': '已失效', 'cancelled': '已取消'};
    return ExpansionTile(
      tilePadding: EdgeInsets.zero,
      title: Text('变更记录（${rows.length}）'),
      children: [
        for (final row in rows.reversed)
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(
              '${_eventNames[row["event"]["type"]]} · ${states[row["status"]]}   ${row["base_version"]} → ${row["result_version"]}',
            ),
            subtitle: Text(
              [
                '${names[row["decided_by"]]} · ${RoomTime.format(RoomTime.parse(row["decided_at"]))}',
                _eventReason(row, snapshot.execution?.active),
                if (_eventWhen(row['event'] as JsonMap) case final info?) info,
                if (row['previous_confirmation']?['mode'] ==
                    'member_confirmation')
                  '原版确认　${(row["previous_confirmation"]["confirmed_member_ids"] as List).map((id) => names[id] ?? id).join("、")}',
              ].join('\n'),
            ),
          ),
      ],
    );
  }
}
