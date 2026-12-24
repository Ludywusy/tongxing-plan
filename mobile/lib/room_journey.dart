part of 'online_room.dart';

typedef JsonMap = Map<String, dynamic>;
typedef _Post = Future<JsonMap> Function(
    RoomOperation operation, JsonMap payload);
typedef _TripTask = Future<void> Function(_Post post);
typedef _RunTask = Future<void> Function(_TripTask task, {bool refresh});

enum RoomOperation {
  extract('preferences/me/extract'),
  lookup('routes/lookup'),
  start('start'),
  previewChange('changes/preview'),
  cancelChange('changes/cancel'),
  applyChange('changes/apply'),
  previewExport('exports/preview'),
  confirmExport('exports/confirm');

  const RoomOperation(this.path);
  final String path;
}

class RoomExecution {
  RoomExecution._(
    this.active,
    this.pending,
    this.history,
    this.organizerApproved,
  );
  final JsonMap active;
  final JsonMap? pending;
  final List<JsonMap> history;
  final bool organizerApproved;

  static RoomExecution? fromSnapshot(JsonMap json) {
    final active = json['active_plan'] as JsonMap?;
    final pending = json['pending_change'] as JsonMap?;
    final running = const {
      'executing',
      'change_pending',
    }.contains(json['phase']);
    if (!running && active == null && pending == null) return null;
    final locked = json['locked_plan'] as JsonMap?;
    if (!running ||
        active == null ||
        locked == null ||
        active['candidate_id'] != locked['candidate_id'] ||
        active['version'] != locked['version'] ||
        (pending != null) != (json['phase'] == 'change_pending') ||
        (pending != null &&
            (pending['base_version'] != active['version'] ||
                pending['candidate_id'] != active['candidate_id']))) {
      throw const FormatException('行程与房间版本不一致，请刷新。');
    }
    return RoomExecution._(
      active,
      pending,
      (json['change_history'] as List? ?? []).cast<JsonMap>(),
      json['confirmation_progress']?['mode'] == 'organizer_change',
    );
  }
}

String _clock(String iso) =>
    RoomTime.format(RoomTime.parse(iso)).split(' ').last;
String _interval(JsonMap window) =>
    '${RoomTime.format(RoomTime.parse(window['start']))} – ${_clock(window['end'])}';
List<JsonMap> _timeline(JsonMap plan) =>
    (plan['route']?['timeline'] as List? ?? plan['nodes'] as List? ?? [])
        .cast<JsonMap>();

Future<bool> _ask(
  BuildContext context,
  String title,
  String detail,
  String action,
) async =>
    await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        scrollable: true,
        title: Text(title),
        content: Text(detail),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialog, false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialog, true),
            child: Text(action),
          ),
        ],
      ),
    ) ??
    false;

class _JourneyPanel extends StatelessWidget {
  const _JourneyPanel({
    required this.snapshot,
    required this.run,
    required this.disabled,
    required this.busy,
  });
  final RoomSnapshot snapshot;
  final _RunTask run;
  final bool disabled;
  final bool busy;
  bool get organizer => snapshot.organizerMemberId == snapshot.viewerMemberId;

  @override
  Widget build(BuildContext context) {
    final execution = snapshot.execution;
    final locked = snapshot.lockedPlan!;
    final active = execution?.active;
    final reference = <String, dynamic>{
      'candidate_id': locked.candidateId,
      'version': locked.version,
    };
    final original = snapshot.candidates
        .where((c) => c['candidate_id'] == locked.candidateId)
        .firstOrNull;
    final name = active?['display_name'] ??
        original?['display_name'] ??
        locked.candidateId;
    final route = active ?? original;
    final costs = (route?['cost_per_member'] as Map?) ?? {};
    final pending = execution?.pending;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (busy && ModalRoute.isCurrentOf(context) == true)
            const LinearProgressIndicator(color: AppColors.brand),
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: AppColors.brand,
              borderRadius: BorderRadius.circular(14),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${pending != null ? "变更待批准" : active != null ? "行程执行中" : "出发准备"}   /   ${locked.version}',
                  style: const TextStyle(
                    color: AppColors.accentSoft,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 8),
                Text(
                  '$name',
                  key: const Key('current-route-title'),
                  style: const TextStyle(
                    color: Colors.white,
                    fontSize: 21,
                    height: 1.35,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                if (route?['window'] != null) ...[
                  const SizedBox(height: 8),
                  Text(
                    '${_interval(route!['window'])} · 北京时间',
                    style: const TextStyle(color: Colors.white),
                  ),
                ],
                const SizedBox(height: 12),
                Text(
                  execution?.organizerApproved == true
                      ? '发起人已批准变更'
                      : '${snapshot.confirmationProgress?.confirmedMemberIds.length ?? 0}/${snapshot.requiredCount} 位成员已确认',
                  style: const TextStyle(color: Colors.white),
                ),
              ],
            ),
          ),
          const SizedBox(height: 12),
          _FactRow(
            label: '方案编号',
            value: '${locked.candidateId} · ${locked.version}',
          ),
          _FactRow(
            label: '我的费用',
            value: _candidateMoney(costs[snapshot.viewerMemberId]),
          ),
          _FactRow(label: '全组费用', value: _candidateMoney(route?['team_cost'])),
          if (costs.isNotEmpty)
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: const Text('成员分摊', style: _factLabel),
              children: [
                for (final m in snapshot.members)
                  _FactRow(
                    label: m.displayName,
                    value: _candidateMoney(costs[m.memberId]),
                  ),
              ],
            ),
          if (pending != null)
            _PendingChange(
              snapshot: snapshot,
              pending: pending,
              run: run,
              disabled: disabled,
            ),
          if (active == null && organizer)
            FilledButton.icon(
              icon: const Icon(Icons.play_arrow_rounded),
              label: const Text('开始行程'),
              onPressed: disabled
                  ? null
                  : () async {
                      if (await _ask(
                            context,
                            '开始这版行程？',
                            '$name · ${locked.version}\n开始后将不能改选或重新收集偏好。',
                            '确认开始',
                          ) &&
                          context.mounted) {
                        await run((post) async {
                          await post(RoomOperation.start, reference);
                        }, refresh: true);
                      }
                    },
            ),
          if (active == null && !organizer)
            const Text('等待发起人开始行程', style: _factLabel),
          if (active != null && pending == null && organizer)
            FilledButton.icon(
              icon: const Icon(Icons.cloud_outlined),
              label: const Text('模拟行程变更'),
              onPressed:
                  disabled ? null : () => _previewChange(context, active, run),
            ),
          Wrap(
            spacing: 8,
            children: [
              for (final kind in ['calendar', 'notification'])
                OutlinedButton.icon(
                  onPressed: disabled
                      ? null
                      : () => _export(context, {...reference, 'kind': kind}),
                  icon: Icon(
                    kind == 'calendar'
                        ? Icons.calendar_today_outlined
                        : Icons.copy_rounded,
                    size: 17,
                  ),
                  label: Text(kind == 'calendar' ? '导出日历' : '复制通知'),
                ),
            ],
          ),
          if (route != null)
            _RouteTimeline(plan: route, run: run, disabled: disabled),
          if (execution != null && execution.history.isNotEmpty)
            _ChangeHistory(snapshot: snapshot, rows: execution.history),
        ],
      ),
    );
  }

  Future<void> _export(BuildContext context, JsonMap request) => run((
        post,
      ) async {
        final calendar = request['kind'] == 'calendar';
        final preview = await post(RoomOperation.previewExport, request);
        if (!request.entries.every((e) => preview[e.key] == e.value) ||
            preview['preview_id'] is! String ||
            preview['timezone'] != 'Asia/Shanghai') {
          throw const FormatException('预览与当前行程不匹配，请重新预览。');
        }
        if (!context.mounted) return;
        final accepted = await _ask(
          context,
          calendar ? '日历预览' : '通知预览',
          '${preview['title']} · ${preview['version']}\n${_interval(preview)}（北京时间）\n集合地点　${preview['meeting_point']}\n\n${preview['route_summary']}',
          calendar ? '保存 .ics' : '确认复制',
        );
        if (!accepted || !context.mounted) return;
        final result = await post(RoomOperation.confirmExport, {
          ...request,
          'preview_id': preview['preview_id'],
          'confirmed': true,
        });
        final content = result['content'];
        if (!preview.entries.every((e) => result[e.key] == e.value) ||
            result['media_type']?.split(';').first !=
                (calendar ? 'text/calendar' : 'text/plain') ||
            content is! String ||
            content.isEmpty) {
          throw const FormatException('导出内容与预览不一致，已停止写入。');
        }
        if (!context.mounted || ModalRoute.of(context)?.isCurrent != true) {
          return;
        }
        if (calendar) {
          final saved = await const MethodChannel(
            'tongxing/calendar',
          ).invokeMethod<bool>('save', {
            'content': content,
            'filename': 'tongxing-${request['version']}.ics',
          });
          if (saved != true) return;
        } else {
          await Clipboard.setData(ClipboardData(text: content));
        }
        if (context.mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
                content: Text(calendar ? '已保存日历文件，请用日历应用导入。' : '已复制通知，尚未发送。')),
          );
        }
      });
}

class _RouteTimeline extends StatelessWidget {
  const _RouteTimeline({
    required this.plan,
    required this.run,
    required this.disabled,
  });
  final JsonMap plan;
  final _RunTask run;
  final bool disabled;

  @override
  Widget build(BuildContext context) {
    final rows = _timeline(plan);
    final route = plan['route'];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const SizedBox(height: 16),
        const _OnlineSectionTitle('路线示意 · 非实测导航'),
        Text(
          route == null
              ? '仅有原计划节点，暂无分段报价。'
              : '${route['meeting_point'] ?? "按顺序出行"} · ${plan['dataset_version'] ?? route['dataset_version'] ?? ""}',
          style: _factLabel,
        ),
        for (final row in rows) _step(context, row),
      ],
    );
  }

  Widget _step(BuildContext context, JsonMap row) {
    final ride = row['kind'] == 'transit';
    final mode = row['mode'] ?? row['transport'];
    final wait = row['kind'] == 'wait';
    final source = row['source'] as JsonMap?;
    final minutes = row['duration_minutes'];
    final details = [
      if (row['start'] != null && row['end'] != null)
        '${_clock(row["start"])}–${_clock(row["end"])}',
      if (mode != null) transportDisplayName(mode),
      if (minutes != null) '$minutes 分钟',
      if (row['amount_cents'] != null) _fare(row),
      if (source?['is_mock'] == true) '模拟',
    ];
    return Padding(
      padding: const EdgeInsets.only(top: 14),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          CircleAvatar(
            radius: 16,
            backgroundColor: ride ? AppColors.paper : AppColors.accentSoft,
            child: Icon(
              ride
                  ? Icons.swipe_right_alt
                  : wait
                      ? Icons.schedule
                      : Icons.place_outlined,
              size: 18,
              color: AppColors.brand,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  row['display_name'] ?? row['node_id'],
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                Text(details.join(' · '), style: _factLabel),
                if (ride && row['segment_id'] != null)
                  TextButton.icon(
                    icon: const Icon(Icons.info_outline, size: 16),
                    label: const Text('查询路段参考价'),
                    onPressed: disabled ? null : () => _lookup(context, row),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  String _fare(JsonMap row) =>
      '${_candidateMoney(row['amount_cents'])}${row["basis"] == "per_person" ? "/人" : "/组"}';

  Future<void> _lookup(BuildContext context, JsonMap row) => run((post) async {
        final response = await post(RoomOperation.lookup, {
          'from_id': row['from_id'],
          'to_id': row['to_id'],
          'departure': row['start'],
          'mode': row['mode'],
          'dataset_version': row['dataset_version'] ?? plan['dataset_version'],
        });
        final segment = response['segment'] as JsonMap?;
        final source = segment?['source'];
        final status = switch (response['mode']) {
          'online' => '在线报价',
          'offline_simulated' => '离线模拟',
          'offline_fallback' => '离线回退（${response["reason"]}）',
          _ => '暂无覆盖，请核对出发日期、方向和交通方式。',
        };
        final lines = [
          row['display_name'],
          status,
          if (segment != null) ...[
            '${segment['duration_minutes']} 分钟 · ${_fare(segment)}',
            if (source?['is_mock'] == true) '模拟估算，实际票价和耗时未知。',
            if (segment['validity'] != null)
              '有效时间　${_interval(segment['validity'])}',
            '来源　${source?['source_ids']?.join('、') ?? source?['type'] ?? "未知"}',
            '更新时间　${source?['updated_at'] ?? "未知"}',
            if (source?['retrieved_at'] != null)
              '读取时间　${RoomTime.format(RoomTime.parse(source['retrieved_at']))}（北京时间）',
          ],
          '仅供参考，原计划保持不变。',
        ];
        if (!context.mounted) return;
        await showDialog<void>(
          context: context,
          builder: (dialog) => AlertDialog(
            scrollable: true,
            title: const Text('路段参考价'),
            content: Text(lines.join('\n')),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dialog),
                child: const Text('关闭'),
              ),
            ],
          ),
        );
      });
}
