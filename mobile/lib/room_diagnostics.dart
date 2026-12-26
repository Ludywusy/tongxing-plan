part of 'online_room.dart';

bool _needsAttention(Object? result) =>
    result is Map &&
    const {'infeasible', 'incomplete'}.contains(result['status']);

String? _memberLabel(List<RoomMember> members, Object? id) {
  final member = members.where((m) => m.memberId == id).firstOrNull;
  if (member == null) return null;
  final duplicate = members.any((m) =>
      m.memberId != member.memberId && m.displayName == member.displayName);
  return duplicate
      ? '${member.displayName}（${member.memberId}）'
      : member.displayName;
}

String? _reasonText(Map reason, List<RoomMember> members) {
  // 按成员本人的上限核对金额。最低个人预算不能用来推断谁超支。
  final ids = reason['member_ids'];
  final actual = reason['actual'];
  final cap = reason['threshold'];
  if (reason['rule_id'] == 'R-BUD-01' &&
      ids is List &&
      ids.length == 1 &&
      actual is int &&
      cap is int &&
      cap >= 0 &&
      actual > cap) {
    final name = _memberLabel(members, ids.first);
    if (name != null) {
      return '$name预计承担 ${_formatCents(actual)} 元，'
          '个人上限 ${_formatCents(cap)} 元，'
          '超出 ${_formatCents(actual - cap)} 元。';
    }
  }
  final message = reason['message'];
  return message is String && message.trim().isNotEmpty ? message.trim() : null;
}

String _missingText(Map missing, List<RoomMember> members) {
  final name = _memberLabel(members, missing['member_id']);
  final field = missing['field'];
  final label = switch (field) {
    'available_windows' => '可用时间',
    'budget_cap' => '个人预算上限',
    'budget_basis' => '预算口径',
    'budget_basis.share_rule' => '费用分摊规则',
    'allowed_transport' => '可接受的交通方式',
    'taboo_tags' => '地点禁忌',
    'window' => '行程时间',
    String s when s.startsWith('cost_per_member.') => '成员分摊费用',
    String s when s == 'nodes' || s.startsWith('nodes.') => '行程节点',
    _ => '所需信息',
  };
  return name == null ? '请补全或核对$label。' : '请$name补全或核对$label。';
}

// 共享候选使用 reasons 或 missing_fields，本机预演沿用单条 message。
// 候选卡与协商页共用这一入口，缺项时不向用户建议放宽约束。
String? _ruleNotice(Object? result, List<RoomMember> members) {
  if (result is! Map || !_needsAttention(result)) return null;
  final incomplete = result['status'] == 'incomplete';
  final entries = result[incomplete ? 'missing_fields' : 'reasons'];
  if (entries is List) {
    final lines = entries
        .whereType<Map>()
        .map((row) =>
            incomplete ? _missingText(row, members) : _reasonText(row, members))
        .whereType<String>()
        .toSet();
    if (lines.isNotEmpty) return lines.join('\n');
  }
  final legacy = result['message'];
  if (legacy is String && legacy.trim().isNotEmpty) return legacy.trim();
  return incomplete ? '请先补全成员条件或行程信息。' : '方案未通过约束检查，请核对成员条件。';
}
